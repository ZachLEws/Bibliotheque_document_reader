"""In-app PDF viewer and navigation."""
# Path from repository root: bureau/viewer.py
from .config import keys
from .indexing import highlighted
from .printing import print_files

from ._qt import QBuffer, QByteArray, QDesktopServices, QDialog, QHBoxLayout, QIODevice, QKeySequence, QLabel, QMessageBox, QPdfDocument, QPdfView, QPointF, QPushButton, QShortcut, QTimer, QUrl, QVBoxLayout, Qt

class Viewer(QDialog):
    def __init__(self, parent, doc, hit=None, terms=()):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.path = doc["path"]
        self.setWindowTitle(doc["title"])
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(900, 950)
        self.pdf = QPdfDocument(self)
        self.pdf.load(str(self.path))
        view = QPdfView(self)
        view.setDocument(self.pdf)
        view.setPageMode(QPdfView.PageMode.MultiPage)
        view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        corrected_pages = {str(self.path): set(doc.get("corrige_pages", []))}
        for idx, (text, action) in enumerate((
            (f"Imprimer ({keys('print').toString(QKeySequence.NativeText)})",
             lambda: print_files(self, [self.path], corrected_pages)),
            ("Ouvrir avec mon lecteur PDF", self.open_external),
            ("★ Favori", lambda: parent.toggle_fav(doc)),
        )):
            button = QPushButton(text, autoDefault=False)
            if idx == 0:
                button.setObjectName("primary")
            button.clicked.connect(action)
            bar.addWidget(button)
        bar.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(bar)
        if hit:
            banner = QLabel(f"Page {hit[0] + 1} : {hit[1]}", wordWrap=True, textFormat=Qt.PlainText)
            banner.setStyleSheet("padding: 8px 12px; border-radius: 6px; border: 1px solid rgba(128,128,128,0.35);")
            layout.addWidget(banner)
            QTimer.singleShot(100, self, lambda: view.pageNavigator().jump(hit[0], QPointF(), 0))
        layout.addWidget(view)
        if terms:
            job = parent.paint_submit(highlighted, str(self.path), set(terms))
            timer = QTimer(self, interval=200)

            def swap():
                if job.done():
                    timer.stop()
                    if not job.exception() and job.result():
                        position = view.verticalScrollBar().value()
                        self.buffer = QBuffer(self)
                        self.buffer.setData(QByteArray(job.result()))
                        self.buffer.open(QIODevice.ReadOnly)
                        self.pdf.load(self.buffer)
                        QTimer.singleShot(100, self, lambda: view.verticalScrollBar().setValue(position))
            timer.timeout.connect(swap)
            timer.start()
        QShortcut(keys("print"), self, lambda: print_files(self, [self.path], corrected_pages))
        QShortcut(keys("close"), self, self.reject)

    def done(self, result):
        self.pdf.close()
        super().done(result)

    def open_external(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.resolve()))):
            QMessageBox.warning(self, "Ouverture", "Impossible d’ouvrir le fichier.")
