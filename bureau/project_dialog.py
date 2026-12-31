"""The home view of a project and the TODO / FIXME list. Both only read the projects."""
# Path from repository root: bureau/project_dialog.py
import threading
from datetime import datetime
from pathlib import Path

from . import actions, filetypes, overview, quickview, todos, reveal
from ._qt import (QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTabWidget, QTimer,
                  QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Qt)
from .paths import norm
from .windows import bring_to_front
from .i18n import tr

TITLE = tr("TODO et FIXME")
SHOWN = 5000  # rows of the list


def open_at(window, key, path, line=None, parent=None):
    """Open a project file with the editor configured for its format."""
    parent = parent or window
    if key is not None and key not in window.number:
        return QMessageBox.warning(parent, tr("Projet"), tr("Ce projet n’est plus dans la liste."))
    if not Path(path).is_file():
        return QMessageBox.warning(parent, tr("Projet"), tr("Ce fichier n’existe plus :\n{0}").format(path))
    actions.open_in_editor(window, key, path, line, parent)


def poll(owner, running, done):
    """Call done() once the background work has ended."""
    timer = QTimer(owner, interval=100)

    def check():
        if not running():
            timer.stop()
            done()
    timer.timeout.connect(check)
    timer.start()
    return timer


class TodoList(QWidget):
    """projects: [(key, name, folder)]."""
    def __init__(self, window, projects, parent=None):
        super().__init__(parent)
        self.library, self.projects, self.scan = window, projects, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.search = QLineEdit(placeholderText=tr("Filtrer : projet, fichier, mot…"), clearButtonEnabled=True)
        self.search.setAccessibleName(tr("Filtrer les TODO"))
        self.search.textChanged.connect(lambda _: self.fill())
        row.addWidget(self.search, 1)
        self.again = QPushButton(tr("Actualiser"), autoDefault=False)
        self.again.clicked.connect(lambda _: self.start())
        row.addWidget(self.again)
        self.skipped = QPushButton(autoDefault=False)
        self.skipped.clicked.connect(lambda _: self.show_skipped())
        row.addWidget(self.skipped)
        layout.addLayout(row)
        self.status = QLabel(wordWrap=True)
        layout.addWidget(self.status)
        self.tree = QTreeWidget()
        reveal.attach(self.tree, lambda row: row.data(0, Qt.UserRole)["path"])
        self.tree.setAccessibleName(TITLE)
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels([tr("Projet"), tr("Fichier"), tr("Ligne"), "Type", tr("Extrait")])
        for column, width in enumerate((140, 240, 60, 70)):
            self.tree.setColumnWidth(column, width)
        self.tree.itemActivated.connect(lambda item, _: self.open(item))
        layout.addWidget(self.tree)
        self.start()

    def start(self):
        if self.scan and self.scan.running:
            return
        self.scan = todos.Scan(self.projects, self.library.cache / "todos.json").start()
        self.again.setEnabled(False)
        self.skipped.setVisible(False)
        self.status.setText(tr("Lecture des fichiers de code…"))
        scan = self.scan
        self.destroyed.connect(lambda *_, s=scan: s.cancel())
        self.timer = poll(self, lambda: scan.running, self.finished)

    def finished(self):
        self.again.setEnabled(True)
        self.skipped.setText(tr("Non lus ({0})…").format(len(self.scan.problems)))
        self.skipped.setVisible(bool(self.scan.problems))
        self.fill()

    def fill(self):
        if self.scan is None or self.scan.running:
            return
        words = norm(self.search.text()).split()
        items = [x for x in self.scan.items
                 if all(w in norm(f"{x['project']} {x['file']} {x['tag']} {x['text']}") for w in words)]
        self.tree.clear()
        for x in items[:SHOWN]:
            row = QTreeWidgetItem(self.tree, [x["project"], x["file"], str(x["line"]), x["tag"], x["text"]])
            row.setData(0, Qt.UserRole, x)
            row.setToolTip(1, x["path"])
            row.setToolTip(4, x["text"])
        if not self.projects:
            text = tr("Aucun projet détecté dans cet espace.")
        elif not self.scan.items:
            text = tr("Aucun TODO ni FIXME dans les commentaires des fichiers lus.")
        else:
            text = tr("{0} élément(s). Entrée ou double-clic ouvre le fichier à la ligne.").format(len(items))
            if len(items) > SHOWN:
                text += tr(" Les {0} premiers sont affichés : précise le filtre.").format(SHOWN)
        self.status.setText(tr("{0} ({1} fichier(s) lu(s), {2} inchangé(s).)").format(text, self.scan.read, self.scan.kept))

    def open(self, row):
        x = row.data(0, Qt.UserRole)
        open_at(self.library, x["key"], x["path"], x["line"], self.window())

    def show_skipped(self):
        lines = "\n".join(f"{path} : {why}" for path, why in self.scan.problems)
        box = QMessageBox(QMessageBox.Information, TITLE, tr("{0} élément(s) non lus.").format(len(self.scan.problems)), parent=self)
        box.setDetailedText(lines)
        box.exec()


def projects_of(window):
    if window.project:  # the window of one project: its folder is the project, not an entry
        return [(None, window.lib.name, window.lib)]
    return [(d["key"], d["title"], d["path"]) for d in window.docs
            if d["kind"] == filetypes.PROJECT and d["key"] not in window.archived]


def shown(dialog):
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    bring_to_front(dialog)
    return dialog


def show_todos(window):
    dialog = QDialog(window)
    dialog.setWindowTitle(TITLE)
    dialog.resize(1000, 620)
    layout = QVBoxLayout(dialog)
    dialog.todos = TodoList(window, projects_of(window))
    layout.addWidget(dialog.todos)
    return shown(dialog)


def git_text(git):
    if git is None:
        return tr("Git : ce dossier n’est pas un dépôt.")
    lines = [tr("Branche : {0}").format(git['branch'])]
    if git["parent"]:
        lines.append(tr("Le dépôt est le dossier parent : {0}").format(git['parent']))
    status = git["status"]
    if status is None:
        lines.append(git["why"])
    elif not status["files"]:
        lines.append(tr("Aucun changement à valider."))
    else:
        lines.append(tr("Indexés : {0} · modifiés : {1} · non suivis : {2} · conflits : {3}").format(status['staged'], status['modified'], status['untracked'], status['conflicts']))
        lines += status["files"][:overview.SHOWN]
        if len(status["files"]) > overview.SHOWN:
            lines.append(tr("… et {0} autre(s)").format(len(status['files']) - overview.SHOWN))
    if status and status["tracking"]:
        lines.append(tr("Dépôt distant : {0}").format(status['tracking']))
    return "\n".join(lines)


class Home(QDialog):
    def __init__(self, window, key, parent=None):
        super().__init__(parent or window)
        d = window.docs[window.number[key]]
        self.library, self.key, self.name, self.folder = window, key, d["title"], Path(d["path"])
        self.data, self.stopped = None, threading.Event()
        self.setWindowTitle(tr("Projet : {0}").format(self.name))
        self.resize(1000, 700)
        layout = QVBoxLayout(self)
        self.status = QLabel(tr("Lecture du projet…"), wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()
        self.destroyed.connect(lambda *_, stopped=self.stopped: stopped.set())
        self.timer = poll(self, self.thread.is_alive, self.fill)

    def read(self):
        try:
            self.data = overview.collect(self.folder, self.stopped.is_set)
        except Exception as error:  # shown in the window
            self.data = {"error": tr("Lecture du projet impossible.\n{0}").format(error)}

    def fill(self):
        data = self.data
        if data["error"]:
            return self.status.setText(f"{self.folder}\n{data['error']}")
        self.status.setText(str(self.folder))
        self.tabs.addTab(self.summary(data), tr("Vue d’ensemble"))
        doc = self.library.docs[self.library.number[self.key]] if self.key in self.library.number else None
        edit = actions.editor_opener(self.library, doc, self) if doc else None
        readme = data["readme"]
        self.tabs.addTab(quickview.text_preview(readme, edit) if readme else
                         quickview.message(tr("Aucun README à la racine du projet.")), "README")
        for path in data["manifests"]:
            self.tabs.addTab(quickview.text_preview(path, edit), path.name.replace("&", "&&"))
        if not data["manifests"]:
            self.tabs.addTab(quickview.message(tr("Aucun manifeste reconnu à la racine du projet.")), tr("Manifestes"))
        self.todos = TodoList(self.library, [(self.key, self.name, self.folder)])
        self.tabs.addTab(self.todos, TITLE)

    def summary(self, data):
        page = QWidget()
        layout = QVBoxLayout(page)
        languages = ", ".join(f"{name} ({count})" for name, count in data["languages"][:8]) or tr("aucun reconnu")
        lines = [tr("Langages : {0}").format(languages), tr("Cadriciel : {0}").format(data['framework'] or tr('aucun reconnu')), "",
                 git_text(data["git"])]
        if data["problems"]:
            lines += ["", tr("{0} élément(s) du projet n’ont pas pu être regardés.").format(len(data['problems']))]
        text = QLabel("\n".join(lines), wordWrap=True, textFormat=Qt.PlainText)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        layout.addWidget(text)
        layout.addWidget(QLabel(tr("Fichiers modifiés récemment (Entrée ou double-clic pour ouvrir) :")))
        self.recent = QTreeWidget()
        self.recent.setAccessibleName(tr("Fichiers modifiés récemment"))
        self.recent.setRootIsDecorated(False)
        self.recent.setHeaderLabels([tr("Fichier"), tr("Modifié le")])
        self.recent.setColumnWidth(0, 640)
        for name, when in data["recent"]:
            try:
                date = f"{datetime.fromtimestamp(when):%Y-%m-%d %H:%M}"
            except (OverflowError, OSError, ValueError):
                date = "?"
            QTreeWidgetItem(self.recent, [name, date])
        self.recent.itemActivated.connect(lambda item, _: self.open(item.text(0)))
        reveal.attach(self.recent, lambda item: self.folder / item.text(0))
        layout.addWidget(self.recent, 1)
        return page

    def open(self, name):
        path = self.folder / name
        # what an editor can't show goes to the computer's application
        if actions.can_edit(path):
            return open_at(self.library, self.key, path, None, self)
        if not path.is_file():
            return QMessageBox.warning(self, tr("Projet"), tr("Ce fichier n’existe plus :\n{0}").format(path))
        QApplication.processEvents()
        self.library.open_with_system({"path": path, "kind": filetypes.kind_of(path.name)})


def show_home(window, key):
    return shown(Home(window, key))
