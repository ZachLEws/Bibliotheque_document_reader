"""What Explorer's "with Bibliothèque" entries open, and the settings window that adds them.

A preview never opens the library, indexes nothing and writes to no file. A folder is searched
in a temporary project window (app.run_project)."""
# Path from repository root: bureau/shell.py
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QDir, QEventLoop, QLockFile
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import appearance, filetypes, quickview, reveal, shell_integration, workspaces
from ._qt import (QApplication, QDesktopServices, QDialog, QHBoxLayout, QLabel, QListWidget, QMessageBox,
                  QPushButton, QShortcut, QTimer, QUrl, QVBoxLayout, QWidget, Qt)
from .config import CFG, build_stylesheet, keys, load_settings, scheme, style_font
from .windows import allow_foreground, raise_above
from .i18n import tr
from .access import em

QUIET = 700  # ms without a new path before the window opens


def clean(argument):
    """The full path of an argument from Explorer. A drive root arrives as D:" because its
    last backslash escapes the closing quote."""
    if argument.endswith('"'):
        argument = argument[:-1] + "\\"
    return os.path.abspath(argument)


def unique(paths):
    return list({os.path.normcase(path): path for path in paths}.values())


# --- one window for a selection of several items ----------------------------------------
# Explorer starts the program once per selected item: the first one gathers the others' paths.

def server_name():
    return "bibliotheque-shell-" + hashlib.sha256(str(Path.home()).encode("utf-8", "replace")).hexdigest()[:16]


def hand_over(name, paths):
    """True once the gathering process has confirmed it has these paths."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(300):
        return False
    socket.write(json.dumps(paths).encode("ascii") + b"\n")
    socket.waitForBytesWritten(1000)
    while not socket.canReadLine():
        if not socket.waitForReadyRead(1500):
            return False
    return bytes(socket.readLine()) == b"ok\n"


def collect(paths, name=None, quiet=QUIET):
    """All the paths of one selection, or None if another process has taken ours."""
    name = name or server_name()
    lock = QLockFile(os.path.join(QDir.tempPath(), name + ".lock"))
    deadline = time.monotonic() + 8
    while not lock.tryLock(50):
        if hand_over(name, paths):
            return None
        if time.monotonic() > deadline:  # never drop a request: open our own window
            return paths
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(name)  # left over after a crash
    gathered, loop = list(paths), QEventLoop()
    timer = QTimer(singleShot=True, interval=quiet)
    timer.timeout.connect(loop.quit)

    def read(socket):
        if not socket.canReadLine():
            return
        try:
            received = json.loads(bytes(socket.readLine()))
            gathered.extend(x for x in received if isinstance(x, str))
        except (ValueError, TypeError):
            return
        socket.write(b"ok\n")
        socket.flush()
        timer.start()

    def connected():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: read(s))
            read(socket)  # it may already be there
    server.newConnection.connect(connected)
    try:
        if server.listen(name):
            timer.start()
            loop.exec()
    finally:
        server.close()
        lock.unlock()
    return unique(gathered)


# --- the preview --------------------------------------------------------------------------

def entry(path):
    path = Path(path)
    if path.is_dir():
        kind = filetypes.PROJECT
    else:
        kind = filetypes.kind_of(path.name) or "other"
    return {"path": path, "kind": kind, "title": path.name or str(path)}


def contents(doc):
    """The preview widget. A folder that is not a project is shown as the list of what it holds."""
    path = doc["path"]
    if not path.exists():
        return quickview.message(tr("Ce fichier ou dossier n’existe plus."))
    if doc["kind"] == filetypes.PROJECT:
        try:
            names = os.listdir(path)
        except OSError:
            return quickview.message(tr("Dossier illisible."))
        if not filetypes.has_project_marker(names):
            return quickview.plain("\n".join(sorted(names, key=str.casefold)[:quickview.ROWS]))
    return quickview.body(doc, 760)


def search_folder(path, parent=None):
    """The temporary search window of a folder, as its own program."""
    try:
        if not os.path.isdir(path):
            raise OSError(tr("Ce dossier n’existe plus."))
        allow_foreground()
        subprocess.Popen([*shell_integration.program(), "--project", str(path)])
    except OSError as error:
        QMessageBox.warning(parent, tr("Bibliothèque"), tr("Impossible d’ouvrir le dossier :\n{0}").format(error))


def open_path(path, parent=None):
    """With the computer's own application. A script is never run."""
    if path.is_file() and path.suffix.lower() in filetypes.RUNNABLE:
        question = (tr("« {0} » est un script : l’ouvrir pourrait l’exécuter.\nOuvrir plutôt le dossier qui le "
                "contient ?").format(path.name))
        if QMessageBox.question(parent, tr("Ouverture"), question) != QMessageBox.Yes:
            return
        path = path.parent
    if not (path.exists() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))):
        QMessageBox.warning(parent, tr("Ouverture"), tr("Impossible d’ouvrir :\n{0}").format(path))


class Preview(QDialog):
    """The selected items, one at a time. Escape closes."""
    def __init__(self, paths):
        super().__init__(None)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Aperçu avec Bibliothèque"))
        self.resize(1000 if len(paths) > 1 else 820, 700)
        self.docs, self.shown = [entry(path) for path in paths], None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row, 1)
        self.items = QListWidget()
        self.items.addItems([doc["title"] for doc in self.docs])
        self.items.setMinimumWidth(max(220, em(self.items, 28)))
        self.items.setMaximumWidth(max(220, em(self.items, 40)))
        self.items.setVisible(len(paths) > 1)
        row.addWidget(self.items)
        self.page = QWidget()
        self.column = QVBoxLayout(self.page)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        style_font(self.title, "title")
        self.info = quickview.message("")
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.column.addWidget(self.title)
        self.column.addWidget(self.info)
        row.addWidget(self.page, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        layout.addLayout(buttons)
        for text, action in ((tr("Ouvrir"), lambda: open_path(self.doc["path"], self)),
                             (reveal.title(), lambda: reveal.show(self.doc["path"], self)),
                             (tr("Rechercher dans ce dossier"), self.search),
                             (tr("Fermer"), self.close)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            buttons.addWidget(button)
        self.items.currentRowChanged.connect(self.show_entry)
        self.items.setCurrentRow(0)

    def show_entry(self, row):
        if not 0 <= row < len(self.docs):
            return
        self.doc = self.docs[row]
        self.title.setText(self.doc["title"])
        self.info.setText(quickview.details(self.doc))
        if self.shown:
            self.column.removeWidget(self.shown)
            self.shown.hide()
            self.shown.deleteLater()
        self.shown = contents(self.doc)
        self.column.addWidget(self.shown, 1)

    def search(self):
        path = self.doc["path"]
        search_folder(path if path.is_dir() else path.parent, self)


def apply_look():
    """The saved theme and text size. Before the first real launch nothing is read, so that
    launch still asks what a new installation is asked."""
    if not workspaces.all_spaces():
        return
    store = workspaces.store_for()
    load_settings(store)
    appearance.load(store)
    hints = QApplication.styleHints()
    dark = hasattr(hints, "colorScheme") and hints.colorScheme() == Qt.ColorScheme.Dark
    name = CFG["theme"]
    if name == "system":
        name = CFG["dark_scheme" if dark else "light_scheme"]
    colors = scheme(name)
    QApplication.setStyle(tr("Fusion"))
    QApplication.instance().setStyleSheet(build_stylesheet(colors))
    font = QApplication.font()
    if CFG["font"]:
        font.setFamily(CFG["font"])
    if CFG["text"]:
        font.setPointSize(max(7, CFG["text"]))
    QApplication.setFont(font)


def run(app, arguments, open_folder):
    """Handle --shell. open_folder(app, folder) runs a search window and returns its exit code."""
    paths = unique(clean(argument) for argument in arguments)
    # Explorer starts us in the browsed folder: programs found there must never be run
    os.chdir(Path.home())
    paths = collect(paths) if paths else []
    if paths is None:
        return 0
    if not paths:
        QMessageBox.information(None, tr("Bibliothèque"), tr("Aucun fichier ni dossier reçu."))
        return 1
    if len(paths) == 1 and os.path.isdir(paths[0]):
        try:
            return open_folder(app, Path(paths[0]))
        except OSError as error:
            QMessageBox.warning(None, tr("Bibliothèque"), tr("Impossible d’ouvrir le dossier :\n{0}").format(error))
            return 1
    apply_look()
    window = Preview(paths)
    QShortcut(keys("close"), window, window.close)
    window.show()
    QTimer.singleShot(0, window, lambda: raise_above(window))
    return app.exec()


# --- turning the integration on and off ---------------------------------------------------

UNAVAILABLE = (tr("Le menu « avec Bibliothèque » n’existe pour le moment que sous Windows.\n"
               "Sur cet ordinateur, glisse des fichiers ou un dossier dans la fenêtre de Bibliothèque."))
ABOUT = (tr("Ajoute au clic droit de l’Explorateur de fichiers, pour ton compte Windows seulement :\n"
         "• sur un fichier : « Aperçu avec Bibliothèque » ;\n"
         "• sur un dossier : « Rechercher avec Bibliothèque ».\n\n"
         "Sous Windows 11, ces entrées sont dans « Afficher plus d’options ». Aucune application par "
         "défaut n’est changée et aucun fichier n’est touché. Pour les retirer : « Désactiver » ici, "
         "ou désinstaller l’application installée."))
STATES = {"installed": tr("Activé."), "absent": tr("Désactivé."),
          "outdated": tr("Incomplet, ou enregistré pour une autre copie de l’application : réactive-le.")}


class Integration(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Intégration à l’Explorateur de fichiers"))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(ABOUT if shell_integration.supported() else UNAVAILABLE, wordWrap=True))
        self.state = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.state)
        row = QHBoxLayout()
        row.addStretch()
        self.enable_button, self.disable_button = (QPushButton(text, autoDefault=False) for text in (tr("Activer…"), tr("Désactiver")))
        close = QPushButton(tr("Fermer"), autoDefault=False)
        for button, action in ((self.enable_button, self.enable), (self.disable_button, self.disable), (close, self.reject)):
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        layout.addLayout(row)
        self.refresh()

    def refresh(self):
        state = None
        if shell_integration.supported():
            try:
                state = shell_integration.status()
                self.state.setText(tr("État : {0}").format(STATES[state]))
            except OSError as error:
                self.state.setText(tr("État inconnu : {0}").format(error))
        self.enable_button.setEnabled(state in ("absent", "outdated"))
        self.disable_button.setEnabled(state in ("installed", "outdated"))

    def enable(self):
        question = tr("Ajouter les deux entrées « avec Bibliothèque » au clic droit de l’Explorateur ?")
        if QMessageBox.question(self, self.windowTitle(), question, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        self.change(shell_integration.install)

    def disable(self):
        self.change(shell_integration.uninstall)

    def change(self, action):
        try:
            action()
        except OSError as error:
            QMessageBox.warning(self, self.windowTitle(), tr("Windows a refusé la modification :\n{0}").format(error))
        self.refresh()
