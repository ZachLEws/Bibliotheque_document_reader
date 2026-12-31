"""Two text or code files side by side, line by line. Both are only ever read."""
# Path from repository root: bureau/compare.py
import os
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path

from PySide6.QtWidgets import QCompleter

from . import codeview, filetypes, highlight, textfile
from .paths import norm
from ._qt import (QColor, QComboBox, QDialog, QFileDialog, QHBoxLayout, QKeySequence, QLabel, QPushButton, QShortcut,
                  QSplitter, QTextCursor, QTextEdit, QTextFormat, QVBoxLayout, Qt)
from .i18n import tr

LINES = 20_000
EXACT_LINES = 3000  # beyond this, frequent lines don't anchor the comparison: it would take half a minute
COLORS = {"dark": {"removed": "#4b1c1c", "added": "#1d4425", "changed": "#4a3e10", "empty": "#2b2b2b"},
          "light": {"removed": "#ffd7d5", "added": "#d2f4d3", "changed": "#fff0b8", "empty": "#e8e8e8"}}
SIGNS = {"removed": "−", "added": "+", "changed": "~"}  # the difference shows without the colours too
UNSUPPORTED = tr("Format non pris en charge : seuls les fichiers de texte et de code se comparent ligne par ligne.")


class Unreadable(Exception):
    """Why a file can't be compared. The message is shown to the user."""


def comparable(path):
    return textfile.editable(path)


def read(path):
    """(bytes, lines, encoding) of a text file."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        raise Unreadable(tr("Un PDF se compare avec un autre PDF, à partir de son menu « Comparer »."))
    if not comparable(path):
        raise Unreadable(UNSUPPORTED)
    try:
        info = os.stat(path)
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise Unreadable(tr("Ce fichier est en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if info.st_size > textfile.EDIT_LIMIT:
            raise Unreadable(tr("Ce fichier dépasse {0} Mo : il est trop gros pour être comparé ici.").format(textfile.EDIT_LIMIT // 1024 ** 2))
        data = path.read_bytes()
        text, encoding = textfile.decode(data)
    except OSError as error:
        raise Unreadable(tr("Lecture impossible.\n{0}").format(error)) from error
    except textfile.NotEditable as error:
        raise Unreadable(tr("Ce fichier semble binaire ou son encodage n’est pas reconnu.")) from error
    lines = textfile.NEWLINE.split(text.replace("\u2028", " ").replace("\u2029", " "))
    if lines[-1] == "":  # the end of the last line, not one more line
        lines.pop()
    if len(lines) > LINES:
        raise Unreadable(tr("Ce fichier dépasse {0} lignes : il est trop long pour être comparé ici.").format(LINES))
    return data, lines, encoding


def aligned(left, right):
    """Both sides as rows of the same length, [(line number or None, text, tag)], and the row
    where each block of differences starts. Tags: "", "removed", "added", "changed", "empty"."""
    one, two, blocks = [], [], []
    for operation, a, b, c, d in SequenceMatcher(None, left, right, autojunk=max(len(left), len(right)) > EXACT_LINES).get_opcodes():
        if operation != "equal":
            blocks.append(len(one))
        for n in range(max(b - a, d - c)):
            for side, lines, at, end, alone in ((one, left, a + n, b, "removed"), (two, right, c + n, d, "added")):
                if at >= end:
                    side.append((None, "", "empty"))
                else:
                    tag = "" if operation == "equal" else "changed" if operation == "replace" \
                        and a + n < b and c + n < d else alone
                    side.append((at + 1, lines[at], tag))
    return one, two, blocks


def differences(first, second):
    """What differs in how two files with the same lines are written."""
    found = []
    if first[2] != second[2]:
        names = textfile.ENCODING_NAMES
        found.append(tr("encodage ({0} / {1})").format(names[first[2]], names[second[2]]))
    texts = [textfile.decode(x[0])[0] for x in (first, second)]
    if len({tuple(sorted(set(textfile.NEWLINE.findall(t)))) for t in texts}) > 1:
        found.append(tr("fins de ligne"))
    if texts[0].endswith(("\n", "\r")) != texts[1].endswith(("\n", "\r")):
        found.append(tr("saut de ligne final"))
    return found


def summary(first, second, one, two, blocks):
    size = tr("{0} ligne(s) à gauche, {1} à droite.").format(len(first[1]), len(second[1]))
    if first[0] == second[0]:
        return tr("Fichiers identiques. {0}").format(size)
    if not blocks:
        return (tr("Même texte, mais les fichiers diffèrent : {0}. {1}").format(', '.join(differences(first, second)) or 'octets', size))
    count = {tag: sum(row[2] == tag for row in side) for side, tag in ((one, "removed"), (two, "added"), (two, "changed"))}
    return (tr("{0} bloc(s) de différences : {1} ligne(s) modifiée(s), {2} ajoutée(s) (+), {3} retirée(s) "
            "(−). {4}").format(len(blocks), count['changed'], count['added'], count['removed'], size))


class DiffEdit(codeview.CodeEdit):
    outlined = False  # rows are added to line both texts up
    tr("""A side of the comparison: differing lines are coloured, and the numbers are those of the file.""")
    def __init__(self, text, language, rows):
        self.rows = rows
        super().__init__(text, language)

    def label(self, number):
        line, _, tag = self.rows[number] if number < len(self.rows) else (None, "", "")
        return f"{SIGNS.get(tag, '')} {line}" if line else ""

    def gutter_width(self):
        width = super().gutter_width()
        return width and width + int(self.fontMetrics().horizontalAdvance("− "))

    def extra_marks(self):
        marks, colors = [], COLORS[self.theme]
        for n, (_, _, tag) in enumerate(self.rows):
            if tag:
                mark = QTextEdit.ExtraSelection()
                mark.format.setBackground(QColor(colors[tag]))
                mark.format.setProperty(QTextFormat.FullWidthSelection, True)
                mark.cursor = QTextCursor(self.document().findBlockByNumber(n))
                marks.append(mark)
        return marks


class TextCompare(QDialog):
    """A window of its own, like the PDF viewer."""
    def __init__(self, library, doc, other=None):
        super().__init__(None)
        self.path, self.other_path, self.blocks, self.at = Path(doc["path"]), None, [], -1
        self.first = read(self.path)  # raises Unreadable before any window shows
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Comparer : {0}").format(doc['title']))
        self.resize(1200, 800)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        name = QLabel(tr("Gauche : {0}").format(self.path.name), textFormat=Qt.PlainText)
        name.setToolTip(str(self.path))
        top.addWidget(name, 1)
        top.addWidget(QLabel(tr("Droite :")))
        self.other = QComboBox(editable=True, insertPolicy=QComboBox.NoInsert, minimumWidth=320)
        self.other.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.other.completer().setFilterMode(Qt.MatchContains)
        for d in sorted(library.docs, key=lambda d: norm(d["key"])):
            if d["key"] != doc["key"] and d["kind"] != filetypes.PROJECT and d["key"] not in library.offline \
                    and comparable(d["path"]):
                self.other.addItem(d["key"], str(d["path"]))
        self.other.setCurrentIndex(-1)
        self.other.lineEdit().setPlaceholderText(tr("Choisir un fichier de la bibliothèque"))
        self.other.activated.connect(lambda _: self.load(self.other.currentData()))
        top.addWidget(self.other, 2)
        browse = QPushButton(tr("Autre fichier…"), autoDefault=False)
        browse.clicked.connect(lambda _: self.browse())
        top.addWidget(browse)
        layout.addLayout(top)

        row = QHBoxLayout()
        self.previous = QPushButton("◀", autoDefault=False, toolTip=tr("Différence précédente (Maj+F7)"))
        self.next = QPushButton("▶", autoDefault=False, toolTip=tr("Différence suivante (F7)"))
        self.status = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        for button, by in ((self.previous, -1), (self.next, 1)):
            button.clicked.connect(lambda _, b=by: self.step(b))
            row.addWidget(button)
        row.addWidget(self.status, 1)
        layout.addLayout(row)
        self.split = QSplitter()
        layout.addWidget(self.split, 1)
        self.views = []
        QShortcut(QKeySequence(Qt.Key_F7), self, lambda: self.step(1))
        QShortcut(QKeySequence("Shift+F7"), self, lambda: self.step(-1))

        chosen = None if other is None else str(other)
        self.load(chosen)
        if chosen:
            self.other.setCurrentIndex(self.other.findData(chosen))

    def browse(self):
        name = QFileDialog.getOpenFileName(self, tr("Comparer avec"), str(self.path.parent))[0]
        if name:
            self.other.setCurrentIndex(-1)
            self.other.setEditText(Path(name).name)
            self.load(name)

    def load(self, path):
        """Show the comparison with this file, or say why there is none."""
        for view in self.views:
            view.hide()
            view.setParent(None)
            view.deleteLater()
        self.views, self.blocks, self.at, self.other_path = [], [], -1, None
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        if not path:
            return self.status.setText(tr("Choisis le fichier à comparer."))
        try:
            second = read(path)
        except Unreadable as reason:
            return self.status.setText(f"{Path(path).name} : {reason}")
        self.other_path = Path(path)
        one, two, self.blocks = aligned(self.first[1], second[1])
        for rows, file in ((one, self.path), (two, self.other_path)):
            text = "\n".join(row[1] for row in rows)
            language = highlight.language_of(file.name, text)
            view = codeview.CodeView(text, language, partial(DiffEdit, rows=rows))
            view.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)  # same height: rows stay level
            self.split.addWidget(view)
            self.views.append(view)
        left, right = (view.editor for view in self.views)
        for bar in ("verticalScrollBar", "horizontalScrollBar"):
            getattr(left, bar)().valueChanged.connect(getattr(right, bar)().setValue)
            getattr(right, bar)().valueChanged.connect(getattr(left, bar)().setValue)
        self.status.setText(summary(self.first, second, one, two, self.blocks))
        self.previous.setEnabled(bool(self.blocks))
        self.next.setEnabled(bool(self.blocks))

    def step(self, by):
        if not self.blocks:
            return
        self.at = (self.at + by) % len(self.blocks) if self.at >= 0 or by > 0 else len(self.blocks) - 1
        for view in self.views:
            view.editor.setTextCursor(QTextCursor(view.editor.document().findBlockByNumber(self.blocks[self.at])))
            view.editor.centerCursor()
