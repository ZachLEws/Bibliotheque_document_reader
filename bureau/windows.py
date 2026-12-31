"""Independent windows: saved geometry, bringing to the front, detached preview."""
# Path from repository root: bureau/windows.py
import json
import sys

from PySide6.QtCore import QByteArray

from .config import keys
from ._qt import QDialog, QKeySequence, QShortcut, QVBoxLayout, Qt
from .i18n import tr
from .access import unless_button


def bring_to_front(window):
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
    window.show()
    window.raise_()
    window.activateWindow()


def allow_foreground():
    """Let the program about to be started put its window in front (Windows)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)


def raise_above(window):
    """Bring a window of a new program to the front, even if Windows refuses it the focus."""
    bring_to_front(window)
    if sys.platform == "win32":
        import ctypes
        place, handle = ctypes.windll.user32.SetWindowPos, ctypes.c_void_p(int(window.winId()))
        for order in (-1, -2):  # on top of everything, then an ordinary window again
            place(handle, ctypes.c_void_p(order), 0, 0, 0, 0, 0x1 | 0x2 | 0x40)  # same size and place, shown


def save_geometry(settings, window, name, key=None):
    """Remember a window's place. With a key, also one place per document."""
    geometry = window.saveGeometry()
    settings.setValue(name, geometry)
    if key:
        places = json.loads(settings.value(name + "_by_key", "{}"))
        places.pop(key, None)
        places[key] = bytes(geometry.toBase64()).decode()
        settings.setValue(name + "_by_key", json.dumps(dict(list(places.items())[-60:])))


def restore_geometry(settings, window, name, key=None, offset=0):
    """True if a saved place was applied. Qt brings back windows from a screen that is gone."""
    if key:
        place = json.loads(settings.value(name + "_by_key", "{}")).get(key)
        if place:
            return window.restoreGeometry(QByteArray.fromBase64(place.encode()))
    saved = settings.value(name)
    if saved and window.restoreGeometry(saved):
        if offset:  # do not hide the window already open
            window.move(window.x() + 30 * offset, window.y() + 30 * offset)
        return True
    return False


class PreviewWindow(QDialog):
    """Holds the preview panel while it is detached from the library."""
    def __init__(self, library):
        super().__init__(None)
        self.library = library
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Aperçu"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if not restore_geometry(library.settings, self, "preview_geometry"):
            self.resize(520, 800)
        QShortcut(keys("close"), self, self.reject)
        QShortcut(QKeySequence(Qt.Key_Space), self, unless_button(self.quick_preview))

    def quick_preview(self):
        from . import actions  # actions imports this module
        actions.quick_preview(self.library, self.library.preview_key, self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.library.previewed = None  # redraw the pages at the new width
        self.library.preview_delay.start()

    def done(self, result):
        if self.isVisible():
            save_geometry(self.library.settings, self, "preview_geometry")
            self.library.attach_preview()
        super().done(result)