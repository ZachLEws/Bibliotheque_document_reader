"""The explorer window: folders as they are on disk, in tabs and optionally in two panes, with
copy, cut, paste and drag-and-drop. Browsing a folder neither adds it to the library nor indexes
it: only the folder shown is read, and only its names, sizes and dates."""
# Path from repository root: bureau/explorer.py
import json
import os
import stat
import time
from datetime import datetime
from pathlib import Path

from . import actions, drives, filetypes, navigation, quickview, reveal, sources, transfer
from ._qt import (QAbstractItemView, QApplication, QCheckBox, QDialog, QDialogButtonBox, QDrag, QEvent, QFileDialog, QItemSelectionModel,
                  QHBoxLayout, QHeaderView, QInputDialog, QKeySequence, QLabel, QLineEdit, QListWidget,
                  QListWidgetItem, QMenu, QMessageBox, QPushButton, QShortcut, QSplitter, QStackedWidget, QStyle,
                  QStyledItemDelegate,
                  QTabBar, QTimer, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Qt)
from .config import CFG
from .fileops import COPY, MOVE
from .groups import valid_name
from .windows import bring_to_front, restore_geometry, save_geometry
from .i18n import tr
from .i18n import decimal

SETTING = "explorer"
CLOSED_KEPT = 20
CRUMBS = 5  # more folders than this are folded behind "…"
PATH, FOLDER, ORDER = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
NETWORK_CHECK = 30  # seconds: asking about an absent share keeps the window waiting
# Proposed as left out when a whole disk is added
SYSTEM_DIRECTORIES = ("windows", "program files", "program files (x86)", "programdata")


def size_text(size):
    for unit, scale in ((tr("Go"), 1e9), (tr("Mo"), 1e6), (tr("ko"), 1e3)):
        if size >= scale:
            return decimal(f"{size / scale:.1f} {unit}")
    return f"{size} {tr('o')}"


def read_folder(path, hidden=False):
    """[(name, full path, is a folder, size, mtime)], folders first. Only this folder is read.
    Raises OSError."""
    found = []
    with os.scandir(path) as entries:
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
                folder = entry.is_dir()
            except OSError:
                info, folder = None, False
            if not hidden and (entry.name.startswith(".") or info and filetypes.is_hidden(info)):
                continue
            size = info.st_size if info and not folder and not stat.S_ISLNK(info.st_mode) else 0
            found.append((entry.name, entry.path, folder, size, info.st_mtime if info else 0))
    return sorted(found, key=lambda x: (not x[2], x[0].casefold()))


class ScopeDialog(QDialog):
    """The consent to list and index a folder, with the subfolders to leave out."""
    def __init__(self, parent, path, excluded):
        super().__init__(parent)
        self.setWindowTitle(tr("Ajouter à l’analyse"))
        layout = QVBoxLayout(self)
        text = (tr("Ajouter ce dossier à l’analyse ?\n\n{0}\n\nSes fichiers et ceux de ses sous-dossiers seront "
                "listés dans la bibliothèque et indexés sur cet ordinateur. Rien n’est copié ni déplacé.").format(path))
        whole, network = navigation.parent(path) is None, drives.is_network(path)
        if whole or network:
            what = tr("un disque entier") if whole and not network else tr("un emplacement réseau")
            text += (tr("\n\nC’est {0} : l’analyse peut être très longue. Elle avance en arrière-plan, son nombre "
                    "d’éléments s’affiche sous la bibliothèque et « Annuler » l’arrête.").format(what))
        message = QLabel(text, wordWrap=True, textFormat=Qt.PlainText)
        message.setProperty("verbatim", True)
        layout.addWidget(message)
        layout.addWidget(QLabel(tr("Coche les sous-dossiers à exclure :")))
        self.folders = QListWidget()
        self.folders.setAccessibleName(tr("Sous-dossiers à exclure"))
        try:
            found = [(name, full) for name, full, folder, *_ in read_folder(path) if folder]
        except OSError:
            found = []
        known = {os.path.normcase(x) for x in excluded}
        for name, full in found:
            item = QListWidgetItem(name, self.folders)
            item.setData(PATH, full)
            left_out = os.path.normcase(sources.canonical(full)) in known \
                or whole and name.casefold() in SYSTEM_DIRECTORIES
            item.setCheckState(Qt.Checked if left_out else Qt.Unchecked)
        layout.addWidget(self.folders, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Ajouter"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        buttons.button(QDialogButtonBox.Ok).setAutoDefault(False)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, 480)

    def choices(self):
        """(folders to leave out, folders to scan again), both canonical."""
        out, kept = [], []
        for row in range(self.folders.count()):
            item = self.folders.item(row)
            (out if item.checkState() == Qt.Checked else kept).append(sources.canonical(item.data(PATH)))
        return out, kept


class Tab:
    def __init__(self, history, selected=(), text=""):
        self.history, self.selected, self.text = history, set(selected), text

    def state(self):
        return {**self.history.state(), "selected": sorted(self.selected), "filter": self.text}

    @classmethod
    def restore(cls, data):
        return cls(navigation.History.restore(data), data.get("selected", ()), data.get("filter", ""))


class Row(QTreeWidgetItem):
    """Sorted by value, folders kept first."""
    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        mine, theirs = self.data(column, ORDER), other.data(column, ORDER)
        if self.data(0, FOLDER) != other.data(0, FOLDER):
            ascending = self.treeWidget().header().sortIndicatorOrder() == Qt.AscendingOrder
            return bool(self.data(0, FOLDER)) == ascending
        return mine < theirs


class Dimmed(QStyledItemDelegate):
    """Cut files are pale, selected or not."""
    def __init__(self, parent, library):
        super().__init__(parent)
        self.library = library

    def paint(self, painter, option, index):
        painter.save()
        path = index.sibling(index.row(), 0).data(PATH)
        if path and transfer.place(path) in self.library.cut:
            painter.setOpacity(transfer.CUT_OPACITY)
        super().paint(painter, option, index)
        painter.restore()


class DropTarget:
    """A widget that files can be dropped on to put them in a folder. Mixed in before the
    widget class, which gives folder_at(point) and window_."""
    def dragEnterEvent(self, event):
        if transfer.paths_in(event.mimeData()) and self.folder_at(event.position().toPoint()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        point = event.position().toPoint()
        folder, paths = self.folder_at(point), transfer.paths_in(event.mimeData())
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if folder and paths:
            modifiers, position = event.modifiers(), self.mapToGlobal(point)
            QTimer.singleShot(0, self.window_, lambda: self.window_.drop(paths, folder, modifiers, position))


class Places(DropTarget, QListWidget):
    def __init__(self, window_):
        super().__init__()
        self.window_ = window_
        self.setAcceptDrops(True)

    def folder_at(self, point):  # a list is given the points of its viewport
        item = self.itemAt(point)
        return item.data(PATH) if item else None


class Crumb(DropTarget, QPushButton):
    """A folder of the path bar."""
    def __init__(self, window_, name, path):
        super().__init__(name)
        self.window_, self.path = window_, path
        self.setAutoDefault(False)
        self.setAcceptDrops(True)

    def folder_at(self, point):
        return self.path


class Files(QTreeWidget):
    """The content of a folder. Drags out of the window only ever copy: a move made by another
    application would leave the information about the file behind."""
    def __init__(self, pane):
        super().__init__()
        self.pane = pane
        self.setHeaderLabels([tr("Nom"), tr("Taille"), tr("Modifié"), "Type"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.AscendingOrder)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().setStretchLastSection(False)
        for column in (1, 2, 3):
            self.header().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setItemDelegate(Dimmed(self, pane.library))

    def paths(self):
        return [item.data(0, PATH) for item in self.selectedItems() if not item.isHidden()]

    def startDrag(self, supported):
        paths = self.paths()
        if paths:
            drag = QDrag(self)
            drag.setMimeData(transfer.mime_for(paths))
            transfer.drag_preview(drag, paths)
            drag.exec(Qt.CopyAction)

    def target_of(self, point):
        """The folder a drop at this point goes into."""
        item = self.itemAt(point)
        return item.data(0, PATH) if item and item.data(0, FOLDER) else self.pane.path

    def dragEnterEvent(self, event):
        if transfer.paths_in(event.mimeData()) and not self.pane.broken:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        paths = transfer.paths_in(event.mimeData())
        point = event.position().toPoint()
        folder = self.target_of(point)
        # the source is always told "copy", so that it never deletes anything itself
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if paths:
            modifiers, position = event.modifiers(), self.viewport().mapToGlobal(point)
            QTimer.singleShot(0, self, lambda: self.pane.window_.drop(paths, folder, modifiers, position))


class Tabs(QTabBar):
    """Files dragged onto a tab go into its folder."""
    def __init__(self, pane):
        super().__init__()
        self.pane = pane
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setExpanding(False)
        self.setElideMode(Qt.ElideRight)
        self.setUsesScrollButtons(True)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if transfer.paths_in(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        point = event.position().toPoint()
        at = self.tabAt(point)
        paths = transfer.paths_in(event.mimeData())
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if at >= 0 and paths:
            folder, modifiers = self.pane.tabs[at].history.path, event.modifiers()
            position = self.mapToGlobal(point)
            QTimer.singleShot(0, self, lambda: self.pane.window_.drop(paths, folder, modifiers, position))


class Pane(QWidget):
    """A set of tabs and the folder of the one shown."""
    def __init__(self, window_):
        super().__init__()
        self.window_, self.library = window_, window_.library
        self.tabs, self.closed = [], []
        self.broken, self.seen, self.filling = False, None, False
        self.checked = 0.0  # when the folder was last looked at
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.bar = Tabs(self)
        self.bar.currentChanged.connect(lambda _: self.show_tab())
        self.bar.tabCloseRequested.connect(self.close_tab)
        self.bar.tabMoved.connect(lambda a, b: self.tabs.insert(b, self.tabs.pop(a)))
        add = QPushButton("+", autoDefault=False)
        add.setToolTip(tr("Nouvel onglet (Ctrl+T)"))
        add.setAccessibleName(tr("Nouvel onglet"))
        add.clicked.connect(lambda _: self.new_tab())
        top = QHBoxLayout()
        top.addWidget(self.bar, 1)
        top.addWidget(add)
        layout.addLayout(top)

        row = QHBoxLayout()

        def button(text, name, tip, run):
            found = QPushButton(text, autoDefault=False)
            found.setAccessibleName(name)
            found.setToolTip(tip)
            found.clicked.connect(lambda _: (window_.activate(self), run()))
            row.addWidget(found)
            return found
        self.back_button = button("←", tr("Précédent"), tr("Précédent (Alt+Gauche)"), self.back)
        self.forward_button = button("→", tr("Suivant"), tr("Suivant (Alt+Droite)"), self.forward)
        self.up_button = button("↑", tr("Dossier parent"), tr("Dossier parent (Alt+Haut)"), self.up)
        self.location = QStackedWidget()
        crumbs = QWidget()
        self.crumb_row = QHBoxLayout(crumbs)
        self.crumb_row.setContentsMargins(0, 0, 0, 0)
        self.crumb_row.setSpacing(2)
        self.field = QLineEdit(placeholderText=tr("Chemin complet d’un dossier"))
        self.field.setAccessibleName(tr("Chemin du dossier"))
        self.field.returnPressed.connect(self.typed)
        self.field.installEventFilter(self)
        self.location.addWidget(crumbs)
        self.location.addWidget(self.field)
        self.location.setFixedHeight(self.field.sizeHint().height() + 6)
        row.addWidget(self.location, 1)
        button("✎", tr("Saisir un chemin"), tr("Saisir un chemin (Ctrl+L)"), self.edit_location)
        self.pin_button = button("☆", tr("Épingler ce dossier"), tr("Épingler ce dossier"), lambda: window_.toggle_pin(self.path))
        layout.addLayout(row)

        scope = QHBoxLayout()
        self.scope = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.scope.setProperty("verbatim", True)
        scope.addWidget(self.scope, 1)
        self.add_scope = QPushButton(tr("Ajouter à l’analyse…"), autoDefault=False)
        self.add_scope.clicked.connect(lambda _: window_.add_to_scope(self.path))
        scope.addWidget(self.add_scope)
        layout.addLayout(scope)

        self.filter = QLineEdit(placeholderText=tr("Filtrer les noms de ce dossier"), clearButtonEnabled=True)
        self.filter.setAccessibleName(tr("Filtrer les noms de ce dossier"))
        self.filter.textChanged.connect(self.filtered)
        layout.addWidget(self.filter)

        self.problem = QWidget()
        problem = QVBoxLayout(self.problem)
        problem.addStretch()
        self.problem_text = QLabel(wordWrap=True, textFormat=Qt.PlainText, alignment=Qt.AlignCenter)
        self.problem_text.setProperty("verbatim", True)
        problem.addWidget(self.problem_text)
        for text, run in ((tr("Réessayer"), self.reload), (tr("Aller au dossier disponible le plus proche"), self.go_nearest)):
            found = QPushButton(text, autoDefault=False)
            found.clicked.connect(lambda _, a=run: a())
            problem.addWidget(found, alignment=Qt.AlignCenter)
        problem.addStretch()
        self.files = Files(self)
        self.files.itemActivated.connect(lambda item, _: self.activate_item(item))
        self.files.itemSelectionChanged.connect(self.selection_changed)
        self.files.customContextMenuRequested.connect(self.menu)
        self.files.installEventFilter(self)
        self.body = QStackedWidget()
        self.body.addWidget(self.files)
        self.body.addWidget(self.problem)
        layout.addWidget(self.body, 1)
        self.status = QLabel(textFormat=Qt.PlainText)
        self.status.setProperty("verbatim", True)
        layout.addWidget(self.status)

        for keys, run in ((QKeySequence.Copy, self.copy), (QKeySequence.Cut, self.cut), (QKeySequence.Paste, self.paste),
                          (QKeySequence(Qt.Key_Backspace), self.back), (QKeySequence(Qt.Key_Space), self.preview),
                          (QKeySequence(Qt.Key_Escape), transfer.cancel_cut)):
            QShortcut(QKeySequence(keys), self.files, run, context=Qt.WidgetShortcut)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.FocusIn:
            self.window_.activate(self)
        if watched is self.__dict__.get("field") and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.location.setCurrentIndex(0)
            self.files.setFocus()
            return True
        return super().eventFilter(watched, event)

    # --- tabs ----------------------------------------------------------------
    @property
    def tab(self):
        return self.tabs[self.bar.currentIndex()]

    @property
    def path(self):
        return self.tab.history.path

    def new_tab(self, path=None, tab=None, show=True):
        tab = tab or Tab(navigation.History(path or (self.path if self.tabs else str(self.library.lib))))
        self.tabs.append(tab)
        self.bar.blockSignals(True)
        at = self.bar.addTab("")
        self.label_tab(at)
        if show:
            self.bar.setCurrentIndex(at)
        self.bar.blockSignals(False)
        if show:
            self.show_tab()
        return tab

    def label_tab(self, at):
        path = self.tabs[at].history.path
        name = Path(path).name or path
        self.bar.setTabText(at, name.replace("&", "&&"))
        self.bar.setTabToolTip(at, path)

    def close_tab(self, at):
        if len(self.tabs) == 1:  # a pane always shows a folder
            return
        self.closed = [*self.closed, self.tabs[at].state()][-CLOSED_KEPT:]
        self.bar.blockSignals(True)
        self.tabs.pop(at)
        self.bar.removeTab(at)
        self.bar.blockSignals(False)
        self.show_tab()

    def reopen_tab(self):
        if self.closed:
            self.new_tab(tab=Tab.restore(self.closed.pop()))

    def step_tab(self, step):
        self.bar.setCurrentIndex((self.bar.currentIndex() + step) % self.bar.count())

    def show_tab(self):
        if not self.tabs or self.bar.currentIndex() < 0:
            return
        self.filter.blockSignals(True)
        self.filter.setText(self.tab.text)
        self.filter.blockSignals(False)
        self.reload()

    # --- navigation ----------------------------------------------------------
    def navigate(self, path, select=None):
        if self.tab.history.go(path):
            self.arrived()
        else:
            self.reload()
        if select:
            self.select([select])

    def arrived(self):
        self.tab.selected, self.tab.text = set(), ""
        self.label_tab(self.bar.currentIndex())
        self.show_tab()

    def back(self):
        if self.tab.history.back():
            self.arrived()

    def forward(self):
        if self.tab.history.forward():
            self.arrived()

    def up(self):
        below = self.path
        if self.tab.history.up():
            self.arrived()
            self.select([Path(below).name])  # where we came from

    def go_nearest(self):
        found = navigation.nearest(self.path)
        if found:
            self.navigate(found)

    def edit_location(self):
        self.field.setText(self.path)
        self.location.setCurrentIndex(1)
        self.field.setFocus()
        self.field.selectAll()

    def typed(self):
        folder, select, problem = navigation.validate(self.field.text())
        if problem:
            return QMessageBox.warning(self, tr("Chemin"), problem)
        self.files.setFocus()
        self.navigate(folder, select)

    # --- content -------------------------------------------------------------
    def stamp(self):
        try:
            return os.stat(self.path).st_mtime_ns
        except OSError:
            return None

    def reload(self):
        self.location.setCurrentIndex(0)
        self.checked = time.monotonic()
        self.seen = self.stamp()
        self.filling = True
        self.files.clear()
        try:
            entries, error = read_folder(self.path, self.window_.hidden.isChecked()), None
        except (OSError, ValueError) as failure:
            entries, error = [], getattr(failure, "strerror", None) or str(failure)
        self.broken = error is not None
        style = self.style()
        icons = {True: style.standardIcon(QStyle.SP_DirIcon), False: style.standardIcon(QStyle.SP_FileIcon)}
        self.files.setSortingEnabled(False)
        base = os.path.realpath(self.path)  # once, not for every file
        for name, path, folder, size, mtime in entries:
            kind = tr("Dossier") if folder else (Path(name).suffix[1:].upper() or tr("Fichier"))
            listed = not folder and \
                transfer.key_of(self.library, os.path.join(base, name), resolved=True) in self.library.number
            item = Row([name, "" if folder else size_text(size),
                        f"{datetime.fromtimestamp(mtime):%Y-%m-%d %H:%M}" if mtime > 0 else "", kind])
            for column, value in enumerate((name.casefold(), size, mtime, kind)):
                item.setData(column, ORDER, value)
            item.setData(0, PATH, path)
            item.setData(0, FOLDER, folder)
            item.setIcon(0, icons[folder])
            item.setToolTip(0, path + (tr("\nDans la bibliothèque") if listed else ""))
            self.files.addTopLevelItem(item)
        self.files.setSortingEnabled(True)
        self.select(self.tab.selected)
        self.filling = False
        if error is not None:
            self.problem_text.setText(tr("Ce dossier est introuvable ou inaccessible :\n{0}\n\n{1}\n\nRien n’est considéré comme "
                    "supprimé. L’emplacement reste dans l’historique.").format(self.path, error))
        self.body.setCurrentIndex(1 if self.broken else 0)
        self.filtered(self.filter.text())
        self.update_controls()

    def select(self, names):
        names = {os.path.normcase(n) for n in names}
        first = None
        for row in range(self.files.topLevelItemCount()):
            item = self.files.topLevelItem(row)
            chosen = os.path.normcase(item.text(0)) in names
            item.setSelected(chosen)
            first = first or (item if chosen else None)
        if first:
            self.files.setCurrentItem(first, 0, QItemSelectionModel.NoUpdate)
            self.files.scrollToItem(first)

    def selection_changed(self):
        if not self.filling and not self.broken:
            self.tab.selected = {item.text(0) for item in self.files.selectedItems()}
            self.update_status()

    def filtered(self, text):
        self.tab.text = text
        wanted = text.casefold()
        for row in range(self.files.topLevelItemCount()):
            item = self.files.topLevelItem(row)
            item.setHidden(wanted not in item.text(0).casefold())
        self.update_status()

    def update_status(self):
        rows = [self.files.topLevelItem(n) for n in range(self.files.topLevelItemCount())]
        shown = sum(not item.isHidden() for item in rows)
        chosen = len(self.files.paths())
        self.status.setText("" if self.broken else tr("{0} élément(s)").format(shown) + (tr(" · {0} filtré(s)").format(len(rows) - shown)
                            if shown < len(rows) else "") + (tr(" · {0} sélectionné(s)").format(chosen) if chosen else ""))

    def update_controls(self):
        history = self.tab.history
        self.back_button.setEnabled(bool(history.back_stack))
        self.forward_button.setEnabled(bool(history.forward_stack))
        self.up_button.setEnabled(navigation.parent(self.path) is not None)
        pinned = self.window_.pinned(self.path)
        self.pin_button.setText("★" if pinned else "☆")
        self.pin_button.setAccessibleName(tr("Retirer des dossiers épinglés") if pinned else tr("Épingler ce dossier"))
        self.pin_button.setToolTip(self.pin_button.accessibleName())
        self.build_crumbs()
        text, addable = self.window_.scope_of(self.path)
        self.scope.setText(text)
        self.add_scope.setVisible(addable and not self.broken)

    def build_crumbs(self):
        while self.crumb_row.count():
            widget = self.crumb_row.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        steps = navigation.crumbs(self.path)
        if len(steps) > CRUMBS:
            steps = [steps[0], ("…", steps[-CRUMBS + 1][1]), *steps[-CRUMBS + 2:]]
        for name, path in steps:
            button = Crumb(self.window_, name.replace("&", "&&"), path)
            button.setProperty("verbatim", True)  # a folder name is never reworded
            button.setToolTip(path)
            button.setStyleSheet("padding: 3px 6px;")
            button.clicked.connect(lambda _, p=path: (self.window_.activate(self), self.navigate(p)))
            self.crumb_row.addWidget(button)
        self.crumb_row.addStretch()

    # --- actions -------------------------------------------------------------
    def activate_item(self, item):
        if item.data(0, FOLDER):
            self.navigate(item.data(0, PATH))
        else:
            self.window_.open_file(item.data(0, PATH))

    def copy(self):
        transfer.to_clipboard(self.files.paths())

    def cut(self):
        paths = self.files.paths()
        transfer.to_clipboard(paths, cut=True)
        if paths:
            self.status.setText(tr("{0} élément(s) coupé(s) : colle-les dans le dossier voulu.").format(len(paths)))

    def paste(self, folder=None):
        if not self.broken:
            transfer.paste(self.library, folder or self.path, self.window_)
            self.window_.refresh()

    def preview(self):
        paths = self.files.paths()
        if paths and not os.path.isdir(paths[0]):
            self.window_.preview(paths[0])

    def new_folder(self):
        name, ok = QInputDialog.getText(self, tr("Nouveau dossier"), tr("Nom :"))
        if not ok:
            return
        name = name.strip()
        if not valid_name(name):
            return QMessageBox.warning(self, tr("Nouveau dossier"), tr("« {0} » n’est pas un nom de dossier valide.").format(name))
        if problem := transfer.destination_problem(self.library, self.path):
            return QMessageBox.warning(self, tr("Nouveau dossier"), problem)
        try:
            os.mkdir(os.path.join(self.path, name))
        except OSError as error:
            return QMessageBox.warning(self, tr("Nouveau dossier"), str(error))
        if transfer.in_library(self.library, self.path):
            self.library.files_changed()
        self.reload()
        self.select([name])

    def menu(self, point):
        self.window_.activate(self)
        item = self.files.itemAt(point)
        if item and not item.isSelected():
            self.files.setCurrentItem(item)
        paths = self.files.paths()
        menu = QMenu(self)
        add = menu.addAction
        if item:
            path, folder = item.data(0, PATH), item.data(0, FOLDER)
            add(tr("Ouvrir"), lambda: self.activate_item(item))
            if folder:
                add(tr("Ouvrir dans un nouvel onglet"), lambda: self.new_tab(path))
                add(tr("Ouvrir dans l’autre volet"), lambda: self.window_.other(self).navigate(path))
                add(tr("Retirer des épinglés") if self.window_.pinned(path) else tr("Épingler"),
                    lambda: self.window_.toggle_pin(path))
            else:
                add(tr("Aperçu rapide\tEspace"), self.preview)
                if transfer.key_of(self.library, path) in self.library.number:
                    add(tr("Afficher dans la bibliothèque"), lambda: self.window_.show_in_library(path))
            menu.addSeparator()
            add(tr("Copier\tCtrl+C"), self.copy)
            add(tr("Couper\tCtrl+X"), self.cut)
        paste = add(tr("Coller ici\tCtrl+V"), lambda: self.paste())
        paste.setEnabled(bool(transfer.from_clipboard()[0]) and not self.broken)
        if item:
            menu.addSeparator()
            if self.window_.two.isChecked():
                add(tr("Copier vers l’autre volet"), lambda: self.window_.to_other(self, COPY))
                add(tr("Déplacer vers l’autre volet…"), lambda: self.window_.to_other(self, MOVE))
            add(tr("Copier vers…"), lambda: self.window_.send(paths, COPY))
            add(tr("Déplacer vers…"), lambda: self.window_.send(paths, MOVE))
            menu.addSeparator()
            add(reveal.title(), lambda: reveal.show(item.data(0, PATH), self.window_))
        menu.addSeparator()
        add(tr("Nouveau dossier…"), self.new_folder).setEnabled(not self.broken)
        add("Actualiser\tF5", self.reload)
        menu.exec(self.files.viewport().mapToGlobal(point))
        menu.deleteLater()

    # --- saved state ---------------------------------------------------------
    def state(self):
        return {"tabs": [tab.state() for tab in self.tabs], "current": self.bar.currentIndex(), "closed": self.closed}

    def restore(self, data):
        try:
            tabs = [Tab.restore(x) for x in data["tabs"]]
            current = int(data["current"])
            self.closed = [x for x in data.get("closed", []) if "path" in x][-CLOSED_KEPT:]
        except (KeyError, TypeError, ValueError, AttributeError):
            tabs, current = [], 0
        for tab in tabs:
            self.new_tab(tab=tab, show=False)
        if not self.tabs:
            self.new_tab(show=False)
        self.bar.blockSignals(True)
        self.bar.setCurrentIndex(max(0, min(current, len(self.tabs) - 1)))
        self.bar.blockSignals(False)


class Explorer(QWidget):
    def __init__(self, library):
        super().__init__(None)
        self.library = library
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Explorateur de dossiers"))
        saved = self.saved()
        self.pins = [p for p in saved.get("pins", []) if isinstance(p, str)]
        self.active = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        note = QLabel(tr("Les dossiers tels qu’ils sont sur le disque. Les filtres de la bibliothèque ne "
                      "s’appliquent pas ici, et parcourir un dossier ne l’indexe pas."), wordWrap=True)
        top.addWidget(note, 1)
        self.hidden = QCheckBox(tr("Fichiers masqués"))
        self.hidden.setChecked(bool(saved.get("hidden")))
        self.hidden.toggled.connect(lambda _: self.refresh())
        top.addWidget(self.hidden)
        self.two = QCheckBox(tr("Deux volets"))
        self.two.setChecked(bool(saved.get("two")))
        self.two.toggled.connect(self.set_two)
        top.addWidget(self.two)
        layout.addLayout(top)

        self.places = Places(self)
        self.places.setAccessibleName(tr("Dossiers épinglés et emplacements"))
        self.places.itemClicked.connect(self.go_place)
        self.places.itemActivated.connect(self.go_place)
        self.places.setContextMenuPolicy(Qt.CustomContextMenu)
        self.places.customContextMenuRequested.connect(self.place_menu)
        self.panes = [Pane(self), Pane(self)]
        split = QSplitter()
        split.setHandleWidth(8)
        split.addWidget(self.places)
        for pane in self.panes:
            split.addWidget(pane)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 1)
        split.setSizes([170, 500, 500])
        layout.addWidget(split, 1)

        states = saved.get("panes")
        for number, pane in enumerate(self.panes):
            pane.restore(states[number] if isinstance(states, list) and number < len(states) else {})
        self.fill_places()
        self.set_two(self.two.isChecked())
        self.activate(self.panes[0])

        for text, run in (("Alt+Left", lambda: self.active.back()), ("Alt+Right", lambda: self.active.forward()),
                          ("Alt+Up", lambda: self.active.up()), ("Ctrl+L", lambda: self.active.edit_location()),
                          ("F5", self.refresh), ("Ctrl+T", lambda: self.active.new_tab()),
                          ("Ctrl+W", lambda: self.active.close_tab(self.active.bar.currentIndex())),
                          ("Ctrl+Shift+T", lambda: self.active.reopen_tab()),
                          ("Ctrl+Tab", lambda: self.active.step_tab(1)),
                          ("Ctrl+Shift+Tab", lambda: self.active.step_tab(-1)),
                          ("F6", self.switch_pane)):
            QShortcut(QKeySequence(text), self, run)
        if not restore_geometry(library.settings, self, "explorer_geometry"):
            self.resize(1100, 700)
        # no folder is watched, which would hold a removable drive open: its date is looked at
        self.timer = QTimer(self, interval=2000, timeout=self.check)

    def saved(self):
        try:
            data = json.loads(self.library.settings.value(SETTING, "{}"))
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self):
        data = {"panes": [pane.state() for pane in self.panes], "two": self.two.isChecked(),
                "hidden": self.hidden.isChecked(), "pins": self.pins}
        self.library.settings.setValue(SETTING, json.dumps(data))
        save_geometry(self.library.settings, self, "explorer_geometry")

    def showEvent(self, event):
        super().showEvent(event)
        if drives.signature() != self.connected:
            self.fill_places()
        self.timer.start()
        self.refresh()

    def closeEvent(self, event):
        self.save()
        self.timer.stop()
        super().closeEvent(event)

    # --- panes ---------------------------------------------------------------
    def shown(self):
        return self.panes if self.two.isChecked() else self.panes[:1]

    def set_two(self, on):
        self.panes[1].setVisible(on)
        if on:
            self.panes[1].reload()
        else:
            self.activate(self.panes[0])
        for pane in self.shown():
            self.mark(pane)

    def activate(self, pane):
        if pane is not self.active:
            self.active = pane
            for each in self.panes:
                self.mark(each)

    def mark(self, pane):
        """With two panes, the one that shortcuts act on is framed."""
        frame = "palette(highlight)" if self.two.isChecked() and pane is self.active else "transparent"
        pane.body.setStyleSheet(f"QStackedWidget {{ border: 2px solid {frame}; }}")

    def other(self, pane):
        """The other pane, opening it if there is only one."""
        self.two.setChecked(True)
        return self.panes[1] if pane is self.panes[0] else self.panes[0]

    def switch_pane(self):
        if self.two.isChecked():
            pane = self.other(self.active)
            self.activate(pane)
            pane.files.setFocus()

    def refresh(self):
        for pane in self.shown():
            if pane.tabs:
                pane.reload()

    def check(self):
        """Reload a folder that changed, disappeared or came back."""
        if QApplication.activeModalWidget() or QApplication.mouseButtons() != Qt.NoButton:
            return
        if drives.signature() != self.connected:
            self.fill_places()
        for pane in self.shown():
            if drives.is_network(pane.path):
                if time.monotonic() - pane.checked < NETWORK_CHECK:
                    continue
                pane.checked = time.monotonic()
            if pane.stamp() != pane.seen or pane.broken and navigation.nearest(pane.path) == pane.path:
                pane.reload()

    # --- copying and moving ----------------------------------------------------
    def drop(self, paths, folder, modifiers, position):
        # dropping something where it already is does nothing
        here = os.path.normcase(os.path.abspath(folder))
        paths = [p for p in paths if os.path.normcase(os.path.abspath(p.parent)) != here or modifiers & Qt.ControlModifier]
        if not paths:  # said, so that it does not look broken
            self.active.status.setText(tr("Déjà dans ce dossier : dépose sur un autre dossier, un onglet ou l’autre volet."))
            return
        mode = transfer.drop_mode(modifiers, position, self)
        if mode:
            transfer.transfer(self.library, paths, folder, mode, self)
            self.refresh()

    def to_other(self, pane, mode):
        other = self.other(pane)
        if other.broken:
            return QMessageBox.warning(self, tr("Destination"), tr("Le dossier de l’autre volet n’est pas accessible."))
        transfer.transfer(self.library, pane.files.paths(), other.path, mode, self)
        self.refresh()

    def send(self, paths, mode):
        folder = QFileDialog.getExistingDirectory(self, tr("Déplacer vers") if mode == MOVE else tr("Copier vers"),
                                                  self.active.path)
        if folder and paths:
            transfer.transfer(self.library, paths, folder, mode, self)
            self.refresh()

    # --- files -----------------------------------------------------------------
    def document(self, path):
        """The library entry of a file, else what a preview needs to know about it."""
        key = transfer.key_of(self.library, path)
        i = self.library.number.get(key)
        if i is not None:
            return self.library.docs[i]
        path = Path(path)
        return {"key": key, "path": path, "title": path.name, "kind": filetypes.kind_of(path.name) or "other",
                "language": "", "framework": "", "tags": [], "notes": "", "mtime": 0, "source": None}

    def open_file(self, path):
        key = transfer.key_of(self.library, path)
        i = self.library.number.get(key)
        if i is not None:
            return actions.open_entry(self.library, i)
        if not filetypes.kind_of(path):  # a program or an unknown format is not launched
            return reveal.show(path, self)
        self.library.open_with_system(self.document(path))

    def preview(self, path):
        key = transfer.key_of(self.library, path)
        if key in self.library.number:
            return actions.quick_preview(self.library, key, self)
        window = quickview.QuickView(self, self.library, self.document(path))
        bring_to_front(window)
        return window

    def show_in_library(self, path):
        key = transfer.key_of(self.library, path)
        if key in self.library.number:
            self.library.show_entry(key)

    # --- places --------------------------------------------------------------
    def pinned(self, path):
        return any(os.path.normcase(p) == os.path.normcase(path) for p in self.pins)

    def toggle_pin(self, path):
        if self.pinned(path):
            self.pins = [p for p in self.pins if os.path.normcase(p) != os.path.normcase(path)]
        else:
            self.pins.append(path)
        self.save()
        self.fill_places()
        for pane in self.shown():
            pane.update_controls()

    def fill_places(self):
        """Names only: a pinned folder is not read until it is chosen."""
        self.places.clear()

        def heading(text):
            item = QListWidgetItem(text)
            item.setFlags(Qt.NoItemFlags)
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            self.places.addItem(item)

        def place(name, path):
            item = QListWidgetItem(name)
            item.setData(PATH, path)
            item.setToolTip(path)
            self.places.addItem(item)
        heading(tr("Emplacements"))
        place(tr("Bibliothèque"), str(self.library.lib))
        place(tr("Dossier personnel"), str(sources.user_folder()))
        for folder in sources.standard_folders():
            place(Path(folder).name, folder)
        heading(tr("Disques et lecteurs"))
        self.connected = drives.signature()
        for location in drives.locations():
            place(location.name, location.path)
            item = self.places.item(self.places.count() - 1)
            item.setToolTip(f"{location.path}\n{drives.NAMES[location.kind]}")
        if os.name == "nt":
            item = QListWidgetItem(tr("Emplacement réseau…"))
            item.setToolTip(tr("Saisir un chemin \\\\serveur\\partage"))
            item.setData(FOLDER, True)
            self.places.addItem(item)
        heading(tr("Épinglés"))
        for folder in self.pins:
            place(Path(folder).name or folder, folder)

    def go_place(self, item):
        if item.data(PATH):
            self.active.navigate(item.data(PATH))
        elif item.data(FOLDER):  # a network location is typed
            self.active.edit_location()
            self.active.field.setText("\\\\")

    def place_menu(self, point):
        item = self.places.itemAt(point)
        path = item.data(PATH) if item else None
        if not path:
            return
        menu = QMenu(self)
        menu.addAction(tr("Ouvrir dans un nouvel onglet"), lambda: self.active.new_tab(path))
        if self.pinned(path):
            menu.addAction(tr("Retirer des épinglés"), lambda: self.toggle_pin(path))
        menu.exec(self.places.viewport().mapToGlobal(point))
        menu.deleteLater()

    # --- what the library does with a folder -------------------------------------
    def scope_of(self, path):
        """(what the library does with this folder, True if it can be added to the analysis)."""
        library = self.library
        path = sources.canonical(path)
        if library.home:
            if sources.inside(path, str(library.lib)):
                return tr("Cet espace liste votre dossier personnel, sauf les dossiers cachés ou système."), False
            return tr("Navigation seule : ce dossier n’est ni listé ni indexé."), False
        if sources.inside(path, str(library.lib)):
            return tr("Dossier de la bibliothèque : ses fichiers sont listés."), False
        holding = [root for root in library.roots if sources.inside(path, root)]
        if holding:
            if all(library.excluded(path, root) for root in holding):
                return tr("Dossier exclu de l’analyse : ses fichiers ne sont ni listés ni indexés."), not library.project
            if sources.other_disk(path):
                return sources.OTHER_DISK, False
            return tr("Dossier analysé par la bibliothèque : ses fichiers sont listés."), False
        return tr("Navigation seule : ce dossier n’est ni ajouté à la bibliothèque ni indexé."), not library.project

    def add_to_scope(self, path):
        dialog = ScopeDialog(self, path, CFG["excluded"])
        accepted = dialog.exec() == QDialog.Accepted
        out, kept = dialog.choices() if accepted else ([], [])
        dialog.deleteLater()
        if not accepted:
            return
        library, path = self.library, sources.canonical(path)
        # an exclusion of this folder, or of one around it inside a scanned folder, is lifted
        lifted = {os.path.normcase(x) for x in [*kept, *CFG["excluded"]] if x in kept or sources.inside(path, x)}
        excluded = [x for x in CFG["excluded"] if os.path.normcase(x) not in lifted]
        excluded = list(dict.fromkeys([*excluded, *out]))
        if excluded != CFG["excluded"]:
            library.set_setting("excluded", excluded)
        if not any(sources.inside(path, root) for root in library.roots):
            # the folders already analysed stay: « documents » becomes its three folders in the list
            folders = [str(x) for x in (sources.standard_folders() if CFG["scope"] == "documents"
                                        else CFG["folders"] if CFG["scope"] == "custom" else [])]
            library.set_setting("folders", list(dict.fromkeys([*folders, path])))
            library.set_setting("scope", "custom")
        for pane in self.shown():
            pane.update_controls()
