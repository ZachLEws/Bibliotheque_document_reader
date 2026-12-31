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
from .i18n import tr
from .i18n import decimal

TITLE = tr("Archive ZIP")
PICTURE_LIMIT, PDF_LIMIT = 20 * 1024 ** 2, 50 * 1024 ** 2  # bytes of an entry held in memory
PIXELS = 40_000_000  # a larger picture is not decoded
# SVG is shown as text: drawing it can make Qt open other files
PICTURES = {".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg", ".gif": b"gif", ".bmp": b"bmp", ".webp": b"webp"}
SHOWN = 2000  # lines of the extraction preview
PARTS = Qt.UserRole


def size_text(size):
    for unit, scale in ((tr("Go"), 1024 ** 3), (tr("Mo"), 1024 ** 2), (tr("Ko"), 1024)):
        if size >= scale:
            return decimal(f"{size / scale:.1f} {unit}")
    return f"{size} {tr('o')}"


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
            return quickview.message(tr("Ce PDF est protégé par un mot de passe."))
        total = len(pdf)
        for n in range(min(quickview.PAGES, total)):
            step(0)
            rect = pdf[n].rect
            zoom = min(max(900, width) / max(rect.width, 1), quickview.SIDE / max(rect.width, rect.height, 1))
            pix = pdf[n].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            images.append(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy())
    if not images:
        return quickview.message(tr("Ce PDF n’a aucune page."))
    view = quickview.Pictures(images, width)
    return view if total <= quickview.PAGES else quickview.stack(
        view, quickview.message(tr("Les {0} premières pages sur {1}.").format(quickview.PAGES, total)))


def preview(listing, entry, width=420, step=lambda count: None):
    """(widget, None) for a preview, or (None, why there is none). step(n) is called while
    reading and may raise ziparchive.Cancelled."""
    if entry.problem:
        return None, entry.problem.capitalize() + "."
    how = preview_type(entry)
    if not how:
        return None, tr("Pas d’aperçu intégré pour ce format.")
    limit = {"picture": PICTURE_LIMIT, "pages": PDF_LIMIT, "text": None}[how]
    if limit and entry.size > limit:
        return None, tr("Trop volumineux pour l’aperçu (limite : {0}).").format(size_text(limit))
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
                return None, tr("Fichier vide ou binaire : aucun texte à afficher.")
            truncated = entry.size > len(data)
            widget = quickview.shown_text(name, text, truncated)
            if truncated:
                widget = quickview.stack(quickview.message(
                    tr("Aperçu partiel : seuls les premiers {0} 000 octets sont lus.").format(TEXT_LIMIT // 1000)), widget)
    except ziparchive.Cancelled:
        return None, tr("Aperçu annulé.")
    except ziparchive.ArchiveError as error:
        return None, str(error)
    except Exception as error:  # a damaged document must not stop the window
        return None, tr("Aperçu impossible : {0}").format(error)
    return (widget, None) if widget else (None, tr("Le contenu ne correspond pas au format annoncé ou est endommagé."))


class PlanDialog(QDialog):
    """Every destination and what would happen to it, before anything is written."""
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle(tr("Extraire : vérification"))
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        new, existing, refused = (len(plan.of(x)) for x in (ziparchive.NEW, ziparchive.EXISTS, ziparchive.REFUSED))
        text = (tr("Vers : {0}\n{1} à créer, {2} existe(nt) déjà, {3} refusé(s) · {4} au plus.").format(plan.root, new, existing, refused, size_text(plan.total)))
        runnable = sum(x.state != ziparchive.REFUSED and x.entry is not None
                       and PurePosixPath(x.parts[-1]).suffix.lower() in filetypes.RUNNABLE for x in plan.items)
        if runnable:
            text += tr("\n{0} programme(s) ou script(s) : ne les lance que si tu fais confiance à l’archive.").format(runnable)
        layout.addWidget(quickview.message(text))
        listed = QTreeWidget(rootIsDecorated=False)
        listed.setHeaderLabels(["Action", tr("Destination (dans ce dossier)")])
        order = {ziparchive.REFUSED: 0, ziparchive.EXISTS: 1, ziparchive.NEW: 2}
        for item in sorted(plan.items, key=lambda x: order[x.state])[:SHOWN]:
            state = f"{item.state} : {item.why}" if item.why else item.state
            where = str(item.target.relative_to(plan.root)) if item.target else tr("(dans l’archive) {0}").format(item.entry.path)
            row = QTreeWidgetItem(listed, [state, where])
            row.setToolTip(0, state)
            row.setToolTip(1, str(item.target or where))
        listed.setColumnWidth(0, 240)
        layout.addWidget(listed)
        if len(plan.items) > SHOWN:
            layout.addWidget(quickview.message(tr("Les {0} premières lignes sur {1}.").format(SHOWN, len(plan.items))))
        buttons = QDialogButtonBox()
        go = buttons.addButton(tr("Extraire"), QDialogButtonBox.AcceptRole)
        go.setEnabled(new + existing > 0)
        buttons.addButton(tr("Annuler"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ZipWindow(QDialog):
    """external(): open the whole archive with another application."""
    def __init__(self, parent, listing, title, external):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Archive : {0}").format(title))
        self.resize(1180, 680)
        self.listing, self.external, self.busy, self.closing = listing, external, False, False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        heading = QLabel(title, wordWrap=True, textFormat=Qt.PlainText)
        style_font(heading, "title")
        layout.addWidget(heading)
        files = sum(not x.folder for x in listing.entries)
        summary = (tr("{0}\n{1} fichier(s) · {2} une fois décompressé · lecture seule").format(listing.path, files, size_text(listing.total)))
        if listing.refused:
            summary += tr("\n{0} entrée(s) refusée(s) pour leur nom : voir en bas de la liste.").format(len(listing.refused))
        layout.addWidget(quickview.message(summary))

        self.tree = QTreeWidget(selectionMode=QAbstractItemView.ExtendedSelection)
        self.tree.setHeaderLabels([tr("Nom"), tr("Taille"), tr("Modifié"), "Type", tr("Remarque"), tr("Chemin")])
        for column, width in enumerate((200, 70, 120, 140, 130)):
            self.tree.setColumnWidth(column, width)
        self.fill(self.tree.invisibleRootItem(), ())
        if listing.refused:
            group = QTreeWidgetItem(self.tree, [tr("Entrées refusées")])
            group.setFlags(Qt.ItemIsEnabled)
            for entry in listing.refused[:SHOWN]:
                self.row(group, ziparchive.printable(entry.name), entry, None)
            if len(listing.refused) > SHOWN:
                QTreeWidgetItem(group, [tr("… et {0} autre(s)").format(len(listing.refused) - SHOWN)])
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
        for text, action in ((tr("Extraire la sélection…"), self.extract_selection),
                             (tr("Tout extraire…"), lambda: self.extract([()])),
                             (tr("Ouvrir avec une application externe"), self.external), (tr("Fermer"), self.close)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
            if text == tr("Fermer"):
                row.insertStretch(row.count() - 1)
        layout.addLayout(row)
        self.put(quickview.message(tr("Sélectionne un fichier pour l’aperçu.")))

    def row(self, parent, name, entry, parts):
        columns = [name, "", "", tr("Dossier"), "", "/".join(parts) if parts else ""]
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
        extract = QPushButton(tr("Extraire…"), autoDefault=False)
        extract.clicked.connect(lambda _: self.extract_selection())
        outside = QPushButton(tr("Ouvrir avec une application externe"), autoDefault=False)
        outside.clicked.connect(lambda _: self.external())
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(quickview.message(why + tr("\nExtrais-le, ou ouvre l’archive avec une autre application.")))
        column.addWidget(extract)
        column.addWidget(outside)
        column.addStretch()
        self.put(box)

    def with_progress(self, text, work):
        """work(step) behind a box that can cancel it. step(done, total) returns False once
        cancelled. Nothing else starts in this window meanwhile."""
        box = QProgressDialog(text, tr("Annuler"), 0, 1000, self)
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
            return self.put(quickview.message(tr("Entrée refusée : {0}.").format(why) if why else
                                              tr("Sélectionne un fichier pour l’aperçu.")))

        def work(step):
            done = 0

            def read(count):
                nonlocal done
                done += count
                if not step(done, entry.size):
                    raise ziparchive.Cancelled
            return preview(self.listing, entry, max(240, self.side.width() - 40), read)
        widget, why = self.with_progress(tr("Lecture de l’aperçu…"), work)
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
            return QMessageBox.information(self, TITLE, tr("Sélectionne des fichiers ou des dossiers à extraire."))
        self.extract(chosen)

    def ask_destination(self):
        return QFileDialog.getExistingDirectory(self, tr("Extraire vers"), str(self.listing.path.parent))

    def confirm(self, plan):
        """(go, overwrite) after the preview of destinations."""
        dialog = PlanDialog(self, plan)
        go = dialog.exec() == QDialog.Accepted
        dialog.deleteLater()
        existing = len(plan.of(ziparchive.EXISTS))
        if not go or not existing:
            return go, False
        answer = QMessageBox.question(
            self, TITLE, tr("{0} fichier(s) existe(nt) déjà. Les remplacer ?\nLeur contenu actuel sera perdu. « Non » "
                    "les garde et extrait le reste.").format(existing),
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
                return QMessageBox.information(self, TITLE, tr("Rien à extraire."))
            go, overwrite = self.confirm(plan)
            if not go:
                return
            result = self.with_progress(tr("Extraction…"), lambda step: ziparchive.extract(plan, overwrite, step))
        except ziparchive.ArchiveError as error:
            return QMessageBox.warning(self, TITLE, str(error))
        except OSError as error:
            return QMessageBox.warning(self, TITLE, tr("Extraction impossible : {0}").format(error.strerror or error))
        self.report(result)
        return result

    def report(self, result):
        from .app import tell  # app imports this module through actions
        text = tr("{0} fichier(s) extrait(s).").format(len(result.written))
        if result.folders:
            text += tr(" {0} dossier(s) vide(s) créé(s).").format(result.folders)
        if result.cancelled:
            text = tr("Extraction annulée. ") + text + tr(" Les fichiers terminés restent en place.")
        if result.skipped:
            text += tr("\n{0} fichier(s) existant(s) conservé(s).").format(len(result.skipped))
        problems = [f"{ziparchive.printable(name)} : {why}" for name, why in result.errors]
        tell(self, TITLE, text + (tr("\nNon extraits :") if problems else ""), problems)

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
        answer = QMessageBox.question(parent, TITLE, tr("{0}\n\nL’ouvrir avec une application externe ?").format(error),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            external()
        return None
    window = ZipWindow(library, listing, doc.get("title") or path.name, external)
    bring_to_front(window)
    return window
