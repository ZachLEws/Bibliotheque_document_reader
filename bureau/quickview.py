"""Read-only previews: zoomable pictures and PDF pages, text, tables and project README.
Used by the side panel, the detached preview, the Planner and the quick preview window.
Only PDFs reach the PDF code, and nothing here writes to a file."""
# Path from repository root: bureau/quickview.py
import csv
import io
import json
import os
from datetime import datetime
from pathlib import Path

import pymupdf

from . import codeview, filetypes, highlight, outline, programmer, reveal, richdoc, sheets, slides, textfile, workspaces
from .config import keys, style_font
from .indexing import EXTRACTED, TEXT_LIMIT, file_text, has_text
from .printing import page_image
from ._qt import (QAbstractItemView, QColor, QDialog, QHBoxLayout, QImage, QImageReader, QKeySequence, QLabel, QPainter, QPen, QRectF, QTimer,
                  QPixmap, QPushButton, QScrollArea, QShortcut, QSize, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget,
                  QTextBrowser, QTextCursor, QTextDocument, QVBoxLayout, QWidget, Qt)
from .i18n import tr
from .access import unless_button

TABLES = frozenset((".csv", ".tsv"))
ROWS, COLUMNS, PAGES, SIDE = 500, 50, 10, 4000


def details(doc):
    """Where the entry is, when it changed and what was noted about it."""
    path = Path(doc["path"])
    lines = [tr("Emplacement : {0}").format(path)]
    try:
        info = os.stat(path)
        lines.append(tr("Modifié le {0:%Y-%m-%d à %H:%M}").format(datetime.fromtimestamp(info.st_mtime)))
        if doc["kind"] != filetypes.PROJECT:
            size = info.st_size
            lines[-1] += " · " + (tr("{0:.1f} Mo").format(size / 1024 ** 2) if size >= 1024 ** 2 else tr("{0} Ko").format(max(1, round(size / 1024))))
    except OSError:
        lines.append(tr("Fichier introuvable"))
    if doc["kind"] != filetypes.PROJECT and (
            doc["kind"] in (filetypes.PDF, "image") or not (textfile.editable(path) or richdoc.editable(path) or sheets.editable(path)
                                                        or slides.editable(path))):
        lines.append(richdoc.read_only_reason(path))
    if doc.get("language"):
        lines.append(tr("Langage : ") + " · ".join(x for x in (doc["language"], doc["framework"]) if x))
    if doc.get("tags"):
        lines.append(tr("Étiquettes : ") + ", ".join(doc["tags"]))
    if doc.get("notes"):
        lines.append(tr("Notes : ") + doc["notes"])
    return "\n".join(lines)


def message(text):
    return QLabel(text, wordWrap=True, textFormat=Qt.PlainText, alignment=Qt.AlignTop)


def stack(*widgets):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    return box


class Pictures(QWidget):
    """One or several pictures, fitted to the width at first. Buttons or Ctrl+wheel zoom."""
    def __init__(self, images, width):
        super().__init__()
        self.images = [QPixmap.fromImage(image) for image in images]
        widest = max(x.width() for x in self.images)
        self.fit = min(1.0, width / widest)
        self.most = max(1.0, self.fit) * (4 if len(self.images) == 1 else 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        for text, action in (("−", lambda: self.zoom(self.scale / 1.25)), ("+", lambda: self.zoom(self.scale * 1.25)),
                             (tr("Ajuster"), lambda: self.zoom(self.fit)), ("100 %", lambda: self.zoom(1.0))):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        self.percent = QLabel()
        row.addWidget(self.percent)
        row.addStretch()
        layout.addLayout(row)
        self.area = QScrollArea(widgetResizable=True)
        inside = QWidget()
        column = QVBoxLayout(inside)
        self.labels = [QLabel(alignment=Qt.AlignCenter) for _ in self.images]
        for label in self.labels:
            column.addWidget(label)
        column.addStretch()
        self.area.setWidget(inside)
        self.area.viewport().installEventFilter(self)
        layout.addWidget(self.area)
        self.scale = 0
        self.zoom(self.fit)

    def zoom(self, scale):
        self.scale = max(min(self.fit, 0.1), min(self.most, scale))
        for label, picture in zip(self.labels, self.images):
            label.setPixmap(picture.scaled(picture.size() * self.scale, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.percent.setText(f"{round(self.scale * 100)} %")

    def eventFilter(self, watched, event):
        if event.type() == event.Type.Wheel and event.modifiers() & Qt.ControlModifier:
            self.zoom(self.scale * (1.25 if event.angleDelta().y() > 0 else 0.8))
            return True
        return super().eventFilter(watched, event)


def highlight_regions(image, marks):
    """A copy of the picture with these regions, given as fractions of its size, highlighted."""
    image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)  # indexed colors can't be painted
    painter = QPainter(image)
    edge = max(2, image.width() // 400)
    painter.setPen(QPen(QColor(230, 90, 0), edge))
    painter.setBrush(QColor(255, 213, 0, 80))
    for x0, y0, x1, y1 in marks:
        painter.drawRect(QRectF(x0 * image.width() - edge, y0 * image.height() - edge,
                                (x1 - x0) * image.width() + 2 * edge, (y1 - y0) * image.height() + 2 * edge))
    painter.end()
    return image


def picture(path, width, marks=()):
    """marks: regions to highlight, the first of which is scrolled into view."""
    reader = QImageReader(str(path))  # refuses pictures too large to hold in memory
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > SIDE:
        reader.setScaledSize(size.scaled(SIDE, SIDE, Qt.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return message(tr("Aperçu impossible pour cette image."))
    if not marks:
        return Pictures([image], width)
    view = Pictures([highlight_regions(image, marks)], width)
    x0, y0, x1, y1 = marks[0]

    def show_first():
        shown = view.labels[0].pixmap()
        left = view.labels[0].x() + (view.labels[0].width() - shown.width()) // 2
        view.area.ensureVisible(left + int((x0 + x1) / 2 * shown.width()),
                                view.labels[0].y() + int((y0 + y1) / 2 * shown.height()))
    QTimer.singleShot(0, view, show_first)  # once laid out
    return stack(message(tr("Texte recherché surligné dans l’image.")), view)


def pages(path, width):
    with pymupdf.open(path) as pdf:
        total = len(pdf)
        widths = [pdf[n].rect.width for n in range(min(PAGES, total))]
    images = [page_image(path, n, int(72 * max(900, width) / size), False) for n, size in enumerate(widths)]
    if not images:
        return message(tr("Ce PDF n’a aucune page."))
    view = Pictures(images, width)
    return view if total <= PAGES else stack(view, message(tr("Les {0} premières pages sur {1}.").format(PAGES, total)))


def table(rows, header=None):
    shown = rows[:ROWS]
    columns = min(COLUMNS, max([len(header or []), *(len(row) for row in shown)], default=0))
    widget = QTableWidget(len(shown), columns)
    widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
    if header:
        widget.setHorizontalHeaderLabels([str(x) for x in header[:columns]])
    for r, row in enumerate(shown):
        for c, value in enumerate(row[:columns]):
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            widget.setItem(r, c, QTableWidgetItem(text[:2000]))
    widget.resizeColumnsToContents()
    for c in range(columns):
        widget.setColumnWidth(c, max(90, min(widget.columnWidth(c) + 24, 320)))
    if len(rows) <= ROWS:
        return widget
    return stack(widget, message(tr("Les {0} premières lignes seulement.").format(ROWS)))


def parse_csv(text, suffix):
    if suffix == ".tsv":
        delimiter = "\t"
    else:
        try:  # French spreadsheets separate with ";"
            delimiter = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


def plain(text, language=highlight.TEXT):
    return codeview.CodeView(text, language)


def oversized(widget, path, edit):
    """Say that only the start is shown, and offer to open the whole file. edit(path, line) does it."""
    packed = path.suffix.lower() in EXTRACTED
    note = message(tr("Fichier trop volumineux pour l’aperçu : seuls les {0} 000 premiers caractères au plus "
            "sont affichés.").format(TEXT_LIMIT // 1000))
    if not edit:
        return stack(note, widget)
    button = QPushButton(tr("Ouvrir le fichier") if packed else tr("Ouvrir dans l’éditeur"), autoDefault=False)

    def run():
        editor = widget.findChild(codeview.CodeEdit) if not isinstance(widget, codeview.CodeView) else widget.editor
        line = editor.textCursor().blockNumber() + 1 if editor and not packed else 1
        edit(path, line if line > 1 else None)  # None: the editor goes to what is searched
    button.clicked.connect(lambda _: run())
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(note, 1)
    layout.addWidget(button)
    box = stack(row, widget)
    box.layout().setStretch(1, 1)
    return box


class Markdown(QTextBrowser):
    """Formatted Markdown that loads nothing and follows no link: a document may name any
    file or network share."""
    def __init__(self, text):
        super().__init__()
        self.setOpenLinks(False)
        self.document().setMarkdown(text, QTextDocument.MarkdownNoHTML | QTextDocument.MarkdownDialectGitHub)
        self.moveCursor(QTextCursor.Start)  # it is left at the end, and the view follows it

    def loadResource(self, kind, name):
        return None


class MarkdownView(QWidget):
    """Formatted Markdown with the outline of its headings. blocks: the shown heading of each
    one, None if they can't be matched: a chosen heading then opens the source at its line."""
    def __init__(self, browser, found, blocks, text):
        super().__init__()
        self.browser, self.found, self.blocks, self.text, self.source = browser, found, blocks, text, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addStretch()
        self.back = QPushButton(tr("Version mise en forme"), autoDefault=False)
        self.back.clicked.connect(lambda _: self.show_source(False))
        row.addWidget(self.back)
        self.back.hide()
        self.outline_button = QPushButton(tr("Plan"), autoDefault=False, checkable=True)
        row.addWidget(self.outline_button)
        layout.addLayout(row)
        split = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        self.outline = codeview.OutlinePanel(self.go_to_line)
        split.addWidget(self.outline)
        self.pages = QStackedWidget()
        self.pages.addWidget(browser)
        split.addWidget(self.pages)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 600])
        layout.addWidget(split, 1)
        self.outline.hide()
        self.analysed = None
        self.outline_button.toggled.connect(self.show_outline)
        self.outline_button.setChecked(workspaces.registry().value(codeview.OUTLINE, "") == "1")

    def show_outline(self, on):
        store = workspaces.registry()
        store.setValue(codeview.OUTLINE, "1" if on else "0")
        store.sync()
        self.outline.setVisible(on)
        if on:
            self.read_outline()

    def read_outline(self):
        self.outline.show_outline(self.found, "markdown")

    def show_source(self, on):
        if on and not self.source:
            self.source = codeview.CodeEdit(self.text, "markdown")
            self.source.set_numbers(codeview.line_numbers())
            self.pages.addWidget(self.source)
        self.pages.setCurrentWidget(self.source if on else self.browser)
        self.back.setVisible(on)

    def go_to_line(self, line):
        """Scroll the formatted text to the heading written on this line."""
        if self.blocks is None:
            self.show_source(True)
            return self.source.go_to_line(line)
        number = next(n for n, symbol in enumerate(self.found.symbols) if symbol.line == line)
        cursor = QTextCursor(self.blocks[number])
        bar = self.browser.verticalScrollBar()
        self.browser.setTextCursor(cursor)
        bar.setValue(bar.value() + self.browser.cursorRect(cursor).top())


def markdown_outline(browser, text):
    """The formatted view, with an outline if the file has headings."""
    found = outline.outline(text.replace("\r\n", "\n").replace("\r", "\n"), "markdown")
    blocks, block = [], browser.document().begin()
    while block.isValid():
        if block.blockFormat().headingLevel():
            blocks.append(block)
        block = block.next()
    if not found.symbols:
        return browser
    # past the end of a partial outline, the shown headings are simply not listed
    matched = len(blocks) == len(found.symbols) or found.note and len(blocks) > len(found.symbols)
    return MarkdownView(browser, found, blocks if matched else None, text)


def text_preview(path, edit=None):
    text = file_text(path)
    truncated = len(text) >= TEXT_LIMIT or path.stat().st_size > TEXT_LIMIT and path.suffix.lower() not in EXTRACTED
    if not text.strip():
        return message(tr("Fichier vide, binaire ou illisible : aucun texte à afficher."))
    widget = shown_text(path, text, truncated)
    if isinstance(widget, Markdown):
        widget = markdown_outline(widget, text)
    view = widget if isinstance(widget, (codeview.CodeView, MarkdownView)) else None
    if view and view.outline:
        view.outline.truncated = truncated
        view.analysed = None
        if edit and path.suffix.lower() not in EXTRACTED:
            view.outline.set_opener(lambda line: edit(path, line))
        if not view.outline.isHidden():
            view.read_outline()
    return oversized(widget, path, edit) if truncated else widget


def shown_text(path, text, truncated):
    """A table, formatted Markdown or highlighted text, from what the file holds."""
    suffix = path.suffix.lower()
    if suffix in TABLES:
        try:
            rows = parse_csv(text, suffix)
            return table(rows[1:], rows[0])  # the first line names the columns
        except csv.Error:
            return plain(text)
    if suffix == ".json" and not truncated:
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return plain(text, "json")
        if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
            header = list(dict.fromkeys(k for row in data[:ROWS] for k in row))
            return table([[row.get(k, "") for k in header] for row in data], header)
        if isinstance(data, dict) and data and not any(isinstance(x, (dict, list)) for x in data.values()):
            return table([list(item) for item in data.items()], [tr("Clé"), tr("Valeur")])
        return plain(json.dumps(data, ensure_ascii=False, indent=2), "json")
    if suffix in (".md", ".markdown"):
        return Markdown(text)
    return plain(text, highlight.TEXT if suffix in EXTRACTED else highlight.language_of(path, text))


def project_preview(folder, edit=None):
    """The project's README, else the list of what is at its top. The Programmer workspace adds
    a tab for each manifest."""
    if programmer.active():
        files = [x for x in filetypes.key_files(folder) if readable(x)]
        if files:
            tabs = QTabWidget()
            for path in files:
                tabs.addTab(text_preview(path, edit), path.name.replace("&", "&&"))
            return tabs
    try:
        with os.scandir(folder) as listing:
            entries = list(listing)
    except OSError:
        return message(tr("Dossier illisible."))
    files = {x.name.casefold(): x.path for x in entries if x.is_file(follow_symlinks=False)}
    readme = next((Path(files[name]) for name in filetypes.READMES if name in files), None)
    if readme and readable(readme):
        return text_preview(readme, edit)
    names = sorted((x.name + ("/" if x.is_dir(follow_symlinks=False) else "") for x in entries), key=str.casefold)
    return stack(message(tr("Aucun README. Contenu du projet :")), plain("\n".join(names[:ROWS])))


def readable(path):
    """A regular file on this computer: reading an online-only file would download it."""
    return os.path.isfile(path) and not getattr(os.stat(path), "st_file_attributes", 0) & filetypes.ONLINE_ONLY


def script(path):
    """A file without extension that starts with #!, shown as the script it is."""
    if path.suffix:
        return False
    with open(path, "rb") as file:
        return file.read(2) == b"#!"


def preview_kind(path, kind):
    """How a file is previewed: "pages", "picture", "text" or None."""
    if kind == filetypes.PDF:
        return "pages"
    if kind == "image":
        return "picture"
    if kind == "code" or has_text(path) or script(path):
        return "text"


def body(doc, width=700, edit=None, marks=()):
    """The widget showing the content of an entry, whatever its kind. edit(path, line) opens a
    text file too long to be shown whole. marks: regions of an image to highlight."""
    path, kind = Path(doc["path"]), doc["kind"]
    try:
        if kind == filetypes.PROJECT:
            widget = project_preview(path, edit)
        elif not path.is_file():
            widget = message(tr("Ce fichier n’existe plus."))
        elif not readable(path):
            widget = message(tr("Fichier en ligne seulement : ouvre-le pour le télécharger."))
        elif how := preview_kind(path, kind):
            if how == "text":
                widget = text_preview(path, edit)
            else:
                widget = picture(path, width, marks) if how == "picture" else pages(path, width)
        else:
            widget = message(tr("Pas d’aperçu intégré pour ce format. Utilise « Ouvrir »."))
    except Exception as error:  # a damaged file must not stop the window
        widget = message(tr("Aperçu impossible.\n{0}").format(error))
    return widget


class QuickView(QDialog):
    """A look at one entry. Space or Escape closes it, Enter opens the entry."""
    def __init__(self, parent, library, doc):
        from . import actions  # actions imports this module
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Aperçu : {0}").format(doc['title']))
        self.resize(QSize(820, 700))
        self.library, self.key, self.doc = library, doc["key"], doc
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        title = QLabel(doc["title"], wordWrap=True, textFormat=Qt.PlainText)
        style_font(title, "title")
        layout.addWidget(title)
        info = message(details(doc))
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(info)
        if note := library.image_note(doc):
            layout.addWidget(message(note))
        layout.addWidget(body(doc, 760, actions.editor_opener(library, doc, self), library.image_marks(doc)), 1)
        row = QHBoxLayout()
        row.addStretch()
        if doc["key"] in library.number:  # editing is for the files of the library
            row.addWidget(actions.edit_button(library, doc, self, before=self.close))
        shown = QPushButton(reveal.title(), autoDefault=False)
        shown.clicked.connect(lambda _: reveal.show(doc["path"], self))
        row.addWidget(shown)
        for text, action in ((tr("Ouvrir"), self.open), (tr("Fermer"), self.close)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        layout.addLayout(row)
        for key in (QKeySequence(Qt.Key_Space), keys("close")):
            QShortcut(key, self, unless_button(self.close))
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), self, unless_button(self.open))

    def open(self):
        i = self.library.number.get(self.key)
        self.close()
        if i is not None:
            self.library.open_document(i)
        elif filetypes.kind_of(self.doc["path"].name):
            self.library.open_with_system(self.doc)
