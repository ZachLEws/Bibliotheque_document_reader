"""In-app PDF viewer: outline, search matches, bookmarks and side-by-side comparison."""
# Path from repository root: bureau/viewer.py
from pathlib import Path

import pymupdf
from PySide6.QtWidgets import QCompleter

from . import modes
from .bookmarks import excerpt_pdf, markdown
from .config import CFG, keys
from .filetypes import PDF
from .indexing import find_occurrences, needle_spans
from .models import FlowLayout
from .paths import norm
from .printing import print_files
from .windows import restore_geometry, save_geometry

from ._qt import (QApplication, QBuffer, QByteArray, QComboBox, QDesktopServices, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                  QIODevice, QKeySequence, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                  QPdfDocument, QPdfView, QPlainTextEdit, QPointF, QPushButton, QShortcut, QSpinBox, QSplitter,
                  QTabWidget, QTimer, QTreeWidget, QTreeWidgetItem, QUrl, QVBoxLayout, QWidget, Qt)
from .i18n import tr


class Pane(QWidget):
    """One PDF view with its page number. Holds the file in memory, so it is never locked."""
    def __init__(self):
        super().__init__()
        self.data, self.buffer = b"", None
        self.pdf = QPdfDocument(self)
        self.view = QPdfView(self)
        self.view.setDocument(self.pdf)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.page = QSpinBox(minimum=1, maximum=1, keyboardTracking=False)
        self.top = QHBoxLayout()
        self.top.addWidget(QLabel(tr("Page")))
        self.top.addWidget(self.page)
        self.top.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.top)
        layout.addWidget(self.view)
        self.page.valueChanged.connect(lambda n: self.go(n - 1))
        self.view.pageNavigator().currentPageChanged.connect(self.follow)

    def load(self, data):
        old, self.data = self.buffer, data
        self.buffer = QBuffer(self)
        self.buffer.setData(QByteArray(data))
        self.buffer.open(QIODevice.ReadOnly)
        self.pdf.load(self.buffer)
        self.page.setMaximum(max(1, self.pdf.pageCount()))
        if old:
            old.deleteLater()

    def follow(self, number):
        self.page.blockSignals(True)
        self.page.setValue(number + 1)
        self.page.blockSignals(False)

    def go(self, number, x=0, y=0):
        if 0 <= number < self.pdf.pageCount():
            navigator = self.view.pageNavigator()
            if navigator.currentPage() == number:
                navigator.jump(1 if number == 0 else 0, QPointF(), 0)
            navigator.jump(number, QPointF(x, y), 0)
            if y:  # QPdfView goes to the top of the page only: scroll down to the line ourselves
                margins = self.view.documentMargins()
                width = self.view.viewport().width() - margins.left() - margins.right()
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() + round(y * width / self.pdf.pagePointSize(number).width()))
            self.follow(number)

    def current(self):
        return self.page.value() - 1


class Viewer(QDialog):
    """A window of its own: the library stays usable while it is open."""
    def __init__(self, library, doc, hit=None, needles=()):
        super().__init__(None)
        self.library, self.doc, self.key, self.path = library, doc, doc["key"], doc["path"]
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(doc["title"])
        self.needles, self.occurrences, self.at, self.job = [], [], -1, None
        self.original = self.path.read_bytes()

        self.left, self.right = Pane(), Pane()
        self.right.hide()
        self.other = QComboBox(editable=True, insertPolicy=QComboBox.NoInsert, minimumWidth=220)
        self.other.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.other.completer().setFilterMode(Qt.MatchContains)
        self.right.top.insertWidget(0, self.other, 1)
        self.other.activated.connect(lambda _: self.load_other())

        bar = FlowLayout()

        def button(text, action, checkable=False):
            widget = QPushButton(text, autoDefault=False, checkable=checkable)
            widget.clicked.connect(lambda _: action())
            bar.addWidget(widget)
            return widget
        printing = button(tr("Imprimer ({0})").format(keys('print').toString(QKeySequence.NativeText)), self.print)
        printing.setObjectName("primary")
        self.side_button = button(tr("Sommaire et signets"), self.toggle_sidebar, True)
        self.compare_button = button(tr("Comparer"), self.toggle_compare, True)
        self.mark_button = button(tr("Ajouter un signet…"), self.add_bookmark)
        export = self.extract_button = button(tr("Exporter des extraits"), lambda: None)
        menu = QMenu(export)
        menu.addAction(tr("Signets et extraits…"), lambda: self.export(self.bookmarks()))
        self.export_matches = menu.addAction(tr("Passages surlignés par la recherche…"),
                                             lambda: self.export(self.occurrences))
        export.setMenu(menu)
        button(tr("Ouvrir avec mon lecteur PDF"), self.open_external)
        button(tr("Copier le chemin"), lambda: QApplication.clipboard().setText(str(self.path)))
        button(tr("★ Favori"), self.favourite)

        self.matches = QWidget()
        row = QHBoxLayout(self.matches)
        row.setContentsMargins(0, 0, 0, 0)
        self.previous = QPushButton("◀", autoDefault=False, toolTip=tr("Occurrence précédente (Maj+F3)"))
        self.next = QPushButton("▶", autoDefault=False, toolTip=tr("Occurrence suivante (F3)"))
        self.count = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.previous.clicked.connect(lambda _: self.step(-1))
        self.next.clicked.connect(lambda _: self.step(1))
        row.addWidget(self.previous)
        row.addWidget(self.next)
        row.addWidget(self.count, 1)

        self.sidebar = QTabWidget()
        self.outline = QTreeWidget(headerHidden=True)
        self.outline.itemClicked.connect(lambda item, _: self.left.go(item.data(0, Qt.UserRole)))
        self.marks = QListWidget(wordWrap=True)
        self.marks.itemClicked.connect(lambda item: self.left.go(item.data(Qt.UserRole)["page"]))
        marks_page = QWidget()
        marks_layout = QVBoxLayout(marks_page)
        marks_layout.setContentsMargins(0, 0, 0, 0)
        marks_layout.addWidget(self.marks)
        delete = self.delete_mark_button = QPushButton(tr("Supprimer le signet"), autoDefault=False)
        delete.clicked.connect(lambda _: self.delete_bookmark())
        marks_layout.addWidget(delete)
        self.sidebar.addTab(self.outline, tr("Sommaire"))
        self.sidebar.addTab(marks_page, tr("Signets"))

        self.split = QSplitter()
        for widget in (self.sidebar, self.left, self.right):
            self.split.addWidget(widget)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(bar)
        layout.addWidget(self.matches)
        layout.addWidget(self.split, 1)

        self.left.load(self.original)
        self.fill_outline()
        self.fill_bookmarks()
        has_side = bool(self.outline.topLevelItemCount() or self.marks.count())
        self.sidebar.setVisible(has_side)
        self.side_button.setChecked(has_side)

        self.timer = QTimer(self, interval=150, timeout=self.collect)
        QShortcut(keys("print"), self, self.print)
        QShortcut(keys("close"), self, self.reject)
        QShortcut(QKeySequence(Qt.Key_F3), self, lambda: self.step(1))
        QShortcut(QKeySequence("Shift+F3"), self, lambda: self.step(-1))
        offset = len(library.viewers)
        if not restore_geometry(library.settings, self, "viewer_geometry", self.key, offset):
            self.resize(1000, 900)
            if offset:  # do not hide the window already open
                self.move(60 + 30 * offset, 60 + 30 * offset)
        self.apply_mode()
        self.set_search(needles, hit)

    def apply_mode(self):
        organize, windows = modes.visible("organize"), modes.visible("windows")
        self.mark_button.setVisible(organize)
        self.delete_mark_button.setVisible(organize)
        self.extract_button.setVisible(modes.visible("output"))
        if not windows and self.compare_button.isChecked():
            self.compare_button.setChecked(False)
            self.toggle_compare()
        self.compare_button.setVisible(windows)

    # --- outline and bookmarks -------------------------------------------
    def fill_outline(self):
        try:
            with pymupdf.open(stream=self.original, filetype="pdf") as pdf:
                toc = pdf.get_toc(simple=True)
        except Exception:
            toc = []
        parents = []  # (level, item)
        for level, title, page in toc:
            while parents and parents[-1][0] >= level:
                parents.pop()
            item = QTreeWidgetItem(parents[-1][1] if parents else self.outline, [title.strip() or tr("Page {0}").format(page)])
            item.setData(0, Qt.UserRole, page - 1)
            parents.append((level, item))
        self.outline.expandToDepth(0)
        self.sidebar.setTabEnabled(0, bool(toc))
        if not toc:
            self.sidebar.setCurrentIndex(1)

    def bookmarks(self):
        try:
            return self.library.bookmarks.get(self.key)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            QMessageBox.warning(self, tr("Signets"), tr("signets.json est illisible : corrige-le ou renomme-le.\n{0}").format(error))
            return []

    def fill_bookmarks(self):
        self.marks.clear()
        for mark in self.bookmarks():
            detail = mark["note"] or " ".join(mark["text"].split())[:80]
            item = QListWidgetItem(f"p. {mark['page'] + 1}" + (f" : {detail}" if detail else ""), self.marks)
            item.setData(Qt.UserRole, mark)

    def save_bookmarks(self, marks):
        try:
            self.library.bookmarks.put(self.key, marks)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            return QMessageBox.warning(self, tr("Signets"), tr("Non enregistré : {0}").format(error))
        self.fill_bookmarks()

    def page_text(self, number):
        try:
            with pymupdf.open(stream=self.original, filetype="pdf") as pdf:
                text = pdf[number].get_text().strip()
        except Exception:
            text = ""
        if not text:  # a scanned page: what OCR read while indexing
            row = self.library.db.execute("SELECT body FROM pages WHERE name = ? AND page = ?",
                                          (self.key, number)).fetchone()
            text = row[0].strip() if row else ""
        return text

    def add_bookmark(self):
        number = self.left.current()
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Signet, page {0}").format(number + 1))
        dialog.resize(560, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(tr("Sélectionne un extrait à conserver (facultatif)."), wordWrap=True))
        text = QPlainTextEdit(self.page_text(number), readOnly=True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        if 0 <= self.at < len(self.occurrences) and self.occurrences[self.at]["page"] == number:
            first = self.occurrences[self.at]["text"].split()[0]
            text.find(first)
        layout.addWidget(text)
        note = QLineEdit(placeholderText=tr("Note (facultative)"))
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            excerpt = text.textCursor().selectedText().replace("\u2029", "\n").strip()
            self.save_bookmarks([*self.bookmarks(), {"page": number, "text": excerpt, "note": note.text().strip()}])
            self.sidebar.show()
            self.side_button.setChecked(True)
            self.sidebar.setCurrentIndex(1)
        dialog.deleteLater()

    def delete_bookmark(self):
        row = self.marks.currentRow()
        if row >= 0:
            marks = self.bookmarks()
            del marks[row:row + 1]
            self.save_bookmarks(marks)

    def export(self, entries):
        if not entries:
            return QMessageBox.information(self, tr("Exporter"), tr("Rien à exporter. Ajoute d’abord un signet ou fais une recherche."))
        name = tr("{0} - extraits.md").format(self.doc['title']).replace("/", "-").replace("\\", "-")
        target, chosen = QFileDialog.getSaveFileName(
            self, tr("Exporter des extraits"), name, tr("Texte Markdown (*.md);;PDF des pages concernées (*.pdf)"))
        if not target:
            return
        if Path(target).resolve().parent == self.library.lib.resolve():
            return QMessageBox.warning(self, tr("Exporter"), tr("Choisis un dossier hors de la bibliothèque."))
        try:
            if "pdf" in chosen.lower() or target.lower().endswith(".pdf"):
                target = str(Path(target).with_suffix(".pdf"))
                if Path(target).resolve() == self.path.resolve():
                    raise ValueError(tr("choisis un autre nom que celui du document"))
                excerpt_pdf(self.original, entries, target)
            else:
                Path(target).write_text(markdown(self.doc["title"], entries), encoding="utf-8")
        except Exception as error:
            QMessageBox.warning(self, tr("Exporter"), tr("Échec de l’exportation.\n{0}").format(error))

    # --- search matches --------------------------------------------------
    def set_search(self, needles, hit=None):
        """Locate and highlight every match, in a worker process."""
        longer = [n for n in needles if len(n[0]) > 1 or len(n[0][0]) > 2]
        self.needles = longer or list(needles)
        self.occurrences, self.at, self.job = [], -1, None
        self.matches.setVisible(bool(self.needles))
        self.export_matches.setEnabled(False)
        if self.left.data != self.original:
            self.left.load(self.original)
        if hit:
            QTimer.singleShot(100, self, lambda: self.left.go(hit[0]))
        if not self.needles:
            return
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.count.setText(tr("Recherche des occurrences…"))
        indexed = self.library.db.execute("SELECT page, body FROM pages WHERE name = ?", (self.key,))
        scanned = {page for page, body in indexed if needle_spans(norm(body).split(), self.needles)}
        self.job = self.library.paint_submit(find_occurrences, str(self.path), self.needles, scanned, CFG["ocr"])
        self.timer.start()

    def collect(self):
        if not self.job or not self.job.done():
            return
        self.timer.stop()
        job, self.job = self.job, None
        data, self.occurrences = (None, []) if job.cancelled() or job.exception() else job.result()
        if not self.occurrences:
            return self.count.setText(tr("Aucune occurrence repérée dans le texte (le titre ou une étiquette correspond)."))
        self.left.load(data)
        self.export_matches.setEnabled(True)
        self.previous.setEnabled(True)
        self.next.setEnabled(True)
        QTimer.singleShot(100, self, lambda: self.show_match(0))

    def show_match(self, n):
        if not self.occurrences:
            return
        self.at = n % len(self.occurrences)
        match = self.occurrences[self.at]
        pages = len({m["page"] for m in self.occurrences})
        self.count.setText(tr("{0} / {1} · page {2} ({3} page(s) avec résultat) : {4}").format(self.at + 1, len(self.occurrences), match['page'] + 1, pages, match['text'][:140]))
        self.left.go(match["page"], 0, max(0, match["y"] - 40))

    def step(self, by):
        self.show_match(self.at + by)

    # --- comparison ------------------------------------------------------
    def toggle_compare(self):
        show = self.compare_button.isChecked()
        self.right.setVisible(show)
        if not show:
            return
        if not self.other.count():
            self.other.addItem(tr("Ce document : {0}").format(self.doc['title']), self.key)
            for d in sorted(self.library.docs, key=lambda d: norm(d["title"])):
                if d["key"] != self.key and d["kind"] == PDF:
                    self.other.addItem(d["title"], d["key"])
        self.load_other()
        width = self.split.width() - (self.sidebar.width() if self.sidebar.isVisible() else 0)
        self.split.setSizes([self.sidebar.width() if self.sidebar.isVisible() else 0, width // 2, width // 2])

    def compare_with(self, key=None):
        self.compare_button.setChecked(True)
        self.toggle_compare()
        index = self.other.findData(key) if key else -1
        if index >= 0:
            self.other.setCurrentIndex(index)
            self.load_other()

    def load_other(self):
        key = self.other.currentData()
        i = self.library.number.get(key)
        if i is None:
            return
        doc = self.library.docs[i]
        try:
            self.right.load(self.original if key == self.key else doc["path"].read_bytes())
        except OSError as error:
            return QMessageBox.warning(self, tr("Comparer"), str(error))
        answers = sorted(doc["corrige_pages"])
        start = answers[0] - 1 if answers else (1 if key == self.key else 0)
        start = max(0, min(start, self.right.pdf.pageCount() - 1))
        QTimer.singleShot(100, self, lambda: self.right.go(start))

    # --- window ----------------------------------------------------------
    def toggle_sidebar(self):
        self.sidebar.setVisible(self.side_button.isChecked())

    def print(self):
        print_files(self, [self.path], {str(self.path): set(self.doc.get("corrige_pages", []))})

    def report(self, path):
        self.library.report(path)

    def favourite(self):
        self.library.toggle_fav(self.doc)
        self.library.redraw()

    def open_external(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.resolve()))):
            QMessageBox.warning(self, tr("Ouverture"), tr("Impossible d’ouvrir le fichier."))

    def done(self, result):
        if self.library.viewers.get(self.key) is self:
            save_geometry(self.library.settings, self, "viewer_geometry", self.key)
            del self.library.viewers[self.key]
            self.timer.stop()
            for pane in (self.left, self.right):
                pane.pdf.close()
        super().done(result)