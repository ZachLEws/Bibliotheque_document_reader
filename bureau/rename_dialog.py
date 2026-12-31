"""Batch renaming: the pattern, the preview of every name, confirmation and undo."""
# Path from repository root: bureau/rename_dialog.py
from pathlib import Path

from . import editor, filetypes, lifecycle, rename, routes, textfile
from ._qt import (QComboBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QMessageBox, QTreeWidget,
                  QTreeWidgetItem, QVBoxLayout)
from .i18n import tr

TITLE = tr("Renommage en lot")


def blocked(window, key, path):
    """Why this file must keep its name, or None."""
    if path.is_dir():
        return tr("dossier de projet : renomme-le seul")
    problem = window.protected(path)
    if problem:
        return problem
    resolved = path.resolve()
    if any(x.path == resolved for x in window.editors):
        return tr("ouvert dans l’éditeur : ferme-le d’abord")
    if textfile.draft_file(editor.backup_root(), resolved).exists():
        return tr("du texte non enregistré reste à récupérer : ouvre-le dans l’éditeur")


def items(window, keys):
    """What rename.proposals needs to know about these entries."""
    out = []
    for key in keys:
        d = window.docs[window.number[key]]
        path = d["path"]
        if window.project and not window.project.get("plain"):
            project = window.lib.name
        else:
            root = routes.find_project_root(path, window.lib, Path.home(), window.roots)
            project = Path(root).name if root else None
        why = tr("dossier de projet : renomme-le seul") if d["kind"] == filetypes.PROJECT else blocked(window, key, path)
        out.append({"key": key, "path": path, "title": d["title"], "project": project, "blocked": why})
    return out


def saved(window):
    return {name: getattr(window, name) for name in ("favs", "recent", "opens", "lists", "copies", "planner", "agenda")}


def extension(row):
    old, new = row["path"].suffix, Path(row["name"]).suffix
    if old != new:
        return f"{old} → {new}"
    typed = Path(Path(row["name"]).stem).suffix.lower()
    if typed in filetypes.EXTENSIONS:  # "notes.txt.pdf": the pattern does not change the type
        return tr("reste {0} (« {1} » fait partie du nom)").format(old, typed)
    return tr("{0} conservée").format(old)


class Preview(QDialog):
    """Old and proposed names. plan() gives the rows again from what is on disk now; nothing is
    renamed unless they are still the ones shown when the button is pressed."""
    def __init__(self, window, plan, action, parent, options=()):
        super().__init__(parent)
        self.plan, self.action, self.rows = plan, action, []
        self.setWindowTitle(TITLE)
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        for widget in options:
            layout.addWidget(widget)
        self.summary = QLabel(wordWrap=True)
        layout.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Nom actuel"), tr("Nouveau nom"), tr("Extension"), tr("État")])
        self.tree.setRootIsDecorated(False)
        self.tree.setAccessibleName(tr("Noms proposés"))
        layout.addWidget(self.tree)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.confirm = buttons.button(QDialogButtonBox.Ok)
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setText(tr("Annuler"))
        # Enter in the pattern field must never rename
        self.confirm.setAutoDefault(False)
        cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.fill()

    def fill(self):
        try:
            self.rows, problem = self.plan(), None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.rows, problem = [], str(error)
        self.tree.clear()
        for row in self.rows:
            state = row["problem"] or (tr("inchangé") if row["same"] else tr("sera renommé"))
            new = "" if row["problem"] and row["name"] == row["path"].name else row["name"]
            line = QTreeWidgetItem(self.tree, [row["path"].name, new, extension(row), state])
            for column in range(4):
                line.setToolTip(column, str(row["path"]) if column == 0 else line.text(column))
        for column, width in enumerate((270, 270, 160)):
            self.tree.setColumnWidth(column, width)
        count = len(rename.ready(self.rows))
        refused = sum(bool(r["problem"]) for r in self.rows)
        self.summary.setText(problem or tr("{0} fichier(s) seront renommés sur le disque.").format(count)
                             + (tr(" {0} ne peuvent pas l’être et garderont leur nom.").format(refused) if refused else ""))
        self.confirm.setText(tr("{0} {1} fichier(s)").format(self.action, count))
        self.confirm.setEnabled(bool(count))

    def accept(self):
        shown = self.rows
        self.fill()
        if self.rows != shown:
            return QMessageBox.warning(self, TITLE, tr("Les fichiers ont changé. Vérifie la liste, puis confirme de nouveau."))
        if rename.ready(self.rows):
            super().accept()


def follow(window, mapping):
    """Favorites, lists, planner, search index and what is shown, under the new names."""
    def renamed(key):
        return mapping.get(key, key)
    window.follow(renamed)
    window.renamed_on_disk(renamed)


def perform(window, parent, operation):
    """Rename, and bring everything up to date."""
    waiting, done = rename.pending(window.root), True
    try:
        follow(window, operation())
    except rename.Failed as failed:
        follow(window, failed.stuck)
        rest = tr("\nIls gardent leur nouveau nom :\n") + "\n".join(failed.stuck.values()) if failed.stuck else ""
        QMessageBox.warning(parent, TITLE, tr("Le renommage a échoué et a été annulé (fichier ouvert ?).\n{0}{1}").format(failed, rest))
    except rename.Interrupted as error:
        done = False
        QMessageBox.warning(parent, TITLE, tr("Le renommage a été interrompu. Il sera proposé de le rétablir.\n{0}").format(error))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        QMessageBox.warning(parent, TITLE, tr("Rien n’a été renommé.\n{0}").format(error))
    window.archived = lifecycle.archived(window.root)
    window.save_state()
    if done and not waiting:
        rename.finish(window.root)
    window.scan()
    window.redraw()


def recover(window, parent=None):
    """Offer to put an interrupted renaming back. False while one is still waiting."""
    parent = parent or window
    if not rename.pending(window.root):
        return True
    if QMessageBox.question(parent, TITLE, tr("Un renommage en lot a été interrompu. Remettre les anciens noms ?")) \
            != QMessageBox.Yes:
        return False
    try:
        back, left = rename.recover(window.root, window.lib)
        follow(window, back)
        window.save_state()
        if not left:
            rename.finish(window.root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        QMessageBox.warning(parent, TITLE, tr("Rétablissement impossible :\n{0}").format(error))
        return False
    window.archived = lifecycle.archived(window.root)
    window.scan()
    window.redraw()
    if left:
        QMessageBox.warning(parent, TITLE, tr("Ces fichiers n’ont pas pu reprendre leur ancien nom :\n") + "\n".join(left))
    return not left


def edit(window, chosen, parent=None):
    """chosen: indexes of the selected entries."""
    parent = parent or window
    if not recover(window, parent):
        return
    keys = list(dict.fromkeys(window.docs[i]["key"] for i in chosen))
    pattern, case = QLineEdit("{nom}"), QComboBox()
    pattern.setAccessibleName(tr("Modèle de nom"))
    case.addItem(tr("Extensions : les garder telles quelles"), False)
    case.addItem(tr("Extensions : les mettre en minuscules"), True)
    case.setAccessibleName(tr("Extensions"))
    text = tr("Modèle (sans l’extension) : ") + ", ".join(f"{{{k}}} {v}" for k, v in rename.TOKENS.items()) + \
        tr(". Les titres, étiquettes et notes ne changent pas.")

    def plan():
        problem = rename.pattern_problem(pattern.text())
        if problem:
            raise ValueError(problem)
        present = [k for k in keys if k in window.number]
        return rename.plan(rename.proposals(items(window, present), pattern.text(), case.currentData()),
                           rename.used_keys(window.root, saved(window)))

    dialog = Preview(window, plan, tr("Renommer"), parent, (QLabel(text, wordWrap=True), pattern, case))
    pattern.textChanged.connect(lambda _: dialog.fill())
    case.currentIndexChanged.connect(lambda _: dialog.fill())
    if dialog.exec() == QDialog.Accepted:
        rows = dialog.rows
        window.close_viewers([r["key"] for r in rename.ready(rows)])
        perform(window, parent, lambda: rename.apply(window.root, rows))
    dialog.deleteLater()


def can_undo(window):
    try:
        return rename.pending(window.root) or bool(rename.history(window.root))
    except (OSError, ValueError):
        return False


def undo(window, parent=None):
    parent = parent or window
    if rename.pending(window.root):
        return recover(window, parent)
    try:
        past = rename.history(window.root)
    except (OSError, ValueError) as error:
        return QMessageBox.warning(parent, TITLE, tr("Annulation impossible : {0}").format(error))
    if not past:
        return QMessageBox.information(parent, TITLE, tr("Aucun renommage en lot à annuler."))
    step = past[-1]

    def plan():
        proposed = rename.reversal(step, window.lib, lambda key, path: blocked(window, key, path))
        return rename.plan(proposed, rename.used_keys(window.root, saved(window)))

    note = QLabel(tr("Annuler le renommage du {0} : les anciens noms reviennent.").format(step['when']), wordWrap=True)
    dialog = Preview(window, plan, tr("Rétablir"), parent, (note,))
    if dialog.exec() == QDialog.Accepted:
        rows = dialog.rows
        window.close_viewers([r["key"] for r in rename.ready(rows)])
        perform(window, parent, lambda: rename.undo(window.root, step, rows))
    dialog.deleteLater()
