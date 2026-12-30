# Path from repository root: tests/dispose.py
import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent


def dispose(window):
    """Close a library window and destroy it, as the app's event loop would. Windows left
    alive pile up between tests, and restyling them all crashed Qt."""
    if shiboken6.isValid(window):
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
