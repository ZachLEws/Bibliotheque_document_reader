"""The code and text viewer of the previews and of the editor: highlighting, line numbers,
the current line, selection and copy, and Ctrl+F. Read-only unless a subclass says otherwise."""
# Path from repository root: bureau/codeview.py
from bisect import bisect_right

from . import highlight, modes, outline, workspaces
from .config import style_font
from ._qt import (QApplication, QCheckBox, QColor, QEvent, QFontMetricsF, QHBoxLayout, QKeySequence, QLabel,
                  QLineEdit, QPainter, QPalette, QPlainTextEdit, QPushButton, QRect, QSize, QSplitter,
                  QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument, QTextEdit, QTextFormat, QTimer,
                  QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Qt)
from .i18n import tr

TAB_SPACES = 4
COLORED = 100_000  # characters coloured: more would delay the preview
LONG_LINE = 5000  # a longer line, as in minified files, is shown without colours
MATCHES = 1000  # highlighted at once
NUMBERS = "preview_line_numbers"
OUTLINE = "preview_outline"
REFRESH = 600  # ms after the last change before the outline is read again


def dark():
    return QApplication.palette().color(QPalette.Window).lightness() < 128


def line_numbers():
    """The saved choice, for this computer account. The simple mode starts without them."""
    saved = workspaces.registry().value(NUMBERS, "")
    return saved == "1" if saved else modes.CURRENT["mode"] != "simple"


def units(text):
    """The length as Qt counts it, in UTF-16."""
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "replace")) // 2


def by_line(text, spans):
    """{line: [(column, length, category)]} from spans over the whole text."""
    lines = text.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    found = {}
    for start, end, category in spans:
        number = bisect_right(starts, start) - 1
        while number < len(lines) and starts[number] < end:
            line = lines[number]
            left, right = max(0, start - starts[number]), min(len(line), end - starts[number])
            if right > left and len(line) <= LONG_LINE:
                found.setdefault(number, []).append((units(line[:left]), units(line[left:right]), category))
            number += 1
    return found


class Highlighter(QSyntaxHighlighter):
    def __init__(self, document, lines):
        super().__init__(document)
        self.lines, self.formats = lines, {}

    def use(self, theme):
        self.formats = {}
        for category, color in theme.items():
            self.formats[category] = found = QTextCharFormat()
            found.setForeground(QColor(color))
        self.rehighlight()

    def highlightBlock(self, _):
        for column, length, category in self.lines.get(self.currentBlock().blockNumber(), ()):
            self.setFormat(column, length, self.formats[category])


class Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_numbers(event)


class CodeEdit(QPlainTextEdit):
    outlined = True  # the lines are those of the file, so an outline of the text leads to them

    def __init__(self, text, language):
        super().__init__()
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n")
        self.language, self.numbered, self.needle, self.theme = language, True, "", None
        self.setReadOnly(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)  # shows the cursor
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        style_font(self, "mono")
        self.setPlainText(text)
        self.gutter = Gutter(self)
        spans = highlight.spans(text[:COLORED], language)
        self.partly = bool(spans) and len(text) > COLORED
        self.highlighter = Highlighter(self.document(), by_line(text, spans))
        self.blockCountChanged.connect(lambda _: self.place_gutter())
        self.updateRequest.connect(self.scroll_gutter)
        self.cursorPositionChanged.connect(self.mark)
        self.apply_theme()
        self.apply_font()

    def recolor(self):
        """Colour the text again, after it was changed."""
        text = self.toPlainText()
        self.partly = len(text) > COLORED
        self.highlighter.lines = by_line(text, highlight.spans(text[:COLORED], self.language))
        self.highlighter.rehighlight()

    def apply_theme(self):
        """Dark+ or Light+, whichever matches the theme of the application."""
        name = "dark" if dark() else "light"
        if name == self.theme:
            return
        self.theme = name
        colors = highlight.THEMES[name]
        self.setStyleSheet(f"QPlainTextEdit {{ background-color: {colors['background']}; color: {colors['foreground']}; "
                           f"selection-background-color: {colors['selection']}; "
                           f"selection-color: {colors['foreground']}; }}")
        self.highlighter.use(colors)
        self.mark()
        self.gutter.update()

    def apply_font(self):
        self.setTabStopDistance(TAB_SPACES * QFontMetricsF(self.font()).horizontalAdvance(" "))
        self.place_gutter()

    def changeEvent(self, event):
        super().changeEvent(event)
        if not hasattr(self, "highlighter"):
            return
        if event.type() == QEvent.FontChange:
            self.apply_font()
        elif event.type() in (QEvent.PaletteChange, QEvent.StyleChange):
            self.apply_theme()

    # ------------------------------------------------------------ line numbers

    def gutter_width(self):
        if not self.numbered:
            return 0
        return int(QFontMetricsF(self.font()).horizontalAdvance("9" * max(2, len(str(self.blockCount()))))) + 14

    def set_numbers(self, on):
        self.numbered = on
        self.gutter.setVisible(on)
        self.place_gutter()

    def place_gutter(self):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)
        area = self.contentsRect()
        self.gutter.setGeometry(QRect(area.left(), area.top(), self.gutter_width(), area.height()))

    def scroll_gutter(self, rect, down):
        if down:
            self.gutter.scroll(0, down)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place_gutter()

    def paint_numbers(self, event):
        colors = highlight.THEMES[self.theme]
        painter = QPainter(self.gutter)
        painter.fillRect(event.rect(), QColor(colors["background"]))
        painter.setFont(self.font())
        block, current = self.firstVisibleBlock(), self.textCursor().blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            number = block.blockNumber()
            painter.setPen(QColor(colors["current_number" if number == current else "numbers"]))
            painter.drawText(0, int(top), self.gutter.width() - 7, int(height), Qt.AlignRight | Qt.AlignTop,
                             self.label(number))
            top += height
            block = block.next()

    def go_to_line(self, line):
        """Put the cursor at the start of this line, counted from 1, in the middle of the view."""
        block = self.document().findBlockByNumber(line - 1)
        if block.isValid():
            self.setTextCursor(QTextCursor(block))
            self.centerCursor()

    def label(self, number):
        """What the margin shows beside this line."""
        return str(number + 1)

    # ------------------------------------------------------------ current line and search

    def extra_marks(self):
        """Lines a subclass wants coloured, under the search matches."""
        return []

    def mark(self):
        """The current line, then every match of the search."""
        colors = highlight.THEMES[self.theme]
        line = QTextEdit.ExtraSelection()
        line.format.setBackground(QColor(colors["line"]))
        line.format.setProperty(QTextFormat.FullWidthSelection, True)
        line.cursor = self.textCursor()
        line.cursor.clearSelection()
        marks = [line, *self.extra_marks()]
        end = len(marks) + MATCHES
        if self.needle:
            found = self.document().find(self.needle)
            while not found.isNull() and len(marks) < end:
                match = QTextEdit.ExtraSelection()
                match.format.setBackground(QColor(colors["match"]))
                match.cursor = found
                marks.append(match)
                found = self.document().find(self.needle, found)
        self.setExtraSelections(marks)
        self.gutter.update()

    def search(self, text, backward=False, restart=False):
        """Select the next match, going around the end. False if there is none. restart looks
        again from where the selection starts, while the text is being typed."""
        self.needle = text
        if restart:
            cursor = self.textCursor()
            cursor.setPosition(cursor.selectionStart())
            self.setTextCursor(cursor)
        flags = QTextDocument.FindBackward if backward else QTextDocument.FindFlags()
        found = bool(text) and self.find(text, flags)
        if text and not found:
            before = self.textCursor()
            self.moveCursor(QTextCursor.End if backward else QTextCursor.Start)
            found = self.find(text, flags)
            if not found:
                self.setTextCursor(before)
        self.mark()
        return bool(found)


class FindField(QLineEdit):
    """Keeps Enter and Escape to itself: the preview window would open the file or close."""
    def __init__(self, view):
        super().__init__(placeholderText=tr("Rechercher"), clearButtonEnabled=True)
        self.view = view

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape,
                                                                      Qt.Key_Space):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.view.find_next(bool(event.modifiers() & Qt.ShiftModifier))
        elif event.key() == Qt.Key_Escape:
            self.view.close_find()
        else:
            return super().keyPressEvent(event)
        event.accept()


class OutlinePanel(QWidget):
    """The classes, functions and headings of a file. go(line) is called for the chosen one."""
    def __init__(self, go):
        super().__init__()
        self.go, self.opener, self.truncated = go, None, False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.note = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.note)
        self.tree = QTreeWidget(headerHidden=True, uniformRowHeights=True)
        self.tree.setAccessibleName(tr("Plan du fichier"))
        layout.addWidget(self.tree, 1)
        self.open_button = QPushButton(tr("Ouvrir à cette ligne"), autoDefault=False)
        self.open_button.setToolTip(tr("Ouvrir le fichier dans l’éditeur, à la ligne de l’élément choisi"))
        self.open_button.clicked.connect(lambda _: self.open_chosen())
        layout.addWidget(self.open_button)
        self.open_button.hide()
        self.tree.itemClicked.connect(lambda item, _: self.go(item.data(0, Qt.UserRole)))
        self.tree.itemActivated.connect(lambda item, _: self.go(item.data(0, Qt.UserRole)))
        self.tree.currentItemChanged.connect(lambda item, _: self.open_button.setEnabled(item is not None))

    def set_opener(self, opener):
        """opener(line) opens the file in an editor."""
        self.opener = opener
        self.open_button.setVisible(opener is not None)
        self.open_button.setEnabled(self.tree.currentItem() is not None)

    def open_chosen(self):
        item = self.tree.currentItem()
        if item and self.opener:
            self.opener(item.data(0, Qt.UserRole))

    def show_outline(self, found, language):
        chosen = self.tree.currentItem()
        chosen = chosen and (chosen.text(0), chosen.data(0, Qt.UserRole))
        self.tree.clear()
        if found.symbols is None:
            note = tr("Pas de plan pour ce langage ({0}). « Rechercher » permet de parcourir le texte.").format(language)
        else:
            note = found.note
            if self.truncated:
                note = tr("{0}\nAperçu tronqué : la fin du fichier manque au plan.").format(note).strip()
            if not found.symbols:
                note = tr("{0}\nAucun élément trouvé.").format(note).strip()
        self.note.setText(note)
        self.note.setVisible(bool(note))
        parents = []  # the last item of each depth
        for symbol in found.symbols or ():
            label = symbol.name if symbol.kind == "titre" else f"{tr(symbol.kind)} {symbol.name}"
            item = QTreeWidgetItem([f"{label}  ·  {symbol.line}"])
            item.setToolTip(0, tr("{0}, ligne {1}").format(label, symbol.line))
            item.setData(0, Qt.UserRole, symbol.line)
            del parents[symbol.depth:]
            if parents:
                parents[-1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            parents.append(item)
            if chosen == (item.text(0), symbol.line):
                self.tree.setCurrentItem(item)
        self.tree.expandAll()
        self.open_button.setEnabled(self.tree.currentItem() is not None)


class CodeView(QWidget):
    """The text with its find bar. name is shown as the language."""
    def __init__(self, text, language=highlight.TEXT, edit_class=CodeEdit):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        options = self.options = QHBoxLayout()
        if language != highlight.TEXT:
            options.addWidget(QLabel(language))
        options.addStretch()
        self.outline_button = None
        self.numbers = QCheckBox(tr("Numéros de ligne"))
        options.addWidget(self.numbers)
        find = QPushButton(tr("Rechercher"), autoDefault=False)
        find.setToolTip(QKeySequence(QKeySequence.Find).toString(QKeySequence.NativeText))
        find.clicked.connect(lambda _: self.open_find())
        options.addWidget(find)
        layout.addLayout(options)

        self.editor = edit_class(text, language)
        self.language, self.outline = language, None
        self.split = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        self.split.addWidget(self.editor)
        layout.addWidget(self.split, 1)
        if language != highlight.TEXT and self.editor.outlined:
            self.add_outline(options)
        if self.editor.partly:
            options.insertWidget(1, QLabel(tr("(couleurs au début seulement)")))

        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.field, self.result = FindField(self), QLabel()
        row.addWidget(self.field, 1)
        row.addWidget(self.result)
        for label, tip, action in (("↑", tr("Précédent"), lambda: self.find_next(True)),
                                   ("↓", tr("Suivant"), lambda: self.find_next(False)),
                                   ("✕", tr("Fermer la recherche"), self.close_find)):
            button = QPushButton(label, autoDefault=False, toolTip=tip)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        layout.addWidget(self.bar)
        self.bar.hide()

        self.field.textChanged.connect(lambda _: self.find_next(False, True))
        self.editor.installEventFilter(self)
        self.numbers.setChecked(line_numbers())
        self.editor.set_numbers(self.numbers.isChecked())
        self.numbers.toggled.connect(self.show_numbers)
        if self.outline_button and workspaces.registry().value(OUTLINE, "") == "1":
            self.outline_button.setChecked(True)

    def add_outline(self, options):
        """The « Plan » button. The text is only analysed while the outline is shown."""
        self.outline_button = QPushButton(tr("Plan"), autoDefault=False, checkable=True)
        self.outline_button.setToolTip(tr("Classes, fonctions et titres du fichier"))
        options.insertWidget(options.count(), self.outline_button)
        self.outline = OutlinePanel(self.editor.go_to_line)
        self.split.insertWidget(0, self.outline)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([260, 600])
        self.outline.hide()
        self.stale = QTimer(self, singleShot=True, interval=REFRESH, timeout=self.read_outline)
        self.analysed = None
        self.editor.textChanged.connect(self.text_changed)
        self.outline_button.toggled.connect(self.show_outline)

    def show_outline(self, on):
        store = workspaces.registry()
        store.setValue(OUTLINE, "1" if on else "0")
        store.sync()
        self.outline.setVisible(on)
        if on:
            self.read_outline()

    def text_changed(self):
        if not self.outline.isHidden():
            self.stale.start()

    def read_outline(self):
        text = self.editor.toPlainText()
        if text != self.analysed:  # colouring the text also reports a change
            self.analysed = text
            self.outline.show_outline(outline.outline(text, self.language), self.language)

    def show_numbers(self, on):
        store = workspaces.registry()
        store.setValue(NUMBERS, "1" if on else "0")
        store.sync()
        self.editor.set_numbers(on)

    def eventFilter(self, watched, event):
        """Ctrl+F in the text is for this viewer, not for the search of the library."""
        if event.type() == QEvent.ShortcutOverride and event.matches(QKeySequence.Find):
            event.accept()
            return True
        if event.type() == QEvent.KeyPress:
            if event.matches(QKeySequence.Find):
                self.open_find()
                return True
            if event.key() == Qt.Key_Escape and not self.bar.isHidden():
                self.close_find()
                return True
        return super().eventFilter(watched, event)

    def open_find(self):
        selected = self.editor.textCursor().selectedText()
        self.bar.show()
        self.field.setFocus()
        if selected and "\u2029" not in selected:
            self.field.setText(selected)
        self.field.selectAll()
        self.find_next(False, True)

    def find_next(self, backward=False, restart=False):
        text = self.field.text()
        found = self.editor.search(text, backward, restart)
        self.result.setText(tr("Aucun résultat") if text and not found else "")

    def close_find(self):
        self.bar.hide()
        self.editor.needle = ""
        self.editor.mark()
        self.editor.setFocus()
