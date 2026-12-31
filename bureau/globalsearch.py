"""The opt-in Windows-wide shortcut and the small search box it opens over other programs.

The box searches what the library window searches: its listed entries and their index, never the
rest of the computer. What is typed is neither saved nor logged. The shortcut lasts as long as the
application runs; nothing but the choice itself is stored."""
# Path from repository root: bureau/globalsearch.py
import os

from PySide6.QtCore import QAbstractNativeEventFilter

from . import actions, filetypes, hotkey, reveal
from ._qt import (QApplication, QCheckBox, QDialog, QEvent, QHBoxLayout, QKeySequence, QKeySequenceEdit, QLabel,
                  QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSettings, QShortcut, QTimer,
                  QVBoxLayout, Qt)
from .config import keys
from .constants import ACTIONS
from .windows import bring_to_front, raise_above
from .i18n import tr

TITLE = tr("Recherche rapide")


def settings():
    """One choice for this computer account, whatever the workspace or the user of the app.
    installer/Bibliotheque.iss removes it on uninstall."""
    return QSettings("bibliotheque", "global-search")


class Messages(QAbstractNativeEventFilter):
    """WM_HOTKEY is posted to the thread of the application, not to a window."""
    def __init__(self, shortcut, pressed):
        super().__init__()
        self.shortcut, self.pressed = shortcut, pressed

    def nativeEventFilter(self, kind, message):
        if bytes(kind) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == hotkey.WM_HOTKEY and msg.wParam == self.shortcut.number:
                self.pressed()
                return True, 0
        return False, 0


class Controller:
    def __init__(self, app, store=None, api=None):
        self.app, self.store, self.box = app, store or settings(), None
        self.hotkey = hotkey.Hotkey(api)
        self.messages = Messages(self.hotkey, lambda: QTimer.singleShot(0, self.show))
        app.installNativeEventFilter(self.messages)

    def enabled(self):
        return self.store.value("enabled", False, type=bool)

    def chosen(self):
        return self.store.value("shortcut", hotkey.DEFAULT)

    def start(self):
        """At startup, only if it was turned on. Returns what went wrong, or None."""
        if not self.enabled():
            return None
        try:
            self.hotkey.register(self.chosen())
        except (OSError, ValueError) as error:
            return str(error)

    def enable(self, text):
        """Turn on, or change the shortcut. Returns what went wrong, or None. A shortcut that
        can't be had changes nothing."""
        try:
            self.hotkey.register(text)
        except (OSError, ValueError) as error:
            return str(error)
        self.store.setValue("shortcut", text)
        self.store.setValue("enabled", True)
        self.store.sync()

    def disable(self):
        self.hotkey.unregister()
        self.store.setValue("enabled", False)
        self.store.sync()

    def stop(self):
        """The application is closing: the choice is kept for next time."""
        self.hotkey.unregister()
        self.app.removeNativeEventFilter(self.messages)

    def show(self):
        window = getattr(self.app, "window", None)
        if not window:
            return
        try:
            box = self.box if self.box and self.box.isVisible() else None
        except RuntimeError:  # destroyed by Qt
            box = None
        waiting = QApplication.activeModalWidget()
        if box is None or waiting not in (None, box, box.parentWidget()):
            text = box.field.text() if box else ""
            if box:  # a dialog opened since: the box would be locked behind it
                box.close()
            if waiting and window.isMinimized():  # it is hidden with the window, and so would we be
                bring_to_front(window)
            self.box = SearchBox(self.app, waiting)
            self.box.field.setText(text)
        self.box.present()


class SearchBox(QDialog):
    """Enter opens, Ctrl+Enter previews, Escape closes.

    over: the dialog of the app that waits for an answer, if any. It locks every window but its
    own children, so the box is one of them; being modal instead would lock that dialog."""
    def __init__(self, app, over=None):
        super().__init__(over)
        if isinstance(over, QDialog):  # Qt may destroy it, and the box with it, at any later time
            over.finished.connect(self.close)
        self.app = app
        self.setWindowTitle(tr("Bibliothèque : {0}").format(TITLE.lower()))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        self.field = QLineEdit(placeholderText=tr("Chercher dans la bibliothèque…"), clearButtonEnabled=True)
        self.field.installEventFilter(self)
        layout.addWidget(self.field)
        self.results = QListWidget()
        layout.addWidget(self.results, 1)
        self.status = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch()
        layout.addLayout(row)
        self.buttons = []
        for text, action in ((tr("Ouvrir"), self.open), (tr("Aperçu"), self.preview), (reveal.title(), self.reveal)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
            self.buttons.append(button)
        self.delay = QTimer(self, singleShot=True, interval=200, timeout=self.run)
        self.field.textChanged.connect(lambda _: self.delay.start())
        self.results.itemDoubleClicked.connect(lambda _: self.open())
        self.results.currentRowChanged.connect(lambda _: self.enable_buttons())
        self.results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.results.customContextMenuRequested.connect(self.menu)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), self, self.open)
            QShortcut(QKeySequence(Qt.CTRL | key), self, self.preview)
        self.enable_buttons()

    def present(self):
        raise_above(self)
        self.field.setFocus()
        self.field.selectAll()

    def eventFilter(self, watched, event):
        """Up and down move in the results while typing."""
        if watched is self.field and event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() == Qt.Key_Up else 1
            if self.results.count():
                self.results.setCurrentRow(max(0, min(self.results.count() - 1, self.results.currentRow() + step)))
            return True
        return super().eventFilter(watched, event)

    def run(self):
        self.delay.stop()
        self.results.clear()
        library, text = self.app.window, self.field.text().strip()
        found = library.quick_search(text) if text else []
        for key, hit, needles in found:
            doc = library.docs[library.number[key]]
            kind = tr("Projet") if doc["kind"] == filetypes.PROJECT else filetypes.KINDS[doc["kind"]][0]
            detail = f"{kind} · {doc['path'].name}" + (f" · {hit[1]}" if hit else "")
            item = QListWidgetItem(f"{doc['title']}\n    {detail}", self.results)
            item.setData(Qt.UserRole, (key, hit, needles))
            item.setToolTip(os.path.abspath(doc["path"]))
        self.results.setCurrentRow(0)
        self.status.setText("" if found or not text else tr("Aucun résultat dans la bibliothèque."))
        if text and not library.indexing:
            self.status.setText((self.status.text() + tr(" Sans index, le contenu des fichiers n’est pas cherché.")).strip())
        self.enable_buttons()

    def enable_buttons(self):
        for button in self.buttons:
            button.setEnabled(self.results.currentItem() is not None)

    def selected(self):
        """(index in the library, hit, needles) of the chosen result, or None."""
        if self.delay.isActive():  # typed just before Enter: search now
            self.run()
        item = self.results.currentItem()
        if not item:
            return None
        key, hit, needles = item.data(Qt.UserRole)
        i = self.app.window.number.get(key)
        if i is None or not os.path.exists(self.app.window.docs[i]["path"]):
            self.status.setText(tr("Ce fichier n’existe plus, ou n’est plus dans la bibliothèque."))
            return None
        return i, hit, needles

    def waiting(self):
        """True if another window of the app waits for an answer."""
        return any(w is not self and w.isVisible() and w.isModal() for w in QApplication.topLevelWidgets())

    def busy(self):
        """True, and said, if a window of the app waits for an answer: what we would open
        could not be used before it is closed."""
        busy = self.waiting()
        if busy:
            self.status.setText(tr("Ferme d’abord la fenêtre qui attend une réponse dans Bibliothèque."))
        return busy

    def open(self):
        found = self.selected()
        if not found or self.busy():
            return
        self.hide()
        self.app.window.open_document(*found)
        self.close()

    def preview(self):
        found = self.selected()
        if found and not self.busy():
            actions.quick_preview(self.app.window, self.app.window.docs[found[0]]["key"], self)

    def reveal(self):
        found = self.selected()
        if found:
            reveal.show(self.app.window.docs[found[0]]["path"], self)

    def menu(self, point):
        item = self.results.itemAt(point)
        if not item:
            return
        self.results.setCurrentItem(item)
        menu = QMenu(self)
        for text, action in ((tr("Ouvrir"), self.open), (tr("Aperçu"), self.preview), (reveal.title(), self.reveal)):
            menu.addAction(text, action)
        menu.exec(self.results.viewport().mapToGlobal(point))
        menu.deleteLater()


class Choice(QDialog):
    """Turn the shortcut on, change it or turn it off."""
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(tr("Raccourci de recherche global"))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("Ouvre une petite boîte de recherche par-dessus les autres programmes, tant que Bibliothèque est "
            "ouverte (même réduite). Fermer Bibliothèque retire le raccourci jusqu’au prochain lancement.\n\n"
            "Seule cette combinaison de touches est signalée à l’application : aucune autre frappe n’est lue "
            "ni enregistrée."), wordWrap=True))
        self.on = QCheckBox(tr("Activer le raccourci"))
        self.on.setChecked(controller.enabled())
        layout.addWidget(self.on)
        self.keys = QKeySequenceEdit(QKeySequence(controller.chosen(), QKeySequence.PortableText))
        layout.addWidget(self.keys)
        self.state = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.state)
        row = QHBoxLayout()
        row.addStretch()
        layout.addLayout(row)
        for text, action in ((tr("Appliquer"), self.apply), (tr("Fermer"), self.reject)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        self.refresh()

    def refresh(self):
        active = self.controller.hotkey.text
        self.state.setText(tr("État : actif ({0}).").format(active) if active else
                           tr("État : activé, mais le raccourci n’est pas disponible.") if self.controller.enabled() else
                           tr("État : désactivé."))

    def apply(self):
        if not self.on.isChecked():
            self.controller.disable()
            return self.refresh()
        sequence = self.keys.keySequence()
        text = QKeySequence(sequence[0]).toString(QKeySequence.PortableText) if sequence.count() else ""
        used = next((name for action, (name, _) in ACTIONS.items()
                     if keys(action).toString(QKeySequence.PortableText) == text), None)
        problem = tr("{0} sert déjà dans l’application à « {1} ».").format(text, used) if used else \
            self.controller.enable(text) if text else tr("Choisis d’abord un raccourci.")
        if problem:
            QMessageBox.warning(self, self.windowTitle(), problem)
            self.on.setChecked(self.controller.enabled())
        self.refresh()
