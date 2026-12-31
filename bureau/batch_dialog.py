"""Editing several entries at once: the choices, the preview of what changes, and undo."""
# Path from repository root: bureau/batch_dialog.py
from . import batch
from ._qt import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                  QListWidgetItem, QMessageBox, QPlainTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, Qt)
from .config import default_label, label, order
from .constants import LEVELS
from .filters import marks
from .paths import nfc
from .i18n import tr

TITLE = tr("Modification groupée")
NAMES = {"niveaux": tr("Groupes"), "matieres": tr("Matières"), "tags": tr("Étiquettes"), "notes": "Notes"}
UNREADABLE = tr("modifications.json est illisible : corrige-le ou renomme-le.")
STALE = tr("Les informations ont changé entre-temps. Rien n’a été enregistré : recommence.")


def entries(window, keys):
    """What batch.plan needs to know about these entries."""
    by_folder = {folder: level for level, folder in window.level_folders.items()}
    out = []
    for key in keys:
        d = window.docs[window.number[key]]
        folder = "" if d["name_"] in window.external else d["name_"].rpartition("/")[0]
        out.append({"key": key, "levels": d["levels"], "subjects": d["subjects"],
                    "folder": (by_folder.get(folder) or window.level_of(folder)) if folder else None})
    return out


def shown(field, value):
    if value is None or value == [] or value == "":
        return tr("(aucun)")
    if field == "notes":
        return "« " + " ⏎ ".join(value.split("\n")) + " »"
    name = {"niveaux": label, "matieres": default_label}.get(field, str)
    return ", ".join(tr("(aucun)") if x == "autres" else name(x) for x in value)


class Choices(QDialog):
    """What to add or remove. A box keeps the mixed state until it is clicked."""
    def __init__(self, window, keys, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("{0} : {1} éléments").format(TITLE, len(keys)))
        self.resize(820, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("Coché : ajouter à tous. Décoché : retirer de tous. Une case à moitié cochée "
                                "reste comme elle est. Aucun fichier n’est modifié, renommé ni déplacé."),
                                wordWrap=True))
        docs = [window.docs[window.number[k]] for k in keys]
        tags = {}
        for tag in [*(t for d in docs for t in d["tags"]), *marks()]:
            tags.setdefault(nfc(tag).casefold(), tag)
        levels = [x for x in dict.fromkeys([*LEVELS, *(x for d in docs for x in d["levels"])]) if x != "autres"]
        subjects = [x for x in dict.fromkeys([*window.all_subjects(), *(x for d in docs for x in d["subjects"])])
                    if x != "autres"]
        row = QHBoxLayout()
        self.lists, self.start = {}, {}
        for field, values, has, text in (
                ("niveaux", sorted(levels, key=order), lambda d, v: v in d["levels"], label),
                ("matieres", subjects, lambda d, v: v in d["subjects"], default_label),
                ("tags", sorted(tags.values(), key=str.casefold),
                 lambda d, v: any(batch.same(v, t) for t in d["tags"]), str)):
            column = QVBoxLayout()
            heading, box = QLabel(NAMES[field]), QListWidget()
            heading.setBuddy(box)
            box.setAccessibleName(NAMES[field])
            for value in values:
                count = sum(has(d, value) for d in docs)
                state = Qt.Checked if count == len(docs) else Qt.PartiallyChecked if count else Qt.Unchecked
                mixed = state == Qt.PartiallyChecked
                item = QListWidgetItem(text(value) + (tr("  ({0} sur {1})").format(count, len(docs)) if mixed else ""), box)
                flags = item.flags() | Qt.ItemIsUserCheckable
                item.setFlags(flags | Qt.ItemIsUserTristate if mixed else flags)
                item.setData(Qt.UserRole, value)
                item.setCheckState(state)
                self.start[field, value] = state
            column.addWidget(heading)
            column.addWidget(box)
            row.addLayout(column)
            self.lists[field] = box
        layout.addLayout(row)
        self.new_tags = QLineEdit(placeholderText=tr("séparées par des virgules"))
        self.new_tags.setAccessibleName(tr("Nouvelles étiquettes"))
        layout.addWidget(QLabel(tr("Ajouter d’autres étiquettes :")))
        layout.addWidget(self.new_tags)
        self.mode = QComboBox()
        for text, value in ((tr("Notes : ne pas changer"), ""), (tr("Ajouter à la fin de chaque note"), batch.APPEND),
                            (tr("Retirer ces lignes des notes"), batch.REMOVE),
                            (tr("Remplacer chaque note (vide : effacer)"), batch.REPLACE)):
            self.mode.addItem(text, value)
        self.mode.setAccessibleName(tr("Action sur les notes"))
        layout.addWidget(self.mode)
        self.note = QPlainTextEdit()
        self.note.setAccessibleName(tr("Texte de la note"))
        self.note.setMaximumHeight(100)
        self.note.setEnabled(False)
        self.mode.currentIndexChanged.connect(lambda _: self.note.setEnabled(bool(self.mode.currentData())))
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Voir les changements…"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def operations(self):
        out = {}
        for field, box in self.lists.items():
            add, remove = [], []
            for n in range(box.count()):
                item = box.item(n)
                value, state = item.data(Qt.UserRole), item.checkState()
                if state != self.start[field, value] and state != Qt.PartiallyChecked:
                    (add if state == Qt.Checked else remove).append(value)
            if field == "tags":
                add += [t.strip() for t in self.new_tags.text().split(",") if t.strip()]
            if add or remove:
                out[field] = add, remove
        if self.mode.currentData():
            out["notes"] = self.mode.currentData(), self.note.toPlainText()
        return out


class Preview(QDialog):
    """Each value that will change, before and after."""
    def __init__(self, window, changes, remarks, action, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Changements à confirmer"))
        self.resize(820, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        for text in (tr("{0} élément(s) changeront.").format(len(changes)), *remarks):
            layout.addWidget(QLabel(text, wordWrap=True, textFormat=Qt.PlainText))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(tr("Changements"))
        for key, fields in changes.items():
            d = window.docs[window.number[key]] if key in window.number else None
            head = QTreeWidgetItem(self.tree, [f"{d['title']}  ({d['path'].name})" if d else key])
            head.setToolTip(0, str(window.lib / key))
            for field, (before, after) in fields.items():
                # restoring a field that was not saved: the original value comes back
                new = tr("valeur d’origine") if after is None else shown(field, after)
                text = f"{NAMES[field]} : {shown(field, before)}  →  {new}"
                QTreeWidgetItem(head, [text]).setToolTip(0, text)
        self.tree.expandAll()
        layout.addWidget(self.tree)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(action)
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Retour"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def reload(window):
    window.scan()
    window.redraw()


def edit(window, chosen, parent=None):
    """chosen: indexes of the selected entries."""
    parent = parent or window
    if window.edits is None:
        return QMessageBox.warning(parent, TITLE, UNREADABLE)
    keys = list(dict.fromkeys(window.docs[i]["key"] for i in chosen))
    dialog = Choices(window, keys, parent)
    try:
        while dialog.exec() == QDialog.Accepted:
            keys = [k for k in keys if k in window.number]  # it may have been scanned again
            edits = window.edits
            if edits is None:
                return QMessageBox.warning(parent, TITLE, UNREADABLE)
            changes, kept = batch.plan(entries(window, keys), edits, dialog.operations())
            remarks = [tr("{0} élément(s) gardent le groupe de leur dossier : déplace-les pour le changer.").format(len(kept))] \
                if kept else []
            if not changes:
                QMessageBox.information(dialog, TITLE, "\n".join([tr("Aucune valeur ne changerait."), *remarks]))
                continue
            preview = Preview(window, changes, [*remarks, tr("Tu pourras annuler cette modification.")],
                              tr("Enregistrer"), dialog)
            accepted = preview.exec() == QDialog.Accepted
            preview.deleteLater()
            if not accepted:
                continue
            try:
                batch.apply(window.root, changes, edits)
            except batch.Changed:
                QMessageBox.warning(parent, TITLE, STALE)
            except (OSError, ValueError) as error:
                QMessageBox.warning(parent, TITLE, tr("Non enregistré : {0}").format(error))
            return reload(window)
    finally:
        dialog.deleteLater()


def can_undo(window):
    try:
        return bool(batch.history(window.root))
    except (OSError, ValueError):
        return False


def undo(window, parent=None):
    parent = parent or window
    try:
        past = batch.history(window.root)
        edits = batch.read(window.root / "modifications.json", dict)
        if not past:
            return QMessageBox.information(parent, TITLE, tr("Aucune modification groupée à annuler."))
        step = past[-1]
        changes, later = batch.reversal(edits, step)
        remarks = [tr("Modification du {0}.").format(step['when'])]
        if later:
            names = ", ".join(f"{key} ({NAMES[field]})" for key, field in later[:6])
            remarks.append(tr("{0} valeur(s) modifiée(s) depuis seront conservées : {1}").format(len(later), names)
                           + ("…" if len(later) > 6 else ""))
        preview = Preview(window, changes, remarks, tr("Annuler la modification"), parent)
        accepted = preview.exec() == QDialog.Accepted
        preview.deleteLater()
        if not accepted:
            return
        batch.undo(window.root, step)
    except batch.Changed:
        QMessageBox.warning(parent, TITLE, STALE)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        QMessageBox.warning(parent, TITLE, tr("Annulation impossible : {0}").format(error))
    reload(window)
