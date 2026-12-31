"""Small changes to DOCX, ODT and RTF documents: the text of their paragraphs, bold, italic
and underline. The editor of text files with another text area, so that saving, copies,
recovery and conflicts work the same way."""
# Path from repository root: bureau/richeditor.py
import base64
from pathlib import Path

from . import codeview, editor, highlight, richdoc, textfile
from .config import style_font
from ._qt import (QColor, QFont, QKeySequence, QLabel, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QShortcut,
                  QTextCharFormat, QTextCursor, QTextFormat, Qt)
from .i18n import tr
from .access import leave_editor

SLOT, OBJECT = QTextFormat.UserProperty + 1, QTextFormat.UserProperty + 2  # of a character
PARAGRAPH = QTextFormat.UserProperty + 3  # of a block: undo and Enter keep it
BREAK = richdoc.BREAK
NAVIGATION = frozenset((Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End,
                        Qt.Key_PageUp, Qt.Key_PageDown))


def char_format(fmt, slot=None, obj=None, heading=0):
    found = QTextCharFormat()
    found.setFontWeight(QFont.Bold if fmt[0] else QFont.Normal)
    found.setFontItalic(fmt[1])
    found.setFontUnderline(fmt[2])
    if heading:
        found.setProperty(QTextFormat.FontSizeAdjustment, max(1, 4 - heading))
    if slot is not None:
        found.setProperty(SLOT, slot)
    if obj is not None:
        found.setProperty(OBJECT, obj)
        found.setForeground(QColor("#808080"))
    return found


def formats_of(found):
    return found.fontWeight() >= QFont.DemiBold, found.fontItalic(), found.fontUnderline()


class RichArea(codeview.CodeEdit):
    """One block for each paragraph, or more after Enter. Paragraphs of the document can't be
    removed or joined, and protected objects can't be touched."""
    def __init__(self, text, language):
        super().__init__(text, language)
        self.paragraphs, self.refused = [], lambda reason: None
        self.setReadOnly(False)
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.setProperty("fontRole", "body")
        style_font(self)

    def recolor(self):
        pass  # no highlighting: the colors would hide the formatting

    # ------------------------------------------------------------ content

    def fill(self, model):
        self.paragraphs = model.paragraphs
        document = self.document()
        document.setUndoRedoEnabled(False)
        self.clear()
        cursor = QTextCursor(document)
        for number, segs in model.initial():
            paragraph = model.paragraphs[number]
            block = cursor.blockFormat()
            block.setProperty(PARAGRAPH, number)
            block.setBackground(QColor(128, 128, 128, 40) if paragraph.where else QColor(0, 0, 0, 0))
            start = char_format(segs[0].fmt if segs else paragraph.slots[0].fmt, heading=paragraph.heading)
            if number:
                cursor.insertBlock(block, start)
            else:
                cursor.setBlockFormat(block)
                cursor.setBlockCharFormat(start)
            for seg in segs:
                cursor.insertText(seg.text, char_format(seg.fmt, seg.slot, seg.obj, paragraph.heading))
        document.setUndoRedoEnabled(True)
        document.setModified(False)
        self.moveCursor(QTextCursor.Start)
        self.mark()

    def content(self):
        out, block = [], self.document().begin()
        while block.isValid():
            segs, parts = [], block.begin()
            while not parts.atEnd():
                fragment = parts.fragment()
                found = fragment.charFormat()
                slot, obj = found.property(SLOT), found.property(OBJECT)
                if obj is not None and segs and segs[-1].obj == obj:
                    segs[-1] = segs[-1]._replace(text=segs[-1].text + fragment.text())
                else:
                    segs.append(richdoc.Seg(slot, obj, fragment.text(), formats_of(found)))
                parts += 1
            out.append((block.blockFormat().property(PARAGRAPH), segs))
            block = block.next()
        return out

    def paragraph_at(self, position):
        return self.document().findBlock(position).blockFormat().property(PARAGRAPH)

    def object_at(self, position):
        """The protected object of the character after this position, or None."""
        if not 0 <= position < self.document().characterCount() - 1:
            return None
        cursor = QTextCursor(self.document())
        cursor.setPosition(position + 1)
        return None if cursor.atBlockStart() else (self.paragraph_at(position), cursor.charFormat().property(OBJECT)) \
            if cursor.charFormat().property(OBJECT) is not None else None

    # ------------------------------------------------------------ changes

    def allowed(self, cursor):
        """True if the selection can be replaced; else says why not."""
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        if self.paragraph_at(start) != self.paragraph_at(end):
            self.refused(tr("Les paragraphes du document ne peuvent pas être supprimés ni réunis."))
        elif any(self.object_at(n) for n in range(start, end)) or (
                start == end and self.object_at(start) and self.object_at(start) == self.object_at(start - 1)):
            self.refused(tr("Les éléments ⟦…⟧ sont protégés : ils sont conservés tels quels."))
        else:
            return True
        return False

    def typing_format(self):
        found = self.currentCharFormat()
        if found.property(OBJECT) is not None:  # text typed beside an object is ordinary text
            found = char_format(formats_of(found), found.property(SLOT))
        return found

    def insert(self, text):
        """Type or paste. In a paragraph that allows it, a new line starts a new paragraph."""
        cursor = self.textCursor()
        text = "".join(c for c in text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2029", "\n")
                       if c >= " " and c != "\x7f" or c in "\t\n")
        if not text or not self.allowed(cursor):
            return
        found = self.typing_format()
        split = self.paragraphs[self.paragraph_at(cursor.selectionStart())].split
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        for n, line in enumerate(text.split("\n")):
            if n and split:
                cursor.insertBlock(cursor.blockFormat(), found)
            elif n:
                cursor.insertText(BREAK, found)
            cursor.insertText(line, found)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def new_paragraph(self):
        cursor = self.textCursor()
        if not self.allowed(cursor):
            return
        if not self.paragraphs[self.paragraph_at(cursor.selectionStart())].split:
            return self.refused(tr("Ce paragraphe ne peut pas être coupé. Maj+Entrée ajoute un saut de ligne."))
        cursor.insertBlock(cursor.blockFormat(), self.typing_format())
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def erase(self, move):
        """Remove the selection, or from the cursor to where move takes it."""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            cursor.movePosition(move, QTextCursor.KeepAnchor)
        if cursor.hasSelection() and self.allowed(cursor):
            cursor.removeSelectedText()
            self.setTextCursor(cursor)

    def cut(self):
        cursor = self.textCursor()
        if cursor.hasSelection() and self.allowed(cursor):
            self.copy()
            cursor.removeSelectedText()

    def toggle(self, which):
        """Bold (0), italic (1) or underline (2), for the selection or the text to be typed."""
        cursor = self.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        ranges, block = [], self.document().findBlock(start)
        while block.isValid() and block.position() < end:
            parts = block.begin()
            while not parts.atEnd():
                fragment = parts.fragment()
                left, right = max(start, fragment.position()), min(end, fragment.position() + fragment.length())
                if left < right and fragment.charFormat().property(OBJECT) is None:
                    ranges.append((left, right, formats_of(fragment.charFormat())[which]))
                parts += 1
            block = block.next()
        want = not (all(on for *_, on in ranges) if ranges else formats_of(self.currentCharFormat())[which])
        change = QTextCharFormat()
        if which == 0:
            change.setFontWeight(QFont.Bold if want else QFont.Normal)
        elif which == 1:
            change.setFontItalic(want)
        else:
            change.setFontUnderline(want)
        if start == end:
            return self.mergeCurrentCharFormat(change)
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for left, right, _ in ranges:
            edit.setPosition(left)
            edit.setPosition(right, QTextCursor.KeepAnchor)
            edit.mergeCharFormat(change)
        edit.endEditBlock()

    # ------------------------------------------------------------ every way of changing the text

    def keyPressEvent(self, event):
        if leave_editor(self, event):
            return
        key, modifiers, text = event.key(), event.modifiers(), event.text()
        word = bool(modifiers & Qt.ControlModifier)
        if event.matches(QKeySequence.Undo):
            return self.undo()
        if event.matches(QKeySequence.Redo):
            return self.redo()
        if event.matches(QKeySequence.Cut):
            return self.cut()
        if event.matches(QKeySequence.Paste):
            return self.paste()
        if event.matches(QKeySequence.Copy) or event.matches(QKeySequence.SelectAll) or key in NAVIGATION:
            return super().keyPressEvent(event)
        if key in (Qt.Key_Return, Qt.Key_Enter):
            return self.insert_break() if modifiers & Qt.ShiftModifier else self.new_paragraph()
        if key == Qt.Key_Backspace:
            return self.erase(QTextCursor.PreviousWord if word else QTextCursor.PreviousCharacter)
        if key == Qt.Key_Delete:
            return self.erase(QTextCursor.NextWord if word else QTextCursor.NextCharacter)
        if text and all(c >= " " and c != "\x7f" or c == "\t" for c in text):
            return self.insert(text)
        event.ignore()  # Qt's other editing keys would get around the protections

    def insert_break(self):
        cursor = self.textCursor()
        if self.allowed(cursor):
            cursor.insertText(BREAK, self.typing_format())
            self.setTextCursor(cursor)

    def inputMethodEvent(self, event):
        """Dead keys and input methods."""
        if event.commitString() or event.replacementLength():
            cursor = self.textCursor()
            if event.replacementLength():
                start = cursor.position() + event.replacementStart()
                cursor.setPosition(max(0, start))
                cursor.setPosition(max(0, start) + event.replacementLength(), QTextCursor.KeepAnchor)
            if not self.allowed(cursor):
                return event.ignore()
            self.setCurrentCharFormat(self.typing_format())
        super().inputMethodEvent(event)

    def insertFromMimeData(self, source):
        if source.hasText():
            self.insert(source.text())  # plain text: it takes the formatting around it

    def mousePressEvent(self, event):
        cursor, at = self.textCursor(), self.cursorForPosition(event.position().toPoint()).position()
        if event.button() == Qt.LeftButton and cursor.selectionStart() <= at < cursor.selectionEnd():
            cursor.clearSelection()  # no dragging of text: moving it would remove it unchecked
            self.setTextCursor(cursor)
        super().mousePressEvent(event)

    def context_menu(self):
        menu = QMenu(self)
        selected = self.textCursor().hasSelection()
        for label, run, enabled in ((tr("Annuler"), self.undo, self.document().isUndoAvailable()),
                                    (tr("Rétablir"), self.redo, self.document().isRedoAvailable()),
                                    (tr("Couper"), self.cut, selected), (tr("Copier"), self.copy, selected),
                                    (tr("Coller"), self.paste, True), (tr("Tout sélectionner"), self.selectAll, True)):
            menu.addAction(label, lambda *_, a=run: a()).setEnabled(enabled)
        return menu

    def contextMenuEvent(self, event):
        self.context_menu().exec(event.globalPos())


class DocumentEditor(editor.BinaryEditor):
    def load(self, path):
        return richdoc.load(path)

    def make_view(self, file):
        view = codeview.CodeView("", highlight.TEXT, RichArea)
        view.editor.fill(file.model)
        if richdoc.signature(s for _, s in view.editor.content()) != richdoc.signature(
                s for _, s in file.model.initial()):
            view.deleteLater()
            raise textfile.NotEditable(tr("Ce document contient des caractères que l’éditeur ne sait pas conserver."))
        return view

    def add_tools(self, row):
        self.styles = {}
        for which, (label, shortcut) in enumerate(((tr("Gras"), "Ctrl+B"), (tr("Italique"), "Ctrl+I"), (tr("Souligné"), "Ctrl+U"))):
            button = self.styles[which] = QPushButton(label, autoDefault=False, checkable=True)
            button.setToolTip(QKeySequence(shortcut).toString(QKeySequence.NativeText))
            button.clicked.connect(lambda _, n=which: self.toggle(n))
            QShortcut(QKeySequence(shortcut), self, lambda n=which: self.toggle(n))
            row.insertWidget(4 + which, button)  # after undo and redo
        self.place = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.layout().addWidget(self.place)
        self.text.refused = lambda reason: self.say(reason)
        self.text.cursorPositionChanged.connect(self.show_place)
        self.text.selectionChanged.connect(self.show_place)

    def toggle(self, which):
        self.text.toggle(which)
        self.show_place()
        self.text.setFocus()

    def show_place(self):
        for which, on in enumerate(formats_of(self.text.currentCharFormat())):
            self.styles[which].setChecked(on)
        number = self.text.textCursor().blockFormat().property(PARAGRAPH)
        if number is not None:
            paragraph = self.text.paragraphs[number]
            self.place.setText(" · ".join(x for x in (paragraph.style, paragraph.where) if x))

    def about(self):
        return (tr("{0} · le texte et le gras, l’italique, le souligné se modifient. Le reste (images, notes, "
                "en-têtes, mise en page) est conservé tel quel.").format(self.path.suffix[1:].upper()))

    def content(self):
        return self.text.content()

    def draft_text(self):
        return base64.b64encode(self.file.model.serialize(self.content())).decode("ascii")

    def show_file(self, file):
        self.file = file
        self.text.fill(file.model)

    def restore(self, text):
        data = self.draft_bytes(text)
        self.file.model = richdoc.parse(self.path.suffix, data)
        self.text.fill(self.file.model)
        self.text.document().setModified(True)
        self.show_name()

    def encoded(self, content):
        try:
            return self.file.model.serialize(content), None
        except textfile.NotEditable as error:
            QMessageBox.warning(self, tr("Enregistrement impossible"), str(error))
            return None
