"""The editor of PPTX and ODP presentations: the slides on the left, the text of the selected
one and its notes on the right. The layout is not drawn."""
# Path from repository root: bureau/slideeditor.py
from . import editor, slides
from ._qt import (QHBoxLayout, QLabel, QListWidget, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QTimer,
                  QVBoxLayout, QWidget, Qt)
from .i18n import tr

COMMIT = 700  # milliseconds after the last key
LINE_BREAK = "\u2028"


class TextBox(QPlainTextEdit):
    """One line for each paragraph. Shift+Enter breaks a line inside a paragraph."""
    def __init__(self, text):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setPlainText("")
        self.insertPlainText(text)
        self.document().clearUndoRedoStacks()
        self.setFixedHeight(min(240, 16 + (text.count("\n") + text.count(LINE_BREAK) + 2) * self.fontMetrics().lineSpacing()))

    def raw(self):
        return self.document().toRawText().replace("\u2029", "\n")


class SlideView(editor.DataView):
    def __init__(self, deck):
        super().__init__(deck)
        self.current, self.boxes, self.filling = 0, [], False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter()
        layout.addWidget(splitter)

        left = QWidget()
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        side.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.up, self.down = QPushButton(tr("↑ Monter"), autoDefault=False), QPushButton(tr("↓ Descendre"), autoDefault=False)
        for button, step in ((self.up, -1), (self.down, 1)):
            button.clicked.connect(lambda _, s=step: self.move_slide(s))
            row.addWidget(button)
        side.addLayout(row)
        splitter.addWidget(left)

        right = QWidget()
        page = QVBoxLayout(right)
        page.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        page.addWidget(self.note)
        self.scroll = QScrollArea(widgetResizable=True)
        page.addWidget(self.scroll, 1)
        splitter.addWidget(right)
        splitter.setSizes([280, 620])

        self.delay = QTimer(self, singleShot=True, interval=COMMIT, timeout=self.commit)
        self.list.currentRowChanged.connect(self.choose)
        self.refresh()

    def setFocus(self):
        self.list.setFocus()

    # ------------------------------------------------------------ what is shown

    def refresh(self):
        self.delay.stop()
        self.filling = True
        self.list.clear()
        for number, slide in enumerate(self.book.slides, 1):
            self.list.addItem(f"{number}. {slide.title[:80]}")
        self.current = min(self.current, len(self.book.slides) - 1)
        self.list.setCurrentRow(self.current)
        self.filling = False
        self.show_slide()

    def show_slide(self):
        slide = self.book.slides[self.current]
        holder = QWidget()
        column = QVBoxLayout(holder)
        self.boxes = []
        for number, box in enumerate(slide.boxes):
            column.addWidget(QLabel(box.label, textFormat=Qt.PlainText))
            text = TextBox(box.text)
            text.setReadOnly(bool(box.locked))
            text.setToolTip(box.locked)
            text.textChanged.connect(lambda: self.typed())
            column.addWidget(text)
            self.boxes.append(text)
        column.addStretch()
        self.scroll.setWidget(holder)
        said = [*self.book.warnings]
        if slide.kept:
            said.append(tr("Conservé tel quel, non modifiable ici : ") + ", ".join(slide.kept) + ".")
        if not slide.boxes:
            said.append(tr("Aucun texte modifiable sur cette diapositive."))
        if not any(box.label == tr("Notes du présentateur") for box in slide.boxes):
            said.append(tr("Cette diapositive n’a pas de notes : ajoute-les dans ton logiciel de présentation."))
        if self.book.fixed:
            said.append(self.book.fixed)
        self.note.setText(" ".join(said))
        self.up.setEnabled(not self.book.fixed and self.current > 0)
        self.down.setEnabled(not self.book.fixed and self.current < len(self.book.slides) - 1)

    def choose(self, row):
        if self.filling or row < 0 or row == self.current:
            return
        self.commit()
        self.current = row
        self.filling = True
        self.list.setCurrentRow(row)
        self.filling = False
        self.show_slide()

    # ------------------------------------------------------------ changes

    def pending(self):
        slide = self.book.slides[self.current]
        return any(text.raw() != box.text for text, box in zip(self.boxes, slide.boxes))

    def typed(self):
        self.delay.start()
        self.tell()
        self.textChanged.emit()

    def commit(self):
        """Put what was typed on this slide into the file."""
        self.delay.stop()
        for number, text in enumerate(self.boxes):
            wanted = text.raw()
            if wanted == self.book.slides[self.current].boxes[number].text:
                continue
            if not self.apply(lambda deck: deck.set(self.current, number, wanted), redraw=False):
                text.blockSignals(True)  # refused: show what the file holds
                text.setPlainText("")
                text.insertPlainText(self.book.slides[self.current].boxes[number].text)
                text.blockSignals(False)
        title = f"{self.current + 1}. {self.book.slides[self.current].title[:80]}"
        self.list.item(self.current).setText(title)
        self.tell()

    def move_slide(self, step):
        self.commit()
        start, to = self.current, self.current + step
        if 0 <= to < len(self.book.slides):
            self.current = to
            if not self.apply(lambda deck: deck.move(start, to)):
                self.current = start


class SlideEditor(editor.DataEditor):
    def load(self, path):
        return slides.load(path)

    def parse(self, data):
        return slides.parse(self.path.suffix, data)

    def make_view(self, file):
        return SlideView(file.book)

    def add_tools(self, row):
        self.resize(1000, 720)
        self.text.refused = self.say

    def about(self):
        return (tr("{0} · le texte des diapositives et des notes et l’ordre des diapositives se modifient. La "
                "mise en page n’est pas dessinée ; thème, dispositions, images et le reste sont conservés. "
                "Un texte plus long peut déborder de sa zone.").format(self.path.suffix[1:].upper()))
