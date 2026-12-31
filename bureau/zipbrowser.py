"""The ZIP browser: the tree of an archive, previews read in memory, and extraction of what is
selected. Nothing is written until an extraction is confirmed, and nothing is ever run."""
# Path from repository root: bureau/zipbrowser.py
from pathlib import Path, PurePosixPath

import pymupdf

from . import filetypes, quickview, ziparchive
from ._qt import (QAbstractItemView, QApplication, QBuffer, QByteArray, QDialog, QDialogButtonBox, QFileDialog,
                  QHBoxLayout, QIODevice, QImage, QImageReader, QLabel, QMessageBox, QProgressDialog, QPushButton, QSplitter,
                  QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Qt)
from .config import style_font
from .indexing import TEXT_LIMIT, decode_text
from .windows import bring_to_front

TITLE = "Archive ZIP"
PICTURE_LIMIT, PDF_LIMIT = 20 * 1024 ** 2, 50 * 1024 ** 2  # bytes of an entry held in memory
PIXELS = 40_000_000  # a larger picture is not decoded
# SVG is shown as text: drawing it can make Qt open other files
PICTURES = {".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg", ".gif": b"gif", ".bmp": b"bmp", ".webp": b"webp"}
SHOWN = 2000  # lines of the extraction preview
PARTS = Qt.UserRole


def size_text(size):
    for unit, scale in (("Go", 1024 ** 3), ("Mo", 1024 ** 2), ("Ko", 1024)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}".replace(".", ",")
    return f"{size} o"


def preview_type(entry):
    """"picture", "pages", "text" or None, from the name."""
    name = entry.parts[-1]
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in PICTURES:
        return "picture"
    if suffix == ".pdf":
        return "pages"
    if filetypes.kind_of(name) == "code" or suffix in (".csv", ".tsv", ".svg"):
        return "text"
    return None


def picture(data, suffix, width):
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.ReadOnly)
    reader = QImageReader(buffer, PICTURES[suffix])
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > PIXELS:
        return None
    reader.setAutoTransform(True)
    if max(size.width(), size.height()) > quickview.SIDE:
        reader.setScaledSize(size.scaled(quickview.SIDE, quickview.SIDE, Qt.KeepAspectRatio))
    image = reader.read()
    return None if image.isNull() else quickview.Pictures([image], width)


def pages(data, width, step):
    """The first pages of a PDF held in memory."""
    if b"%PDF" not in data[:1024]:
        return None
    images = []
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass:
            return quickview.message("Ce PDF est protégé par un mot de passe.")
        total = len(pdf)
        for n in range(min(quickview.PAGES, total)):
            step(0)
            rect = pdf[n].rect
            zoom = min(max(900, width) / max(rect.width, 1), quickview.SIDE / max(rect.width, rect.height, 1))
            pix = pdf[n].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            images.append(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy())
    if not images:
        return quickview.message("Ce PDF n’a aucune page.")
    view = quickview.Pictures(images, width)
    return view if total <= quickview.PAGES else quickview.stack(
        view, quickview.message(f"Les {quickview.PAGES} premières pages sur {total}."))


def preview(listing, entry, width=420, step=lambda count: None):
    """(widget, None) for a preview, or (None, why there is none). step(n) is called while
    reading and may raise ziparchive.Cancelled."""
    if entry.problem:
        return None, entry.problem.capitalize() + "."
    how = preview_type(entry)
    if not how:
        return None, "Pas d’aperçu intégré pour ce format."
    limit = {"picture": PICTURE_LIMIT, "pages": PDF_LIMIT, "text": None}[how]
    if limit and entry.size > limit:
        return None, f"Trop volumineux pour l’aperçu (limite : {size_text(limit)})."
    try:
        data = ziparchive.read(listing, entry, TEXT_LIMIT if how == "text" else None, step)
        name = PurePosixPath(entry.parts[-1])
        if how == "picture":
            widget = picture(data, name.suffix.lower(), width)
        elif how == "pages":
            widget = pages(data, width, step)
        else:
            text = decode_text(data, TEXT_LIMIT)
            if not text.strip():
                return None, "Fichier vide ou binaire : aucun texte à afficher."
            truncated = entry.size > len(data)
            widget = quickview.shown_text(name, text, truncated)
            if truncated:
                widget = quickview.stack(quickview.message(
                    f"Aperçu partiel : seuls les premiers {TEXT_LIMIT // 1000} 000 octets sont lus."), widget)
    except ziparchive.Cancelled:
        return None, "Aperçu annulé."
    except ziparchive.ArchiveError as error:
        return None, str(error)
    except Exception as error:  # a damaged document must not stop the window
        return None, f"Aperçu impossible : {error}"
    return (widget, None) if widget else (None, "Le contenu ne correspond pas au format annoncé ou est endommagé.")


class PlanDialog(QDialog):
    """Every destination and what would happen to it, before anything is written."""
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle("Extraire : vérification")
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        new, existing, refused = (len(plan.of(x)) for x in (ziparchive.NEW, ziparchive.EXISTS, ziparchive.REFUSED))
        text = (f"Vers : {plan.root}\n{new} à créer, {existing} existe(nt) déjà, {refused} refusé(s) · "
                f"{size_text(plan.total)} au plus.")
        runnable = sum(x.state != ziparchive.REFUSED and x.entry is not None
                       and PurePosixPath(x.parts[-1]).suffix.lower() in filetypes.RUNNABLE for x in plan.items)
        if runnable:
            text += f"\n{runnable} programme(s) ou script(s) : ne les lance que si tu fais confiance à l’archive."
        layout.addWidget(quickview.message(text))
        listed = QTreeWidget(rootIsDecorated=False)
        listed.setHeaderLabels(["Action", "Destination (dans ce dossier)"])
        order = {ziparchive.REFUSED: 0, ziparchive.EXISTS: 1, ziparchive.NEW: 2}
        for item in sorted(plan.items, key=lambda x: order[x.state])[:SHOWN]:
            state = f"{item.state} : {item.why}" if item.why else item.state
            where = str(item.target.relative_to(plan.root)) if item.target else f"(dans l’archive) {item.entry.path}"
            row = QTreeWidgetItem(listed, [state, where])
            row.setToolTip(0, state)
            row.setToolTip(1, str(item.target or where))
        listed.setColumnWidth(0, 240)
        layout.addWidget(listed)
        if len(plan.items) > SHOWN:
            layout.addWidget(quickview.message(f"Les {SHOWN} premières lignes sur {len(plan.items)}."))
        buttons = QDialogButtonBox()
        go = buttons.addButton("Extraire", QDialogButtonBox.AcceptRole)
        go.setEnabled(new + existing > 0)
        buttons.addButton("Annuler", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ZipWindow(QDialog):
    """external(): open the whole archive with another application."""
    def __init__(self, parent, listing, title, external):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(f"Archive : {title}")
        self.resize(1180, 680)
        self.listing, self.external, self.busy, self.closing = listing, external, False, False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        heading = QLabel(title, wordWrap=True, textFormat=Qt.PlainText)
        style_font(heading, "title")
        layout.addWidget(heading)
        files = sum(not x.folder for x in listing.entries)
        summary = (f"{listing.path}\n{files} fichier(s) · {size_text(listing.total)} une fois décompressé · "
                   "lecture seule")
        if listing.refused:
            summary += f"\n{len(listing.refused)} entrée(s) refusée(s) pour leur nom : voir en bas de la liste."
        layout.addWidget(quickview.message(summary))

        self.tree = QTreeWidget(selectionMode=QAbstractItemView.ExtendedSelection)
        self.tree.setHeaderLabels(["Nom", "Taille", "Modifié", "Type", "Remarque", "Chemin"])
        for column, width in enumerate((200, 70, 120, 140, 130)):
            self.tree.setColumnWidth(column, width)
        self.fill(self.tree.invisibleRootItem(), ())
        if listing.refused:
            group = QTreeWidgetItem(self.tree, ["Entrées refusées"])
            group.setFlags(Qt.ItemIsEnabled)
            for entry in listing.refused[:SHOWN]:
                self.row(group, ziparchive.printable(entry.name), entry, None)
            if len(listing.refused) > SHOWN:
                QTreeWidgetItem(group, [f"… et {len(listing.refused) - SHOWN} autre(s)"])
        self.tree.itemExpanded.connect(self.expand)
        self.tree.currentItemChanged.connect(lambda item, _: self.show_entry(item))

        self.side = QWidget()
        self.side_layout = QVBoxLayout(self.side)
        self.side_layout.setContentsMargins(0, 0, 0, 0)
        self.shown = None
        splitter = QSplitter()
        splitter.addWidget(self.tree)
        splitter.addWidget(self.side)
        splitter.setSizes([720, 440])
        layout.addWidget(splitter, 1)

        row = QHBoxLayout()
        for text, action in (("Extraire la sélection…", self.extract_selection),
                             ("Tout extraire…", lambda: self.extract([()])),
                             ("Ouvrir avec une application externe", self.external), ("Fermer", self.close)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
            if text == "Fermer":
                row.insertStretch(row.count() - 1)
        layout.addLayout(row)
        self.put(quickview.message("Sélectionne un fichier pour l’aperçu."))

    def row(self, parent, name, entry, parts):
        columns = [name, "", "", "Dossier", "", "/".join(parts) if parts else ""]
        if entry:
            columns[1:5] = ["" if entry.folder else size_text(entry.size),
                            f"{entry.modified:%Y-%m-%d %H:%M}" if entry.modified else "", entry.kind, entry.problem or ""]
            columns[5] = columns[5] or ziparchive.printable(entry.name)
        item = QTreeWidgetItem(parent, columns)
        item.setData(0, PARTS, parts)
        item.setData(1, PARTS, entry.index if entry else None)
        for column in (0, 4, 5):
            item.setToolTip(column, columns[column])
        return item

    def fill(self, parent, parts):
        """One level of the tree: folders first. The rest is filled when expanded."""
        explicit = {x.parts: x for x in self.listing.entries if x.folder and x.parts}
        children = self.listing.folders.get(parts, {})
        for name, folder in sorted(children.items(), key=lambda x: (not x[1], x[0].casefold())):
            child = (*parts, name)
            item = self.row(parent, name, explicit.get(child) if folder else self.listing.entry_of.get(child), child)
            if folder and self.listing.folders.get(child):
                QTreeWidgetItem(item, [""])  # replaced when expanded

    def expand(self, item):
        parts = item.data(0, PARTS)
        if parts and item.childCount() == 1 and item.child(0).data(0, PARTS) is None:
            item.takeChildren()
            self.fill(item, parts)

    def entry_of(self, item):
        index = item.data(1, PARTS) if item else None
        return None if index is None else self.listing.entries[index]

    def put(self, widget):
        if self.shown:
            self.side_layout.removeWidget(self.shown)
            self.shown.hide()
            self.shown.deleteLater()
        self.shown = widget
        self.side_layout.addWidget(widget)

    def explain(self, why):
        """No preview: say why, and what can be done instead."""
        extract = QPushButton("Extraire…", autoDefault=False)
        extract.clicked.connect(lambda _: self.extract_selection())
        outside = QPushButton("Ouvrir avec une application externe", autoDefault=False)
        outside.clicked.connect(lambda _: self.external())
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(quickview.message(why + "\nExtrais-le, ou ouvre l’archive avec une autre application."))
        column.addWidget(extract)
        column.addWidget(outside)
        column.addStretch()
        self.put(box)

    def with_progress(self, text, work):
        """work(step) behind a box that can cancel it. step(done, total) returns False once
        cancelled. Nothing else starts in this window meanwhile."""
        box = QProgressDialog(text, "Annuler", 0, 1000, self)
        box.setWindowModality(Qt.WindowModal)
        box.setMinimumDuration(400)  # nothing flashes for a quick read
        box.setValue(0)

        def step(done, total):
            if total:
                box.setValue(min(999, done * 1000 // total))
            QApplication.processEvents()
            return not (box.wasCanceled() or self.closing)
        self.busy = True
        try:
            return work(step)
        finally:
            self.busy = False
            box.close()
            box.deleteLater()

    def show_entry(self, item):
        if self.busy:
            return
        entry = self.entry_of(item)
        if entry is None or entry.folder or entry.parts is None:
            why = entry.problem if entry and entry.problem else None
            return self.put(quickview.message(f"Entrée refusée : {why}." if why else
                                              "Sélectionne un fichier pour l’aperçu."))

        def work(step):
            done = 0

            def read(count):
                nonlocal done
                done += count
                if not step(done, entry.size):
                    raise ziparchive.Cancelled
            return preview(self.listing, entry, max(240, self.side.width() - 40), read)
        widget, why = self.with_progress("Lecture de l’aperçu…", work)
        if self.closing:
            if widget:
                widget.deleteLater()
        elif widget:
            self.put(widget)
        else:
            self.explain(why)
        current = self.tree.currentItem()
        if not self.closing and current is not item:  # picked while this one was being read
            self.show_entry(current)

    def selection(self):
        return [x.data(0, PARTS) for x in self.tree.selectedItems() if x.data(0, PARTS)]

    def extract_selection(self):
        chosen = self.selection()
        if not chosen:
            return QMessageBox.information(self, TITLE, "Sélectionne des fichiers ou des dossiers à extraire.")
        self.extract(chosen)

    def ask_destination(self):
        return QFileDialog.getExistingDirectory(self, "Extraire vers", str(self.listing.path.parent))

    def confirm(self, plan):
        """(go, overwrite) after the preview of destinations."""
        dialog = PlanDialog(self, plan)
        go = dialog.exec() == QDialog.Accepted
        dialog.deleteLater()
        existing = len(plan.of(ziparchive.EXISTS))
        if not go or not existing:
            return go, False
        answer = QMessageBox.question(
            self, TITLE, f"{existing} fichier(s) existe(nt) déjà. Les remplacer ?\n"
            "Leur contenu actuel sera perdu. « Non » les garde et extrait le reste.",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.No)
        return answer in (QMessageBox.Yes, QMessageBox.No), answer == QMessageBox.Yes

    def extract(self, chosen):
        if self.busy:
            return
        destination = self.ask_destination()
        if not destination:
            return
        try:
            plan = ziparchive.plan(self.listing, chosen, destination)
            if not plan.items:
                return QMessageBox.information(self, TITLE, "Rien à extraire.")
            go, overwrite = self.confirm(plan)
            if not go:
                return
            result = self.with_progress("Extraction…", lambda step: ziparchive.extract(plan, overwrite, step))
        except ziparchive.ArchiveError as error:
            return QMessageBox.warning(self, TITLE, str(error))
        except OSError as error:
            return QMessageBox.warning(self, TITLE, f"Extraction impossible : {error.strerror or error}")
        self.report(result)
        return result

    def report(self, result):
        from .app import tell  # app imports this module through actions
        text = f"{len(result.written)} fichier(s) extrait(s)."
        if result.folders:
            text += f" {result.folders} dossier(s) vide(s) créé(s)."
        if result.cancelled:
            text = "Extraction annulée. " + text + " Les fichiers terminés restent en place."
        if result.skipped:
            text += f"\n{len(result.skipped)} fichier(s) existant(s) conservé(s)."
        problems = [f"{ziparchive.printable(name)} : {why}" for name, why in result.errors]
        tell(self, TITLE, text + ("\nNon extraits :" if problems else ""), problems)

    def done(self, result):
        self.closing = True  # stops a read or an extraction still running
        super().done(result)


def show(library, doc, external, parent=None):
    """The browser of one archive, the same window if it is already open."""
    path = Path(doc["path"]).resolve()
    parent = parent or library
    for window in library.findChildren(ZipWindow):
        if window.listing.path == path and not window.closing:
            try:
                window.listing.check_unchanged()
            except ziparchive.ArchiveError:
                window.close()
                continue
            bring_to_front(window)
            return window
    try:
        listing = ziparchive.Listing(path)
    except ziparchive.ArchiveError as error:
        answer = QMessageBox.question(parent, TITLE, f"{error}\n\nL’ouvrir avec une application externe ?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            external()
        return None
    window = ZipWindow(library, listing, doc.get("title") or path.name, external)
    bring_to_front(window)
    return window
