"""« Afficher dans l’Explorateur » (Finder, file manager): the folder holding an item is opened with
the item selected. Where nothing can select it, only the folder is opened and the user is told.
The item itself is never opened or run, and no file association changes."""
# Path from repository root: bureau/reveal.py
import os
import subprocess
import sys
from pathlib import Path

from ._qt import QDesktopServices, QMenu, QMessageBox, QUrl, Qt
from .i18n import tr

SELECTED, FOLDER = "selected", "folder"
TITLES = {"win32": tr("Afficher dans l’Explorateur"), "darwin": tr("Afficher dans le Finder")}


class Missing(OSError):
    pass


def title():
    return TITLES.get(sys.platform, tr("Afficher dans le gestionnaire de fichiers"))


def select_windows(path):
    """Through the shell itself: « explorer /select, » misreads commas in a path."""
    import ctypes
    shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    shell32.SHParseDisplayName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                           ctypes.c_ulong, ctypes.c_void_p]
    shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    started = ole32.CoInitialize(None) >= 0  # Qt has usually done it already
    item = ctypes.c_void_p()
    try:
        if shell32.SHParseDisplayName(path, None, ctypes.byref(item), 0, None) < 0:
            return False
        return shell32.SHOpenFolderAndSelectItems(item, 0, None, 0) >= 0
    finally:
        if item:
            ole32.CoTaskMemFree(item)
        if started:
            ole32.CoUninitialize()


def select_command(path):
    """The command that selects the item, outside Windows."""
    if sys.platform == "darwin":
        return ["/usr/bin/open", "-R", path]
    # the file managers of most Linux desktops; dbus-send splits lists at commas, a URI has none
    return ["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
            "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
            f"array:string:{Path(path).as_uri()}", "string:"]


def select(path):
    """True if the file manager opened with the item selected."""
    try:
        if sys.platform == "win32":
            return select_windows(path)
        return subprocess.run(select_command(path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def open_folder(folder):
    """Opens a folder, and nothing else than a folder."""
    if not os.path.isdir(folder) or sys.platform == "darwin" and folder.lower().endswith(".app"):
        return False  # opening an application bundle would start it
    # the final separator keeps Windows from starting a program named like the folder
    return QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(folder, "")))


def reveal(path):
    """SELECTED or FOLDER. Missing if the item is gone, OSError if nothing could be opened."""
    path = os.path.abspath(path)  # not resolved: a link is shown where it is
    if not os.path.lexists(path):
        raise Missing(path)
    if select(path):
        return SELECTED
    if not open_folder(os.path.dirname(path)):
        raise OSError(tr("Le dossier ne peut pas être ouvert."))
    return FOLDER


def show(path, parent=None):
    """reveal(), saying what went wrong or what could not be done."""
    path = os.path.abspath(path)
    try:
        outcome = reveal(path)
    except Missing:
        folder = os.path.dirname(path)
        if not os.path.isdir(folder):
            return QMessageBox.warning(parent, title(), tr("Cet élément et son dossier n’existent plus, ou ne sont pas accessibles :\n{0}").format(path))
        question = tr("Cet élément n’existe plus :\n{0}\n\nOuvrir le dossier qui le contenait ?").format(path)
        if QMessageBox.question(parent, title(), question) == QMessageBox.Yes and not open_folder(folder):
            QMessageBox.warning(parent, title(), tr("Impossible d’ouvrir :\n{0}").format(folder))
        return
    except OSError as error:
        return QMessageBox.warning(parent, title(), f"{error}\n{path}")
    if outcome == FOLDER:
        QMessageBox.information(parent, title(), tr("Cet ordinateur ne permet pas de sélectionner l’élément : le dossier a été ouvert.\nCherche "
                "« {0} ».").format(os.path.basename(path)))


def attach(view, path_of):
    """A right-click « Show in Explorer » on the items of a list or a tree. path_of(item) gives
    the path of an item, or None for headings."""
    view.setContextMenuPolicy(Qt.CustomContextMenu)

    def popup(point):
        item = view.itemAt(point)
        path = path_of(item) if item else None
        if path:
            menu = QMenu(view)
            menu.addAction(title(), lambda: show(path, view.window()))
            menu.exec(view.viewport().mapToGlobal(point))
            menu.deleteLater()
    view.customContextMenuRequested.connect(popup)
