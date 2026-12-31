"""PDF print setup, preview, page layout, and output helpers."""
# Path from repository root: bureau/printing.py
import csv
import io
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cards, modes, textfile, workspaces
from .config import CFG, keys
from .filetypes import ONLINE_ONLY, is_pdf
from .indexing import font_trouble
from .pdfout import PAPER, filter_print_pages, number_pages, parse_pages, same_copy, same_file, stamp, stamped
import pymupdf

from ._qt import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QImage, QImageReader, QLabel, QLineEdit, QMessageBox, QPageLayout, QPageRanges, QPainter, QPixmap, QPrintDialog, QPrinter, QPrinterInfo, QProgressDialog, QPushButton, QRect, QScrollArea, QShortcut, QSpinBox, QTransform, QVBoxLayout, Qt
from .i18n import tr

def app_print_dialog(parent, printer, total):
    """Our own print options, without the Windows 11 dialog."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Imprimer"))
    form = QFormLayout(dialog)
    name, paper, turn, sides = QComboBox(), QComboBox(), QComboBox(), QComboBox()
    name.addItems(QPrinterInfo.availablePrinterNames())
    if not name.count():
        QMessageBox.warning(parent, tr("Impression"), tr("Aucune imprimante trouvée."))
        return False

    def fill_paper():
        info = QPrinterInfo.printerInfo(name.currentText())
        paper.clear()
        for size in info.supportedPageSizes():
            paper.addItem(size.name(), size)
        paper.setCurrentIndex(max(0, paper.findText(info.defaultPageSize().name())))
    name.currentTextChanged.connect(fill_paper)
    name.setCurrentText(QPrinterInfo.defaultPrinterName())
    fill_paper()
    turn.addItem(tr("Portrait"), QPageLayout.Portrait)
    turn.addItem(tr("Paysage"), QPageLayout.Landscape)
    for text, value in ((tr("Recto"), QPrinter.DuplexNone), (tr("Recto verso, bord long"), QPrinter.DuplexLongSide),
                        (tr("Recto verso, bord court"), QPrinter.DuplexShortSide)):
        sides.addItem(text, value)
    copies, gray = QSpinBox(minimum=1, maximum=99), QCheckBox()
    copies.setValue(printer.copyCount())
    first = QSpinBox(minimum=1, maximum=total)
    last = QSpinBox(minimum=1, maximum=total, value=total)
    for text, widget in ((tr("Imprimante"), name), (tr("Papier"), paper), (tr("Orientation"), turn), (tr("Côtés"), sides),
                         ("Copies", copies), (tr("Noir et blanc"), gray), (tr("De la page"), first), (tr("À la page"), last)):
        form.addRow(text, widget)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.Accepted:
        return False
    printer.setPrinterName(name.currentText())
    if paper.currentData():
        printer.setPageSize(paper.currentData())
    printer.setPageOrientation(turn.currentData())
    printer.setDuplex(sides.currentData())
    printer.setCopyCount(copies.value())
    printer.setColorMode(QPrinter.GrayScale if gray.isChecked() else QPrinter.Color)
    ranges = QPageRanges()
    ranges.addRange(first.value(), max(first.value(), last.value()))
    printer.setPageRanges(ranges)
    return True

def progress(parent, text, total):
    box = QProgressDialog(text, tr("Annuler"), 0, total, parent)
    box.setWindowModality(Qt.WindowModal)
    box.setMinimumDuration(0)
    box.setValue(0)
    return box

def page_image(path, n, dpi, gray, stamps=None, number=None, total=None):
    with pymupdf.open(path) as pdf:
        stamp(pdf[n], stamps, number, total)  # in memory only: the file is never saved
        pix = pdf[n].get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
    fmt = QImage.Format_Grayscale8 if gray else QImage.Format_RGB888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()

def fitted(image, area):
    size = image.size().scaled(area.size(), Qt.KeepAspectRatio)
    return QRect(area.topLeft(), size)

GRIDS = {"one": (1, 1), "two": (2, 1), "book": (2, 1), "trifold": (3, 1), "zine": (4, 2), "contact": (4, 4)}
PORTRAIT = ("one", "contact")
FOLDED = ("zine", "trifold")  # the grid must follow the paper, not the printer's margins
# Reading order of the pages on each side of one folded sheet
FOLDS = {"trifold": ([1, 5, 0], [2, 3, 4]), "zine": ([4, 3, 2, 1, 5, 6, 7, 0],)}

def impose(pages, mode):
    """Printed sides, each a list of cells, row by row. mode: a key of GRIDS."""
    if mode == "one":
        return [[p] for p in pages]
    if mode == "contact":
        pages = list(dict.fromkeys(pages))  # an overview shows each page once
        return [(pages[i:i + 16] + [None] * 16)[:16] for i in range(0, len(pages), 16)]
    units = []
    for page in pages:  # "two" keeps copies of a document together; the folded layouts keep each copy apart
        before = units[-1][-1] if units else None
        if not before or page[0] != before[0] or (mode != "two" and not same_copy(before, page)):
            units.append([])
        units[-1].append(page)
    sides = []
    for unit in units:
        if mode == "two":
            sides += [(unit[i:i + 2] + [None])[:2] for i in range(0, len(unit), 2)]
        elif mode == "book":
            unit = unit + [None] * (-len(unit) % 4)
            n = len(unit)
            for i in range(n // 4):
                sides += [[unit[n - 1 - 2 * i], unit[2 * i]], [unit[2 * i + 1], unit[n - 2 - 2 * i]]]
        else:
            size = sum(map(len, FOLDS[mode]))
            unit = unit + [None] * (-len(unit) % size)
            for start in range(0, len(unit), size):
                sides += [[unit[start + i] for i in order] for order in FOLDS[mode]]
    return sides

def draw_side(painter, area, cells, dpi, gray, mode=None, stamps=None):
    """cells hold (path, page) or (path, page, number, total)."""
    columns, rows = GRIDS.get(mode, (len(cells), 1))
    width, height = area.width() // columns, area.height() // rows
    if mode in ("zine", "contact"):
        dpi = max(30, dpi // columns)
    for i, item in enumerate(cells):
        if not item:
            continue
        cell = QRect(area.x() + i % columns * width, area.y() + i // columns * height, width, height)
        if mode in FOLDED or mode == "contact":
            pad = max(1, width // 25)
            cell = cell.adjusted(pad, pad, -pad, -pad)
        caption = None
        if mode == "contact":
            line = max(8, cell.height() // 12)
            caption = QRect(cell.x(), cell.bottom() - line, cell.width(), line)
            cell = cell.adjusted(0, 0, 0, -line)
        image = page_image(item[0], item[1], dpi, gray, None if caption else stamps, *item[2:])
        if mode == "zine" and i < columns:  # the top row reads upside down until the sheet is folded
            image = image.transformed(QTransform().rotate(180))
        target = fitted(image, cell)
        target.moveCenter(cell.center())
        painter.drawImage(target, image)
        if caption:
            painter.save()
            painter.drawRect(target)
            font = painter.font()
            font.setPixelSize(max(6, caption.height() * 2 // 3))
            painter.setFont(font)
            number = f" · p. {item[1] + 1}"
            metrics = painter.fontMetrics()
            name = metrics.elidedText(Path(item[0]).stem, Qt.ElideMiddle, caption.width() - metrics.horizontalAdvance(number))
            painter.drawText(caption, Qt.AlignCenter, name + number)
            painter.restore()

def load_stamps():
    """The header and footer chosen last in this workspace. The draft or corrected mark is never remembered."""
    try:
        saved = json.loads(workspaces.store_for().value("stamps", "{}"))
        return {"label": str(saved.get("label", "")), "date": bool(saved.get("date")),
                "numbers": bool(saved.get("numbers")), "status": ""}
    except (ValueError, TypeError, AttributeError):
        return {"label": "", "date": False, "numbers": False, "status": ""}

def ask_stamps(parent, current):
    """The new header and footer choices, or None if cancelled."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("En-tête et pied de page"))
    form = QFormLayout(dialog)
    label = QLineEdit(current["label"], placeholderText=tr("Classe, projet… (facultatif)"))
    day, numbers = QCheckBox(), QCheckBox()
    day.setChecked(current["date"])
    numbers.setChecked(current["numbers"])
    status = QComboBox()
    for text, value in ((tr("Aucune"), ""), (tr("Brouillon"), "draft"), (tr("Version corrigée"), "corrected")):
        status.addItem(text, value)
    status.setCurrentIndex(max(0, status.findData(current["status"])))
    for text, widget in ((tr("En-tête"), label), (tr("Date du jour"), day), (tr("Page X / Y"), numbers), (tr("Mention"), status)):
        form.addRow(text, widget)
    form.addRow(QLabel(tr("Écrit dans la marge des pages. Les fichiers d’origine ne sont pas modifiés."), wordWrap=True))
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    accepted = dialog.exec() == QDialog.Accepted
    chosen = {"label": label.text().strip(), "date": day.isChecked(), "numbers": numbers.isChecked(),
              "status": status.currentData()}
    dialog.deleteLater()
    if not accepted:
        return None
    workspaces.store_for().setValue("stamps", json.dumps({k: v for k, v in chosen.items() if k != "status"}))
    return chosen

class Preview(QDialog):
    """Renders only the sheet on screen."""
    def __init__(self, parent, paths, corrected_pages=None, content="all", layout="one"):
        super().__init__(parent)
        self.setWindowTitle(tr("Aperçu avant impression"))
        self.resize(800, 900)
        self.corrected_pages = corrected_pages or {}
        self.pages, self.unreadable = [], {}
        for path in paths:
            try:
                with pymupdf.open(path) as pdf:
                    if pdf.needs_pass:
                        self.unreadable[path] = tr("protégé par mot de passe")
                        continue
                    self.pages += [(path, n) for n in range(len(pdf))]
            except Exception:
                self.unreadable[path] = tr("PDF illisible")
        self.stamps = load_stamps()
        if self.unreadable:  # only an original PDF can be: converted copies were just made
            QMessageBox.warning(parent, tr("Impression"), tr("Documents laissés de côté :\n") + "\n".join(
                f"- {Path(path).name} : {why}" for path, why in list(self.unreadable.items())[:15]))
        self.printer = QPrinter(QPrinter.HighResolution)  # native format
        self.sheet = QSpinBox(minimum=1, prefix=tr("Page "))
        self.zoom = QSpinBox(minimum=50, maximum=300, value=100, singleStep=25, suffix=" %")
        self.count = QLabel()
        self.mode = QComboBox()
        for text, value in ((tr("1 page par face"), "one"), (tr("2 pages par face"), "two"), (tr("Livret"), "book"),
                            (tr("Dépliant 3 volets"), "trifold"), (tr("Mini-zine 8 pages"), "zine"), (tr("Planche contact"), "contact")):
            if value in ("one", "two") or modes.visible("output") or (value == "book" and modes.teaching()):
                self.mode.addItem(text, value)
        self.content = QComboBox()
        for text, value in ((tr("Tout"), "all"), (tr("Exercices"), "exercises"), (tr("Corrigé"), "answers")):
            self.content.addItem(text, value)
        self.mode.setCurrentIndex(max(0, self.mode.findData(layout)))
        self.content.setCurrentIndex(max(0, self.content.findData(content)))
        self.copies = QSpinBox(minimum=1, maximum=99)
        self.set_default_copies()
        self.content.currentIndexChanged.connect(self.set_default_copies)
        self.canvas = QLabel(alignment=Qt.AlignCenter)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.canvas)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self.mode)
        bar.addWidget(QLabel(tr("Imprimer :")))
        for widget in (self.content, self.sheet, self.count, self.zoom):
            bar.addWidget(widget)
        bar.addStretch()
        bar.addWidget(QLabel(tr("Copies :")))
        bar.addWidget(self.copies)
        layout.addLayout(bar)
        second = QHBoxLayout()
        second.setSpacing(8)
        self.page_spec = QLineEdit(placeholderText=tr("Toutes (ex. : 1-3, 5, 8-)"))
        self.page_spec.setToolTip(tr("Pages gardées dans chaque document"))
        self.page_spec.setMaximumWidth(220)
        self.stamp_button = QPushButton(autoDefault=False)
        self.stamp_button.clicked.connect(lambda _: self.edit_stamps())
        second.addWidget(QLabel(tr("Pages :")))
        second.addWidget(self.page_spec)
        second.addWidget(self.stamp_button)
        second.addStretch()
        layout.addLayout(second)
        if not modes.visible("output"):
            for index in range(second.count()):
                widget = second.itemAt(index).widget()
                # a header or footer already in use stays shown, so that it can be turned off
                if widget and not (widget is self.stamp_button and stamped(self.stamps)):
                    widget.hide()
        layout.addWidget(scroll)
        nav = QHBoxLayout()
        nav.setSpacing(10)
        for text, step in ((tr("◀ Page précédente"), -1), (tr("Page suivante ▶"), 1)):
            arrow = QPushButton(text, autoDefault=False)
            arrow.clicked.connect(lambda _, step=step: self.sheet.stepBy(step))
            nav.addWidget(arrow)
        nav.addStretch()
        button = QPushButton(tr("Imprimer…"))
        button.setObjectName("primary")
        button.setMinimumWidth(140)
        button.clicked.connect(self.start)
        nav.addWidget(button)
        layout.addLayout(nav)
        for box in (self.sheet, self.zoom):
            box.valueChanged.connect(self.show_sheet)
        self.mode.currentIndexChanged.connect(self.show_sheet)
        self.content.currentIndexChanged.connect(self.show_sheet)
        self.page_spec.textChanged.connect(self.show_sheet)
        QShortcut(keys("print"), self, self.start)
        QShortcut(keys("close"), self, self.reject)
        self.show_sheet()

    def set_default_copies(self, *_):
        """Class size or a single copy, as chosen in the settings for this content."""
        per_student = CFG[f"copies_{self.content.currentData()}"] == "students"
        self.copies.setValue(CFG["students"] if per_student else 1)

    def selected_pages(self):
        """[(path, page, X, Y)] after the content and page filters."""
        try:
            keep = parse_pages(self.page_spec.text())
        except ValueError:
            return []
        found = filter_print_pages(self.pages, self.corrected_pages, self.content.currentData())
        return number_pages([page for page in found if keep(page[1] + 1)])

    def edit_stamps(self):
        chosen = ask_stamps(self, self.stamps)
        if chosen:
            self.stamps = chosen
            self.show_sheet()

    def parent_report(self, path):
        widget = self.parent()
        while widget and not hasattr(widget, "report"):
            widget = widget.parent()
        if widget:
            widget.report(path)

    def show_sheet(self):
        mode = self.mode.currentData()
        self.printer.setPageOrientation(QPageLayout.Portrait if mode in PORTRAIT else QPageLayout.Landscape)
        self.stamp_button.setEnabled(mode != "contact")
        self.stamp_button.setText(tr("En-tête et pied (actifs)…") if stamped(self.stamps) else tr("En-tête et pied…"))
        pages = self.selected_pages()
        plan = impose(pages, mode)
        self.sheet.setMaximum(max(1, len(plan)))
        self.count.setText(tr("sur {0}").format(len(plan)))
        try:
            parse_pages(self.page_spec.text())
        except ValueError as error:
            self.count.setText(str(error))
        layout = self.printer.pageLayout()
        full = layout.fullRectPoints()
        paint = full if mode in FOLDED else layout.paintRectPoints()
        scale = 550 * self.zoom.value() / 100 / full.width()
        paper = QPixmap(int(full.width() * scale), int(full.height() * scale))
        paper.fill(Qt.white)
        item = plan[self.sheet.value() - 1] if plan else None
        if item:
            try:
                area = QRect(int(paint.x() * scale), int(paint.y() * scale), int(paint.width() * scale), int(paint.height() * scale))
                painter = QPainter(paper)
                try:
                    draw_side(painter, area, item, int(72 * scale) + 1, False, mode, self.stamps)
                finally:
                    painter.end()
                if font_trouble():
                    self.parent_report(next(c for c in item if c)[0])
            except Exception as error:
                self.count.setText(tr("Aperçu impossible : {0}").format(error))
        self.canvas.setPixmap(paper)

    def start(self):
        pages = self.selected_pages()
        if not pages:
            return QMessageBox.warning(self, tr("Impression"), tr("Aucune page à imprimer."))
        self.printer.setCopyCount(self.copies.value())
        if CFG["print_dialog"] == "app":
            if app_print_dialog(self, self.printer, len(pages)) and self.send(self.printer):
                self.accept()
            return
        dialog = QPrintDialog(self.printer, self)
        dialog.setMinMax(1, len(pages))
        dialog.setOption(QPrintDialog.PrintPageRange, True)
        if dialog.exec() == QDialog.Accepted and self.send(self.printer):
            self.accept()

    def sheets(self, printer):
        """Sides to draw, following the dialog's choices; None is a blank back side."""
        ranges = printer.pageRanges()
        chosen = [page for number, page in enumerate(self.selected_pages(), 1) if ranges.isEmpty() or ranges.contains(number)]
        duplex = printer.duplex() != QPrinter.DuplexNone
        out, before = [], None
        for side in impose(chosen, self.mode.currentData()):
            first = next((c for c in side if c), None)
            new = first and before and (first[0] != before[0] or (self.mode.currentData() == "one" and not same_copy(before, first)))
            if duplex and new and len(out) % 2:
                out.append(None)
            out.append(side)
            before = next((c for c in reversed(side) if c), before)
        if not printer.supportsMultipleCopies() and printer.copyCount() > 1:
            if printer.collateCopies():
                if duplex and len(out) % 2:
                    out.append(None)
                out = out * printer.copyCount()
            else:
                out = [page for page in out for _ in range(printer.copyCount())]
        return out

    def send(self, printer):
        gray = printer.colorMode() == QPrinter.GrayScale
        mode = self.mode.currentData()
        if printer.outputFileName() and any(same_file(printer.outputFileName(), path) for path, _ in self.pages):
            QMessageBox.warning(self, tr("Impression"), tr("Ce nom est celui d’un document imprimé : choisis-en un autre."))
            return False
        if mode != "one":
            printer.setPageOrientation(QPageLayout.Portrait if mode == "contact" else QPageLayout.Landscape)
        printer.setFullPage(mode in FOLDED)
        if mode in ("book", "trifold"):
            printer.setDuplex(QPrinter.DuplexShortSide)
        elif mode == "zine":
            printer.setDuplex(QPrinter.DuplexNone)
        sheets = self.sheets(printer)
        if not sheets:
            QMessageBox.warning(self, tr("Impression"), tr("Aucune page dans l’intervalle choisi."))
            return False
        painter, box, ok = QPainter(), progress(self, tr("Impression…"), len(sheets)), False
        try:
            if not painter.begin(printer):
                raise RuntimeError(tr("L’imprimante n’a pas pu démarrer."))
            for done, item in enumerate(sheets):
                QApplication.processEvents()
                if box.wasCanceled():
                    printer.abort()
                    return False
                if done and not printer.newPage():
                    raise RuntimeError(tr("Impossible d’ajouter une page."))
                if item:
                    draw_side(painter, painter.viewport(), item, 200, gray, mode, self.stamps)
                    if font_trouble():
                        self.parent_report(next(c for c in item if c)[0])
                box.setValue(done + 1)
            ok = True
        except Exception as error:
            QMessageBox.warning(self, tr("Impression"), tr("Échec de l’impression.\n{0}").format(error))
        finally:
            if painter.isActive():
                painter.end()
            box.close()
        return ok

PICTURES = frozenset(".png .jpg .jpeg .gif .bmp .webp .tif .tiff .svg".split())
SHEETS = frozenset(".xls .xlsx .xlsm .ods .csv .tsv".split())
MARGIN = 36


def image_pdf(path, folder):
    """A one-page PDF of a picture, fitted on a letter page, or None."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)  # photos taken sideways
    image = reader.read()
    copy, target = os.path.join(folder, "picture.png"), os.path.join(folder, "picture.pdf")
    if image.isNull() or not image.save(copy, "PNG"):
        return None
    width, height = PAPER if image.height() >= image.width() else PAPER[::-1]
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=width, height=height)
        page.insert_image(page.rect + (MARGIN, MARGIN, -MARGIN, -MARGIN), filename=copy)
        pdf.save(target)
    return target


def print_route(suffix):
    """How a file becomes pages to print or export: "pdf", "picture", "office" (LibreOffice) or None."""
    suffix = suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix in PICTURES:
        return "picture"
    if suffix in cards.OFFICE | SHEETS:
        return "office"


def as_csv(path, folder):
    """A comma-separated copy of a TSV file: LibreOffice is not told how to split a .tsv."""
    text, _ = textfile.decode(path.read_bytes())
    copy = Path(folder) / "tsv" / f"{path.stem}.csv"
    copy.parent.mkdir()
    with open(copy, "w", encoding="utf-8-sig", newline="") as out:
        csv.writer(out).writerows(csv.reader(io.StringIO(text, newline=""), delimiter="\t"))
    return copy


def converted_pdf(path, folder, office):
    """(PDF of a document or picture, None), or (None, why it can't be made)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if path.is_dir():
        return None, tr("projet ou dossier")
    if not path.is_file():
        return None, tr("fichier introuvable")
    if getattr(path.stat(), "st_file_attributes", 0) & ONLINE_ONLY:
        return None, tr("en ligne seulement")
    try:
        if print_route(suffix) == "picture":
            made = image_pdf(path, folder)
        elif print_route(suffix) == "office":
            if not office:
                return None, tr("LibreOffice requis")
            source = as_csv(path, folder) if suffix == ".tsv" else path
            with ThreadPoolExecutor(1) as pool:  # the window stays alive while LibreOffice works
                job = pool.submit(cards.office_pdf, source, folder, office)
                while not job.done():
                    QApplication.processEvents()
            made = job.result()
        else:
            return None, tr("format non pris en charge")
    except Exception:
        made = None
    return (made, None) if made else (None, tr("conversion impossible"))


def printable(parent, paths, office, folder, title):
    """The PDFs of printable_pairs alone. None if cancelled."""
    pairs = printable_pairs(parent, paths, office, folder, title)
    return None if pairs is None else [pdf for _, pdf in pairs]


def printable_pairs(parent, paths, office, folder, title):
    """[(path, its PDF)], repeats included: PDFs as they are, the rest converted into folder.
    Says which entries are left out. None if cancelled."""
    others = [p for p in dict.fromkeys(paths) if not is_pdf(p)]
    made, skipped = {}, []
    box = progress(parent, tr("Conversion…"), len(others)) if others else None
    try:
        for n, path in enumerate(others):
            QApplication.processEvents()
            if box.wasCanceled():
                return None
            own = os.path.join(folder, str(n))
            os.mkdir(own)
            result, why = converted_pdf(path, own, office)
            if result:
                made[path] = result
            else:
                skipped.append(f"- {Path(path).name} : {why}")
            box.setValue(n + 1)
    finally:
        if box:
            box.close()
    if skipped:
        more = tr("\n… et {0} autre(s)").format(len(skipped) - 15) if len(skipped) > 15 else ""
        QMessageBox.information(parent, title, tr("{0} élément(s) ignoré(s) :\n").format(len(skipped)) + "\n".join(skipped[:15]) + more)
    return [(p, p if is_pdf(p) else made[p]) for p in paths if is_pdf(p) or p in made]


def print_files(parent, paths, corrected_pages=None, office=None, content="all", layout="one"):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        pdfs = printable(parent, paths, office, folder, tr("Impression"))
        if not pdfs:
            return
        try:
            dialog = Preview(parent, pdfs, corrected_pages, content, layout)
        except Exception as error:
            return QMessageBox.warning(parent, tr("Impression"), tr("Aperçu impossible.\n{0}").format(error))
        dialog.exec()
        dialog.deleteLater()
