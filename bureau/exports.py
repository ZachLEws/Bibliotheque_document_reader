"""Export dialogs: one merged PDF, or the syllabus of a list, saved view or week."""
# Path from repository root: bureau/exports.py
import os
import re
import tempfile
from pathlib import Path

from . import syllabus, workspaces
from .config import default_label, label
from .filetypes import is_pdf
from .pdfout import merge, parse_pages, stamped, target_problem
from .printing import ask_stamps, load_stamps, printable_pairs, progress

from ._qt import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLineEdit, QMessageBox, QPushButton
from .i18n import tr


def ask_pdf_options(parent, heading):
    """The keyword arguments of pdfout.merge, or None if cancelled."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Exporter en PDF"))
    dialog.setMinimumWidth(420)
    form = QFormLayout(dialog)
    content = QComboBox()
    for text, value in ((tr("Tout"), "all"), (tr("Exercices"), "exercises"), (tr("Corrigé"), "answers")):
        content.addItem(text, value)
    pages = QLineEdit(placeholderText=tr("Toutes (ex. : 1-3, 5, 8-)"))
    cover, toc = QCheckBox(tr("Ajouter une page couverture")), QCheckBox(tr("Ajouter une table des matières"))
    title, subtitle = QLineEdit(heading), QLineEdit(placeholderText="facultatif")
    for field in (title, subtitle):
        field.setEnabled(False)
        cover.toggled.connect(field.setEnabled)
    stamps = load_stamps()
    button = QPushButton(autoDefault=False)

    def show_stamps():
        button.setText(tr("En-tête et pied (actifs)…") if stamped(stamps) else tr("En-tête et pied…"))

    def edit_stamps():
        chosen = ask_stamps(dialog, stamps)
        if chosen:
            stamps.update(chosen)
            show_stamps()
    show_stamps()
    button.clicked.connect(lambda _: edit_stamps())
    for text, widget in ((tr("Contenu"), content), (tr("Pages de chaque document"), pages), ("", cover),
                         (tr("Titre"), title), ("Sous-titre", subtitle), ("", toc), ("", button)):
        form.addRow(text, widget)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)

    def accept():
        try:
            parse_pages(pages.text())
        except ValueError as error:
            return QMessageBox.warning(dialog, tr("Exporter"), str(error))
        dialog.accept()
    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    accepted = dialog.exec() == QDialog.Accepted
    options = {"content": content.currentData(), "pages": pages.text(), "toc": toc.isChecked(), "stamps": stamps,
               "cover": (title.text().strip(), subtitle.text().strip()) if cover.isChecked() else None}
    dialog.deleteLater()
    return options if accepted else None


def refused(parent, library, target, title, sources=()):
    """Say why target can't be written. True if it can't."""
    problem = target_problem(target, [*(d["path"] for d in library.docs), *sources], library.lib, library.home)
    if problem:
        QMessageBox.warning(parent, title, problem)
    return bool(problem)


def export_pdf(parent, library, paths, heading=tr("Documents")):
    """Merge the documents, in order, into a new PDF."""
    options = ask_pdf_options(parent, heading)
    if options is None:
        return
    name = "selection" if heading == tr("Documents") else file_name(heading)
    target = QFileDialog.getSaveFileName(parent, tr("Exporter"), f"{name}.pdf", "PDF (*.pdf)")[0]
    if not target or refused(parent, library, target, tr("Exporter"), paths):
        return
    known = {d["path"]: d for d in library.docs}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        pairs = printable_pairs(parent, paths, library.office, folder, tr("Exporter"))
        if not pairs:
            return
        items = [(pdf, known[path]["title"] if path in known else Path(path).stem) for path, pdf in pairs]
        corrected = {str(path): known[path]["corrige_pages"] for path, _ in pairs if path in known and is_pdf(path)}
        box = progress(parent, tr("Exportation…"), len(items))

        def step(n):
            box.setValue(n)
            QApplication.processEvents()
            return not box.wasCanceled()
        try:
            result = merge(items, target, corrected, step=step, **options)
        except Exception as error:
            return QMessageBox.warning(parent, tr("Exporter"), tr("Échec de l’exportation.\n{0}").format(error))
        finally:
            box.close()
    if result and result[1]:
        QMessageBox.information(parent, tr("Exporter"), tr("Documents laissés de côté :\n") + "\n".join(
            f"- {title} : {why}" for title, why in result[1][:15]))


def file_name(heading):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", heading).strip(" .")[:80] or "sommaire"


def syllabus_table(library, entries, planner=False):
    """(columns, rows) for entries [{"key", "copies", "day", "time", "day_note"}].
    A key of None is a day that has a note but no document."""
    columns = [("title", tr("Titre")), ("categories", tr("Catégories")),
               ("subjects", tr("Matières") if workspaces.is_teacher() else tr("Sujets")), ("pages", "Pages"),
               ("copies", "Copies"), ("tags", tr("Étiquettes")), ("notes", "Notes")]
    if planner:
        columns = [("day", tr("Jour")), ("time", tr("Heure")), *columns, ("day_note", tr("Note du jour"))]
    rows = []
    for entry in entries:
        row = {k: entry.get(k, "") for k in ("day", "time", "day_note")}
        key = entry.get("key")
        i = library.number.get(key)
        if i is not None:
            d = library.docs[i]
            row.update(title=d["title"], categories=[label(x) for x in d["levels"]],
                       subjects=[default_label(x) for x in d["subjects"]], pages=syllabus.page_count(d["path"]),
                       copies=entry.get("copies", 1), tags=d["tags"], notes=d["notes"])
        elif key is not None:
            row.update(title=tr("⚠ introuvable : {0}").format(key), pages="introuvable", copies=entry.get("copies", 1))
        rows.append(row)
    return columns, rows


def export_syllabus(parent, library, heading, entries, planner=False):
    title = tr("Exporter le sommaire")
    if not entries:
        return QMessageBox.information(parent, title, tr("Rien à exporter."))
    target, chosen = QFileDialog.getSaveFileName(parent, title, f"{file_name(heading)}.csv",
                                                 ";;".join(syllabus.FORMATS.values()))
    if not target:
        return
    if not Path(target).suffix:  # the dialog did not add one, so it did not ask about this name either
        target += next((suffix for suffix, text in syllabus.FORMATS.items() if text == chosen), ".csv")
        if os.path.exists(target) and QMessageBox.question(
                parent, title, tr("Remplacer « {0} » ?").format(Path(target).name)) != QMessageBox.Yes:
            return
    if refused(parent, library, target, title):
        return
    try:
        syllabus.write(target, heading, *syllabus_table(library, entries, planner))
    except (OSError, ValueError) as error:
        QMessageBox.warning(parent, title, tr("Échec de l’exportation.\n{0}").format(error))
