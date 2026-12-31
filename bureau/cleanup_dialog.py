"""The Downloads cleanup review. Nothing is moved or deleted until the actions, chosen file by
file or on a selection, have been previewed and confirmed. Duplicates go through the
duplicate review."""
# Path from repository root: bureau/cleanup_dialog.py
from pathlib import Path

from . import cleanup, duplicates, filetypes, groups, sources, workspaces, reveal
from ._qt import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                  QInputDialog, QLabel, QMessageBox, QPushButton, QStandardPaths, Qt, QTreeWidget, QTreeWidgetItem,
                  QVBoxLayout)
from .config import SEP, label
from .constants import LEVELS
from .paths import nfc
from .i18n import tr

TITLE = tr("Nettoyage des téléchargements")


def downloads():
    return QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or str(Path.home() / "Downloads")


def destinations(window):
    """The library groups and the known projects, as places a file can be put."""
    found = []
    for level in LEVELS:
        if level == "autres" or level.startswith("*"):
            continue
        try:
            folder = window.lib / window.folder_of(level)
        except ValueError:
            continue
        # a file may use the name shown or that of the folder: "primaire_3"
        found.append({"kind": "group", "name": label(level), "match": (label(level).split(SEP)[-1], folder.name),
                      "folder": folder, "level": level})
    for d in window.docs:
        if d["kind"] == filetypes.PROJECT:
            found.append({"kind": "project", "name": d["title"], "match": (d["path"].name,),
                          "folder": d["path"], "level": None})
    return found


def refused(window, folder):
    """Why this folder can't be reviewed, or None."""
    folder = sources.canonical(folder)
    if not Path(folder).is_dir():
        return tr("Ce dossier est introuvable.")
    own = [window.root, *workspaces.other_roots()]
    if not window.home:  # when the whole user folder is the library, Downloads is inside it
        own.append(window.lib)
    if any(sources.inside(folder, sources.canonical(x)) for x in own):
        return tr("Ce dossier fait partie de la bibliothèque : choisis un dossier à trier.")


def analyse(window, folder, deep, step=None):
    """(items, excluded, compared, duplicate groups). Only reads."""
    skip = [window.root, *workspaces.other_roots()]
    if not window.home:
        skip.append(window.lib)
    files, excluded = cleanup.collect(folder, deep=deep, skip=skip, step=step)
    compared = cleanup.compare_list(files, window.duplicate_files(), window.lib)
    examined = {cleanup.key_of(x["path"], window.lib) for x in files}
    found, unread = duplicates.exact(compared, step)
    found = [g for g in found if examined.intersection(g["keys"])]
    excluded += [(key, tr("non comparé : {0}").format(why)) for key, why in unread]
    items = cleanup.review(files, found, window.lib, destinations(window))
    return items, excluded, compared, found


def move(window, item, action):
    """Move one confirmed file; its information follows. Returns why it was not done, or None."""
    target, level = cleanup.target_of(item, action), action["destination"]["level"]
    old, new = item["key"], cleanup.key_of(target, window.lib)
    if not Path(action["destination"]["folder"]).is_dir() and level is None:
        return tr("le dossier du projet n’est plus là.")
    window.close_viewers([old])
    try:
        groups.move(window.root, window.lib, old, new)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return str(error)
    if level is not None:
        window.follow_move(old, new, old.rpartition("/")[0] if not Path(old).is_absolute() else "", level)
        if window.lib in target.parents:
            parts = target.parent.relative_to(window.lib).parts
            window.home_folders.update("/".join(parts[:n]) for n in range(1, len(parts) + 1))
    else:
        def renamed(key):
            return new if key == old else key
        window.follow(renamed)
        window.renamed_on_disk(renamed)


def execute(window, planned, parent):
    """Do the confirmed actions. Returns (number done, [why each other one was not])."""
    failed, trash, moves = [], [], []
    for item, action, target, problem in planned:
        problem = problem or cleanup.changed(item)
        if problem:
            failed.append(f"{item['path'].name} : {problem}")
        elif action["action"] == cleanup.TRASH:
            trash.append(item["path"])
        else:
            moves.append((item, action))
    done = []

    def work(step):
        for n, (item, action) in enumerate(moves):
            duplicates.check(step, n, len(moves))
            problem = move(window, item, action)
            if problem:
                failed.append(f"{item['path'].name} : {problem}")
            else:
                done.append(item)
        return True
    if moves and window.with_progress(parent, tr("Rangement des fichiers…"), work) is None:
        failed.append(tr("Annulé : les fichiers restants n’ont pas été déplacés."))
        trash = []  # cancelling stops everything that is left
    if moves:
        window.archived = window.read_archived()
        window.save_state()
    if trash:
        window.trash(trash, parent, ask=False)  # already confirmed in the preview
    elif done:
        window.files_changed()
    return len(done) + sum(not path.exists() for path in trash), failed


def confirm(parent, planned):
    """Every proposed action, before anything happens. True only on an explicit confirmation."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Aperçu des actions"))
    dialog.resize(760, 480)
    layout = QVBoxLayout(dialog)
    ready = [x for x in planned if not x[3]]
    layout.addWidget(QLabel(tr("{0} action(s) seront effectuées, {1} ignorée(s). Rien n’a encore été modifié. Aucun "
            "fichier n’est remplacé.").format(len(ready), len(planned) - len(ready)), wordWrap=True))
    tree = QTreeWidget()
    tree.setObjectName("preview")
    tree.setHeaderHidden(True)
    tree.setAccessibleName(tr("Actions proposées"))
    for item, action, target, problem in planned:
        what = tr("Mettre à la corbeille") if action["action"] == cleanup.TRASH else tr("Déplacer vers {0}").format(target)
        text = f"{item['path']}  →  {what}" + (tr("  ·  IGNORÉ : {0}").format(problem) if problem else "")
        row = QTreeWidgetItem(tree, [text])
        row.setToolTip(0, text)
        row.setData(0, Qt.UserRole, str(item["path"]))
    reveal.attach(tree, lambda row: row.data(0, Qt.UserRole))
    layout.addWidget(tree)
    line = QHBoxLayout()
    accept = QPushButton(tr("Confirmer {0} action(s)").format(len(ready)), autoDefault=False)
    accept.setObjectName("confirm")
    accept.setEnabled(bool(ready))
    cancel = QPushButton(tr("Annuler"))
    cancel.setDefault(True)
    accept.clicked.connect(dialog.accept)
    cancel.clicked.connect(dialog.reject)
    line.addStretch()
    line.addWidget(cancel)
    line.addWidget(accept)
    layout.addLayout(line)
    result = dialog.exec() == QDialog.Accepted
    dialog.deleteLater()
    return result


class Review(QDialog):
    def __init__(self, window, folder, parent):
        super().__init__(parent)
        self.window_, self.folder, self.actions = window, folder, {}
        self.items, self.excluded, self.compared, self.duplicates = [], [], [], []
        self.setWindowTitle(TITLE)
        self.resize(1040, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(
            tr("Fichiers de plus de {0} jours, installateurs et copies. Rien n’est déplacé ni supprimé "
                    "sans que tu choisisses une action, puis la confirmes après l’aperçu.").format(cleanup.OLD_DAYS), wordWrap=True))
        top = QHBoxLayout()
        self.where = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        top.addWidget(self.where, 1)
        self.deep = QCheckBox(tr("Inclure les sous-dossiers"))
        top.addWidget(self.deep)
        self.button(top, tr("Autre dossier…"), "choose", self.choose_folder)
        self.button(top, tr("Analyser de nouveau"), "refresh", lambda: self.load(self.folder))
        self.by = QComboBox()
        self.by.setAccessibleName(tr("Grouper par"))
        for value, text in cleanup.GROUPINGS.items():
            self.by.addItem(tr("Grouper par : {0}").format(text), value)
        top.addWidget(self.by)
        layout.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setObjectName("candidates")
        self.tree.setAccessibleName(TITLE)
        self.tree.setHeaderLabels([tr("Fichier"), "Âge", tr("Taille"), tr("Pourquoi et suggestion"), tr("Action choisie")])
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for column, width in enumerate((250, 70, 80, 400)):
            self.tree.setColumnWidth(column, width)
        reveal.attach(self.tree, self.path_of)
        layout.addWidget(self.tree)
        self.detail = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.detail.setObjectName("detail")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.tree.currentItemChanged.connect(lambda row, _: self.explain(row))
        layout.addWidget(self.detail)
        self.skipped = QLabel(wordWrap=True)
        layout.addWidget(self.skipped)

        line = QHBoxLayout()
        line.addWidget(QLabel(tr("Pour la sélection :")))
        self.button(line, tr("Suivre la suggestion"), "suggest", self.use_suggestion)
        self.button(line, tr("Ranger dans…"), "move", self.choose_destination)
        self.button(line, tr("Corbeille"), "trash", lambda: self.assign(lambda _: {"action": cleanup.TRASH}))
        self.button(line, tr("Laisser en place"), "keep", lambda: self.assign(lambda _: None))
        line.addStretch()
        layout.addLayout(line)
        line = QHBoxLayout()
        self.button(line, tr("Examiner les doublons…"), "duplicates", self.review_duplicates)
        line.addStretch()
        self.apply_button = self.button(line, tr("Aperçu des actions…"), "preview_actions", self.apply)
        self.button(line, tr("Fermer"), "close", self.reject)
        layout.addLayout(line)
        self.by.currentIndexChanged.connect(lambda _: self.fill())
        self.deep.toggled.connect(lambda _: self.load(self.folder))

    def path_of(self, row):
        key = row.data(0, Qt.UserRole)
        return next((x["path"] for x in self.items if x["key"] == key), None)

    def button(self, row, text, name, action):
        button = QPushButton(text, autoDefault=False)
        button.setObjectName(name)
        button.clicked.connect(lambda _: action())
        row.addWidget(button)
        return button

    def load(self, folder):
        """Analyse a folder. False, leaving what is shown, if refused, unreadable or cancelled."""
        problem = refused(self.window_, folder)
        if problem:
            QMessageBox.warning(self, TITLE, f"{folder}\n{problem}")
            return False
        folder = sources.canonical(folder)
        try:
            found = self.window_.with_progress(
                self, tr("Analyse du dossier…"), lambda step: analyse(self.window_, folder, self.deep.isChecked(), step))
        except OSError as error:
            QMessageBox.warning(self, TITLE, tr("{0}\nIllisible : {1}").format(folder, error))
            return False
        if found is None:
            return False
        self.folder, self.actions = folder, {}
        self.items, self.excluded, self.compared, self.duplicates = found
        self.fill()
        return True

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Dossier à trier"), self.folder)
        if folder:
            self.load(folder)

    def fill(self):
        self.where.setText(tr("Dossier : {0}").format(self.folder))
        self.tree.clear()
        self.explain(None)
        for title, items in cleanup.grouped(self.items, self.by.currentData()):
            head = QTreeWidgetItem(self.tree, [f"{title} : {len(items)}"])
            head.setFirstColumnSpanned(True)
            head.setFlags(Qt.ItemIsEnabled)
            for item in items:
                why = " ; ".join(item["reasons"]) + ". " + item["advice"] + "."
                name = str(item["path"].relative_to(self.folder))
                row = QTreeWidgetItem(head, [name, f"{item['days']} j", self.window_.size_text(item["size"]),
                                             why, self.action_text(item)])
                row.setData(0, Qt.UserRole, item["key"])
                row.setToolTip(0, str(item["path"]))
                row.setToolTip(3, why.replace(". ", ".\n").replace(" ; ", "\n"))
                row.setToolTip(4, row.text(4))
            head.setExpanded(True)
        if not self.items:
            QTreeWidgetItem(self.tree, [tr("Aucun fichier à examiner.")]).setFlags(Qt.ItemIsEnabled)
        self.skipped.setText(tr("{0} élément(s) exclu(s) de l’analyse (survoler pour le détail).").format(len(self.excluded))
                             if self.excluded else "")
        self.skipped.setToolTip("\n".join(f"{path} : {why}" for path, why in self.excluded[:30]))
        self.findChild(QPushButton, "duplicates").setEnabled(bool(self.duplicates))
        self.apply_button.setEnabled(bool(self.actions))

    def explain(self, row):
        """Why the current file is listed, in full."""
        key = row.data(0, Qt.UserRole) if row else None
        item = next((x for x in self.items if x["key"] == key), None)
        self.detail.setText("\n".join([str(item["path"]), *item["reasons"], item["advice"]]) if item else
                            tr("Clique un fichier pour voir pourquoi il est proposé."))

    def action_text(self, item):
        action = self.actions.get(item["key"])
        if not action:
            return tr("Laisser en place")
        if action["action"] == cleanup.TRASH:
            return tr("Corbeille")
        return tr("Ranger dans « {0} »").format(action['destination']['name'])

    def selected(self):
        keys = {row.data(0, Qt.UserRole) for row in self.tree.selectedItems()}
        chosen = [x for x in self.items if x["key"] in keys]
        if not chosen:
            QMessageBox.information(self, TITLE, tr("Sélectionne d’abord un ou plusieurs fichiers."))
        return chosen

    def assign(self, action_for, chosen=None):
        """Note an action for the selected files. Nothing is done to them yet."""
        chosen = self.selected() if chosen is None else chosen
        refused_ = 0
        for item in chosen:
            action = action_for(item)
            if action and action["action"] == cleanup.TRASH and item["copies"]:
                refused_ += 1
            elif action:
                self.actions[item["key"]] = action
            else:
                self.actions.pop(item["key"], None)
        keys = {x["key"] for x in chosen}
        for n in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(n)
            for m in range(head.childCount()):
                row = head.child(m)
                if row.data(0, Qt.UserRole) in keys:
                    item = next(x for x in chosen if x["key"] == row.data(0, Qt.UserRole))
                    row.setText(4, self.action_text(item))
                    row.setToolTip(4, row.text(4))
        self.apply_button.setEnabled(bool(self.actions))
        if refused_:
            QMessageBox.information(self, TITLE, tr("{0} fichier(s) ont des copies : utilise « Examiner les doublons », qui garantit qu’il en "
                    "reste une.").format(refused_))

    def use_suggestion(self):
        chosen = self.selected()
        without = [x for x in chosen if not x["suggestion"]]
        self.assign(lambda x: x["suggestion"], [x for x in chosen if x["suggestion"]])
        if without:
            QMessageBox.information(self, TITLE, tr("{0} fichier(s) sans action suggérée : inchangé(s).").format(len(without)))

    def choose_destination(self):
        chosen = self.selected()
        if not chosen:
            return
        places = destinations(self.window_)
        if not places:
            return QMessageBox.information(self, TITLE, tr("Aucun groupe ni projet pour le moment."))
        names = [f"{tr('Projet') if x['kind'] == 'project' else tr('Groupe')} : {x['name']}  ({x['folder']})" for x in places]
        name, ok = QInputDialog.getItem(self, TITLE, tr("Ranger dans :"), names, 0, False)
        if ok:
            action = {"action": cleanup.MOVE, "destination": places[names.index(name)]}
            self.assign(lambda _: action, chosen)

    def review_duplicates(self):
        keys = {cleanup.key_of(x["path"], self.window_.lib) for x in self.items}
        self.window_.show_duplicates(files=self.compared, only=keys, parent=self)
        chosen = self.actions
        if self.load(self.folder):  # what was chosen for the files still there is kept
            self.actions = {x["key"]: chosen[x["key"]] for x in self.items if x["key"] in chosen
                            and not (x["copies"] and chosen[x["key"]]["action"] == cleanup.TRASH)}
            self.fill()

    def apply(self):
        planned = cleanup.plan(self.items, self.actions)
        if not planned or not confirm(self, planned):
            return
        count, failed = execute(self.window_, planned, self)
        message = tr("{0} action(s) effectuée(s).").format(count)
        if failed:
            message += tr("\n\nNon fait :\n") + "\n".join(failed[:12]) + ("\n…" if len(failed) > 12 else "")
        QMessageBox.information(self, TITLE, message)
        self.load(self.folder)


def show(window):
    parent = QApplication.activeModalWidget() or window
    dialog = Review(window, downloads(), parent)
    if not Path(dialog.folder).is_dir():
        dialog.folder = QFileDialog.getExistingDirectory(parent, tr("Dossier à trier"), str(Path.home()))
    if dialog.folder and dialog.load(dialog.folder):
        dialog.exec()
    dialog.deleteLater()
