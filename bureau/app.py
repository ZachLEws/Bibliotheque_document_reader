"""Main application window and process startup."""
# Path from repository root: bureau/app.py
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz, process
from ._qt import (
    QAbstractItemView, QApplication, QCheckBox, QColor, QColorDialog, QComboBox, QDesktopServices, QDialog,
    QDialogButtonBox, QFile, QFileDialog, QFontDatabase, QFormLayout, QGridLayout, QHBoxLayout, QIcon,
    QInputDialog, QItemSelectionModel, QKeySequence, QKeySequenceEdit, QLabel, QPageLayout, QLineEdit, QListView, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPalette, QPdfDocument, QPdfView, QPixmap, QPlainTextEdit, QPoint, QPointF,
    QProgressBar, QPushButton, QScrollArea, QSettings, QShortcut, QSize, QSlider, QSpinBox, QSplitter,
    QStandardItem, QStandardItemModel, QTabWidget, QTimer, QTreeWidget, QTreeWidgetItem, QUrl, QVBoxLayout, QWidget, Qt,
)
from .constants import ACTIONS, BUILTIN, BUTTONS, CMD, COLORS, DOC, HEADER, LEVEL, LEVELS, SETTINGS, SUBJECT_COLORS
from .paths import cache_path, create_default_library, find_root, ligatures, nfc, norm, resource_path
from .config import BASE_LOOK, CFG, DEFAULTS, FOLDERS, build_stylesheet, contrast, default_label, keys, label, level_color, load_settings, order, scheme, scheme_names, shortcut_problem, style_font, subject_color, SEP, chain
from .indexing import (IMAGES, OCR_READY, TEXT_LIMIT, file_text, has_text, index_job, matching_regions, project_text,
                       pymupdf, searchable, tesseract_status, work)
from .models import Delegate, FlowLayout, read_backup
from .viewer import Viewer
from .bookmarks import Bookmarks
from .windows import PreviewWindow, allow_foreground, bring_to_front, raise_above
from . import drives, search, similar
from .planner import Planner
from .agenda import merge_week, print_schedule
from .categories import PALETTES, CategoryTree, palette_colors, tree_html
from . import workspaces
from .dialogs import ImportDialog, NewFileDialog
from .printing import page_image, print_files, progress
from .filters import FilterBar, clean_mark, clean_view, doc_marks, marks, marks_title
from .view import View
from . import actions, appearance, batch_dialog, cards, cleanup_dialog, duplicates, exports, feedback, filetypes, globalsearch, groups, guide, health_dialog, hotkey, lifecycle, modes, programmer, project_dialog, quickview, reading, rename, rename_dialog, reveal, route_dialogs, selftest, shell, sources, trackers, tutorial, watching
from . import explorer, fileops, transfer
from . import access, i18n
from .i18n import school_year, tr
from .i18n import decimal
from .access import announce, tab_order

ZIP_LIMIT = 2 * 1024 ** 3  # total size of a shared ZIP once unpacked


def tell(parent, title, text, problems):
    """A message that names every file with a problem: past ten, the rest are in the details."""
    if len(problems) <= 10:
        return QMessageBox.information(parent, title, "\n".join([text, *problems]))
    more = tr("… et {0} autre(s) : voir les détails.").format(len(problems) - 10)
    box = QMessageBox(QMessageBox.Information, title, "\n".join([text, *problems[:10], more]), parent=parent)
    box.setDetailedText("\n".join(problems))
    box.exec()


def language_row():
    """The interface language. Named in both languages, to be found from either."""
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    choice, note = QComboBox(), QLabel(wordWrap=True)
    choice.setObjectName("language")
    for text, value in (("Automatique / Automatic", ""), ("Français", "fr"), ("English", "en")):
        choice.addItem(text, value)
    choice.setCurrentIndex(choice.findData(i18n.saved_choice()))
    label_ = QLabel("Langue / Language :")
    label_.setBuddy(choice)

    def chosen(_):
        i18n.save_choice(choice.currentData())
        note.setText("Au prochain démarrage. / At the next start.")
        announce(choice, note.text())
    choice.activated.connect(chosen)
    line.addWidget(label_)
    line.addWidget(choice)
    line.addWidget(note, 1)
    return row


class Library(QWidget):
    def __init__(self, root):
        super().__init__()
        # a closed window is destroyed: after a switch of user or workspace, the old ones
        # would stay alive with all their widgets, and restyling them crashed Qt
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.start_folder = root
        if not (root / "index.json").exists():
            root = root / "ressources"
        self.root = root
        workspaces.apply_taxonomy()
        self.home = workspaces.is_home()  # the files are the user's folder; root only holds our data
        self.project = workspaces.PROJECT  # a temporary window over one project folder
        self.project_windows = {}  # path: (process, when it was started)
        self.explorer_window, self.transferring = None, False
        self.cut = transfer.cut_places()  # shown grey
        self.lib = lib = Path(os.path.realpath(self.project["folder"] if self.project else Path.home())) if self.home else \
            next(p for p in root.iterdir() if nfc(p.name) == nfc("bibliothèque"))
        self.home_found, self.home_folders, self.home_scan, self.home_ready = {}, set(), None, False
        self.home_within = {}  # files inside projects: only searching shows them
        self.home_errors = []
        self.level_folders = {}  # group: folder
        self.cache = self.project["data"] / "cache" if self.project else cache_path(root)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.settings = workspaces.store_for()  # kept: closing saves into the user and space being left
        self.settings.setValue("root", str(root.resolve()))
        # the index of a whole user folder is large: it is only built once you agree
        # a folder that is not a project can be huge: it is asked about too, above a few files
        self.ask_above = 300 if self.project and self.project.get("plain") else 0
        self.indexing = not self.home or bool(self.project and not self.project.get("plain")) \
            or self.settings.value("index_consent", "") == "always"
        self.favs = set(json.loads(self.settings.value("favs", "[]")))
        self.recent = json.loads(self.settings.value("recent", "[]"))
        self.opened = set(json.loads(self.settings.value("opened", "[]")))
        load_settings(self.settings)
        appearance.load(self.settings)
        modes.load()
        self.size_px = CFG["size"]
        self.announced = None  # the number of results last said aloud
        self.docs, self.words, self.pixmaps, self.queue, self.running, self.hits = [], {}, {}, {}, {}, {}
        self.lists = json.loads(self.settings.value("lists", "{}"))
        self.copies = json.loads(self.settings.value("copies", "{}"))
        self.temp, self.filter_key, self.picked, self.terms = set(), None, set(), set()
        self.opens = json.loads(self.settings.value("opens", "{}"))
        self.planner = json.loads(self.settings.value("planner", "{}"))
        self.agenda = json.loads(self.settings.value("agenda", "{}"))
        self.planner_window = None
        self.views = json.loads(self.settings.value("views", "{}"))
        self.ocr_checked, self.shown_ids = {}, []
        self.ocr_status = tesseract_status()  # Tesseract installed later is seen at the next start
        self.synonyms, self.similarity = search.Synonyms(root), None
        self.bookmarks, self.viewers, self.preview_window = Bookmarks(root), {}, None
        self.readers = {}  # reading views, one per document
        self.tracked = trackers.Store(root)
        self.unreadable = set()
        self.programmer = programmer.active()
        self.changes, self.languages = {}, {}  # of projects, in the Programmer workspace
        # entries outside the library folder, filled by a background scan
        self.external, self.offline, self.roots, self.source_scan = {}, set(), [], None
        self.last_scan, self.auto_sources = None, True
        # changes reported by the filesystem, and the reading of what changed
        self.notifications, self.refreshing, self.generation = watching.Watcher(), None, 0
        self.lib_found, self.lib_folders = None, set()
        # the Programmer workspace also lists the projects of the whole user folder, where they are
        self.discovers = self.programmer and not self.home and not self.project
        self.discovered, self.project_scan = {}, None
        if self.discovers:  # the last search, shown at once
            self.discovered = {key: tuple(values) for key, values in
                               json.loads(self.settings.value("found_projects", "{}")).items() if os.path.isdir(key)}
            self.external = dict(self.discovered)
        self.archived = lifecycle.archived(root)
        self.open_database()

        self.search = QLineEdit(placeholderText=tr("Chercher un titre, un mot, une matière…"), clearButtonEnabled=True)
        self.search.setToolTip(
            tr("\"fractions équivalentes\" : expression exacte\n-corrigé : exclure un mot\n"
            "addition OU somme : l’un ou l’autre\nmatiere:math   tag:dys   groupe:secondaire\n"
            "page:3 : chercher à la page 3\npage:énergie : dans le texte des pages seulement"))
        self.search.setMinimumHeight(34)
        self.search.setAccessibleName(tr("Recherche dans la bibliothèque"))
        self.filters = FilterBar(self)
        self.year, self.cycle = self.filters.year, self.filters.cycle
        if workspaces.is_teacher():
            for n in range(1, 7):
                self.year.addItem(school_year(n), str(n))
            for value in ("préscolaire", "petite_enfance", "autres"):
                self.year.addItem(label(value), value)
            for text, value in ((tr("Primaire"), "primaire"), (tr("Secondaire"), "secondaire")):
                self.cycle.addItem(text, value)
        else:
            workspaces.fill_year_filter(self.year)
        workspaces.add_missing_groups(self.year)

        self.view = View()
        self.view.setObjectName("covers")
        self.view.setAccessibleName(tr("Documents"))
        self.scheme_name = "Clair"
        self.view.setViewMode(QListView.IconMode)
        self.view.setMovement(QListView.Static)
        self.view.setDragDropMode(QAbstractItemView.DragOnly)  # after setMovement, which disables dragging
        self.view.setResizeMode(QListView.Adjust)
        self.view.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.view.setMouseTracking(True)
        self.view.setEditTriggers(QListView.NoEditTriggers)
        self.view.setItemDelegate(Delegate(self))
        self.view.setSelectionMode(QListView.ExtendedSelection)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.menu)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self.search, 1)
        self.students = QSpinBox(minimum=1, maximum=99, value=CFG["students"])
        self.students.setMinimumHeight(34)
        self.students.setToolTip(tr("Nombre d’élèves, utilisé pour le nombre de copies à l’impression"))
        self.students.valueChanged.connect(lambda v: self.set_setting("students", v))
        students_label = QLabel(tr("Élèves :"))
        students_label.setBuddy(self.students)
        bar.addWidget(students_label)
        bar.addWidget(self.students)
        self.tutorial, self.tutorial_frame = None, None
        self.help_button = QPushButton(tr("&Aide"), autoDefault=False)
        self.help_button.setMinimumHeight(34)
        help_menu = QMenu(self.help_button)
        help_menu.addAction(tr("Revoir le tutoriel"), lambda: tutorial.show(self))
        help_menu.addAction(tr("Vérifier la santé de la bibliothèque…"), lambda: health_dialog.show(self))
        help_menu.addAction(tr("Nettoyer les téléchargements…"), lambda: cleanup_dialog.show(self))
        help_menu.addAction(tr("Formats et outils facultatifs…"), lambda: guide.show(self))
        help_menu.addAction(tr("Signaler un problème ou donner un avis…"), lambda: feedback.show(self))
        self.help_button.setMenu(help_menu)
        self.help_button.setVisible(not self.project)
        bar.addWidget(self.help_button)
        self.sort = QComboBox()
        self.sort.setAccessibleName(tr("Trier par"))
        for text, value in ((tr("Trier : titre"), "title"), (tr("Trier : date d’ajout"), "added"), (tr("Trier : plus ouverts"), "opens")):
            self.sort.addItem(text, value)
        self.sort.setCurrentIndex(max(0, self.sort.findData(CFG["sort"])))
        filters = FlowLayout()
        self.space = QComboBox()
        self.space.setAccessibleName(tr("Espace de travail"))
        self.space.setObjectName("workspaces")
        for key, info in workspaces.all_spaces().items():
            if info["on"]:
                self.space.addItem(workspaces.shown_name(key, info["name"]), key)
        self.space.addItem(tr("Gérer les espaces…"), "")
        self.space.setCurrentIndex(max(0, self.space.findData(workspaces.current())))
        self.space.activated.connect(lambda _: QTimer.singleShot(0, self, self.choose_space))
        filters.addWidget(self.space)
        self.user = QComboBox()
        self.user.setAccessibleName(tr("Utilisateur"))
        self.user.setObjectName("workspaces")  # same look, and names are never reworded
        self.user.setToolTip(tr("Utilisateur : chacun a sa bibliothèque, ses groupes, ses favoris et ses listes"))
        for name in workspaces.users():
            self.user.addItem(name, name)
        self.user.addItem(tr("Ajouter un utilisateur…"), "")
        self.user.setCurrentIndex(self.user.findData(workspaces.current_user()))
        self.user.activated.connect(lambda _: QTimer.singleShot(0, self, self.choose_user))
        filters.addWidget(self.user)
        if self.project:  # one folder only: nothing to switch to
            self.space.hide()
            self.user.hide()
            self.setWindowTitle(f"{tr('Dossier') if self.project.get('plain') else tr('Projet')} : {self.lib.name}")
            code = QPushButton(tr("Ouvrir dans VS Code"), autoDefault=False)
            code.setObjectName("primary")
            code.clicked.connect(lambda _: self.open_in_vscode(self.lib))
            filters.addWidget(code)
            self.code_button = code
        filters.addWidget(self.year)
        if workspaces.is_teacher():
            filters.addWidget(self.cycle)
        self.sort.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        filters.addWidget(self.sort)
        filters.addWidget(self.filters.views)
        filters.addWidget(self.filters.print_button)
        self.tracked_button = QPushButton(tr("Suivi"), autoDefault=False)
        self.tracked_button.setObjectName("pill")
        self.tracked_button.clicked.connect(lambda _: (trackers.overview(self), trackers.badge(self, self.tracked_button)))
        filters.addWidget(self.tracked_button)
        todo_button = QPushButton("TODO", autoDefault=False)
        todo_button.setObjectName("pill")
        todo_button.setToolTip(tr("Les commentaires TODO et FIXME de ")
                               + (tr("ce projet") if self.project else tr("tous les projets")))
        todo_button.clicked.connect(lambda _: project_dialog.show_todos(self))
        # also in the window of one project, but not in that of a plain folder
        todo_button.setVisible(self.programmer or bool(self.project and not self.project.get("plain")))
        filters.addWidget(todo_button)
        self.todo_button = todo_button
        explore_button = QPushButton(tr("Explorateur"), autoDefault=False)
        explore_button.setObjectName("pill")
        explore_button.setToolTip(tr("Parcourir les dossiers, copier et déplacer des fichiers"))
        explore_button.clicked.connect(lambda _: self.browse())
        explore_button.setVisible(not self.project)
        filters.addWidget(explore_button)
        self.explore_button = explore_button
        self.archive_button = QPushButton(tr("Archivés"), checkable=True)
        self.archive_button.toggled.connect(lambda _: self.refresh())
        tools_button, history_button = QPushButton(tr("Outils PDF")), QPushButton(tr("Corbeille"))
        tools_button.clicked.connect(lambda _: self.pdf_tools())
        history_button.clicked.connect(lambda _: lifecycle.history(self))
        self.tools_button, self.history_button = tools_button, history_button
        for button in (self.archive_button, tools_button, history_button):
            button.setObjectName("pill")
            button.setAutoDefault(False)
            filters.addWidget(button)
        self.sort.currentIndexChanged.connect(self.refresh)
        self.sort.currentIndexChanged.connect(lambda: self.set_setting("sort", self.sort.currentData()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addLayout(bar)
        layout.addLayout(filters)
        layout.addLayout(self.filters.legend)
        layout.addLayout(self.filters.chips)
        self.tools = tools = FlowLayout()
        self.controls = {}
        for key, action in (("panel", self.toggle_panel), ("clear", self.clear), ("expand", lambda: self.expand(True)),
                            ("collapse", lambda: self.expand(False)), ("print", self.print_selection),
                            ("export", self.export), ("plist", self.choose_list), ("planner", self.show_planner),
                            ("importzip", self.import_zip), ("backup", self.backup), ("addpdf", self.add_pdfs),
                            ("newfile", self.new_file),
                            ("newgroup", self.new_group),
                            ("restore", self.restore),
                            ("dark", self.toggle_dark), ("settings", self.open_settings)):
            self.controls[key] = button = QPushButton(BUTTONS[key], self)
            button.clicked.connect(lambda _, a=action: a())
        sizer = QWidget()
        row = QHBoxLayout(sizer)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(6)
        slider = QSlider(Qt.Horizontal, minimum=100, maximum=300, value=self.size_px)
        slider.setFixedWidth(140)
        slider.setAccessibleName(tr("Taille des vignettes"))
        slider.valueChanged.connect(lambda v: self.set_setting("size", v))
        self.slider = slider
        row.addWidget(QLabel(tr("Taille")))
        row.addWidget(slider)
        self.controls["size"] = sizer
        self.teacher_buttons = []
        for text, options in ((tr("Imprimer le corrigé"), {"content": "answers"}),
                              (tr("Imprimer les exercices"), {"content": "exercises"}),
                              (tr("Imprimer en livret"), {"layout": "book"})):
            button = QPushButton(text, self, autoDefault=False)
            button.clicked.connect(lambda _, o=options: self.print_selection(**o))
            self.teacher_buttons.append(button)
        self.all_button = QPushButton(tr("Afficher toutes les fonctions"), self, autoDefault=False)
        self.all_button.setToolTip(tr("Passer au mode avancé. Aussi dans Paramètres › Interface."))
        self.all_button.clicked.connect(lambda _: self.set_mode("advanced"))
        self.build_toolbar()
        self.bar = QProgressBar(format=tr("Indexation : %v / %m"))
        self.bar.setAccessibleName(tr("Indexation"))
        self.bar.hide()
        layout.addWidget(self.bar)
        self.source_row = QWidget()
        source_layout = QHBoxLayout(self.source_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        self.source_label = QLabel(textFormat=Qt.PlainText)
        self.source_button = QPushButton(autoDefault=False)
        self.source_button.clicked.connect(lambda _: self.toggle_source_scan())
        source_layout.addWidget(self.source_label, 1)
        source_layout.addWidget(self.source_button)
        if self.home and not self.project:
            for text, action in ((tr("Indexer…"), self.build_index), (tr("Supprimer l’index…"), self.delete_index)):
                button = QPushButton(text, autoDefault=False)
                button.clicked.connect(lambda _, a=action: a())
                source_layout.addWidget(button)
        self.source_row.hide()
        layout.addWidget(self.source_row)
        self.watch_label = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.watch_label.hide()
        layout.addWidget(self.watch_label)
        self.source_timer = QTimer(self, interval=200, timeout=self.poll_sources)
        self.home_timer = QTimer(self, interval=200, timeout=self.poll_home)
        self.project_timer = QTimer(self, interval=200, timeout=self.poll_projects)
        self.empty = QLabel(alignment=Qt.AlignCenter, wordWrap=True)
        self.empty.setStyleSheet("padding: 24px;")
        style_font(self.empty, "heading")
        layout.addWidget(self.empty)
        self.panel = QWidget(minimumWidth=280)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        self.detach_button = QPushButton(tr("Détacher ↗"), autoDefault=False)
        self.detach_button.clicked.connect(lambda _: self.attach_preview() if self.preview_window else self.detach_preview())
        panel_layout.addWidget(self.detach_button, alignment=Qt.AlignRight)
        self.panel_scroll = QScrollArea(widgetResizable=True)
        panel_layout.addWidget(self.panel_scroll)
        self.panel.setVisible(self.settings.value("panel", "0") == "1")
        self.previewed, self.preview_key = None, None
        self.preview_delay = QTimer(self, singleShot=True, interval=150, timeout=self.show_preview)
        split = self.main_split = QSplitter()
        split.setHandleWidth(8)
        split.addWidget(self.view)
        split.addWidget(self.panel)
        split.setStretchFactor(0, 1)
        layout.addWidget(split, 1)
        layout.addLayout(tools)
        self.setAcceptDrops(True)
        self.search.setAcceptDrops(False)
        self.sync_watches()  # before the first reading, so that no change falls in between
        if self.home:
            self.start_home_scan()
        self.delay = QTimer(self, singleShot=True, interval=200, timeout=self.refresh)
        self.search.textChanged.connect(lambda: self.delay.start())
        self.scan()
        if rename.pending(self.root):
            QTimer.singleShot(0, self, lambda: rename_dialog.recover(self))
        if (self.root / transfer.JOURNAL).exists():
            QTimer.singleShot(0, self, lambda: transfer.recover(self))
        if CFG["restore_search"]:
            saved = self.settings.value("filters", "")
            if saved:
                state = json.loads(saved)
            else:  # single choices saved by the previous version
                state = {plural: [self.settings.value(name)] for name, plural in
                         (("year", "years"), ("cycle", "cycles"), ("subject", "subjects")) if self.settings.value(name)}
            self.filters.set_state(state)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.escape)
        QApplication.clipboard().dataChanged.connect(self.cut_changed)
        self.quick = None  # the quick preview window
        self.editors = []  # windows of the files being edited
        self.comparisons = []  # text files shown side by side
        QShortcut(QKeySequence(Qt.Key_Space), self.view, self.space_pressed, context=Qt.WidgetShortcut)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), self.view, lambda: self.open(self.view.currentIndex()), context=Qt.WidgetShortcut)
        for key, run in ((QKeySequence.Copy, self.copy_files), (QKeySequence.Cut, lambda: self.copy_files(cut=True)),
                         (QKeySequence.Paste, self.paste_files)):
            QShortcut(QKeySequence(key), self.view, run, context=Qt.WidgetShortcut)
        self.search.returnPressed.connect(self.focus_first)
        if not BASE_LOOK:
            BASE_LOOK.extend([QApplication.palette(), QApplication.style().name(), QApplication.font()])
        self.light, self.light_style, self.font_base = BASE_LOOK
        self.system_dark = self.light.color(QPalette.Window).lightness() < 128
        self.apply_theme()
        self.apply_text()
        self.shortcuts = {}
        for action, run in (("search", lambda: (self.search.setFocus(), self.search.selectAll())), ("print", self.print_selection),
                            ("settings", self.open_settings), ("panel", self.toggle_panel), ("clear", self.clear),
                            ("expand", lambda: self.expand(True)), ("collapse", lambda: self.expand(False)),
                            ("export", self.export), ("dark", self.toggle_dark)):
            self.shortcuts[action] = QShortcut(keys(action), self, lambda run=run: run())
        self.thumbs = QTimer(self, interval=50, timeout=self.render)
        self.collector = QTimer(self, interval=500, timeout=self.collect)
        self.collector.start()
        self.watcher = QTimer(self, interval=5000, timeout=self.check_folder)
        self.watcher.start()
        self.watch_timer = QTimer(self, interval=200, timeout=self.pump_watch)
        self.watch_timer.start()
        self.start_source_scan()
        if self.discovers:
            self.start_project_scan()
        if CFG["restore_search"]:
            self.search.setText(self.settings.value("query", ""))
        self.refresh()
        if CFG["sections"] != "restore":
            self.expand(CFG["sections"] == "open")
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self.apply_theme_auto)
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        self.redetach = self.settings.value("panel_detached", "0") == "1" and not self.panel.isHidden()
        self.apply_mode()
        tab_order(self)

    def set_mode(self, mode, features=None):
        modes.save(mode, features)
        self.apply_mode()

    def apply_mode(self):
        """Show what the interface mode asks for. Nothing recorded is changed or removed."""
        self.build_toolbar()
        self.filters.views.setVisible(modes.visible("search"))
        organize = modes.visible("organize")
        if not organize:
            self.archive_button.setChecked(False)
        self.archive_button.setVisible(organize)
        self.history_button.setVisible(organize)
        self.tools_button.setVisible(modes.visible("projects") or modes.teaching())
        if self.project:
            self.code_button.setVisible(modes.visible("projects"))
        trackers.badge(self, self.tracked_button)
        self.shortcuts["export"].setEnabled(modes.visible("output"))
        self.filters.rebuild()
        windows = modes.visible("windows")
        self.detach_button.setVisible(windows)
        if not windows and self.preview_window:
            self.settings.setValue("panel_detached", "1")
            self.redetach = True
            self.preview_window.close()
        elif windows and self.redetach:
            self.redetach = False
            QTimer.singleShot(0, self, self.detach_preview)
        if self.planner_window:
            if modes.visible("planner"):
                self.planner_window.apply_mode()
            else:
                self.planner_window.close()
        for viewer in self.viewers.values():
            viewer.apply_mode()
        if not modes.visible("windows"):
            for window in list(self.comparisons):
                window.done(0)
        self.previewed = None
        self.preview_delay.start()
        self.redraw()
        if self.tutorial:
            self.tutorial.refresh()

    def add_words(self, i, text):
        for w in text.split():
            self.words.setdefault(w, set()).add(i)

    def open_database(self):
        self.db = sqlite3.connect(self.cache / "library.db")
        # closed with the window, not in closeEvent: that can run again before the window is gone
        self.destroyed.connect(lambda *_, db=self.db: db.close())
        if self.db.execute("PRAGMA user_version").fetchone()[0] != 2:  # one-time re-index
            self.db.executescript("DROP TABLE IF EXISTS vocab; DROP TABLE IF EXISTS pages;"
                                  "DROP TABLE IF EXISTS files; PRAGMA user_version = 2;")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS ocr(name TEXT, hash TEXT, page INTEGER, body TEXT);
          CREATE TABLE IF NOT EXISTS regions(name TEXT PRIMARY KEY, words TEXT);
          CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY, mtime INTEGER, first INTEGER, last INTEGER);
          CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(name UNINDEXED, page UNINDEXED, body,
            tokenize='unicode61 remove_diacritics 2');
          CREATE VIRTUAL TABLE IF NOT EXISTS vocab USING fts5vocab(pages, 'row');
          CREATE TABLE IF NOT EXISTS gone(name TEXT PRIMARY KEY, mtime INTEGER, hash TEXT);""")
        columns = [r[1] for r in self.db.execute("PRAGMA table_info(files)")]
        for column in ("hash TEXT", "failed INTEGER DEFAULT 0"):
            if column.split()[0] not in columns:
                self.db.execute("ALTER TABLE files ADD COLUMN " + column)
        if not self.db.execute("PRAGMA application_id").fetchone()[0]:  # once: numbers are now read
            self.db.execute("UPDATE files SET mtime=0, hash='' WHERE name LIKE '%.xlsx' OR name LIKE '%.xlsm'")
            self.db.execute("PRAGMA application_id = 1")
            self.db.commit()
        self.pool, self.painter_pool = ProcessPoolExecutor(2), ProcessPoolExecutor(2)
        # conversions are slow: their own worker, so they do not delay the other covers
        self.office, self.office_pool = cards.find_office(), None
        self.project_cards, self.no_picture = {}, set()
        self.jobs, self.tries, self.total = {}, {}, 0
        self.retry, self.reported = {}, set()
        self.saved = time.monotonic()

    def signature(self, cached=False):
        """What is listed now. cached: the library folder is not walked again; what was
        reported about it since the last walk has already been put into the lists."""
        if self.home:  # listed in the background: walking the whole user folder takes seconds
            folders, found = set(self.home_folders), {**self.home_within, **self.home_found}
        elif cached and self.lib_found is not None:
            folders, found = set(self.lib_folders), dict(self.lib_found)
        else:
            folders = set()
            found = filetypes.scan(self.lib, self.skipped_entry, folders=folders)
            self.lib_found, self.lib_folders = dict(found), set(folders)
        found.update((key, values[:4]) for key, values in self.external.items())
        if self.programmer:
            for key, (mtime, size, added, kind) in list(found.items()):
                if kind == filetypes.PROJECT:
                    found[key] = programmer.stamp(self.lib / key, mtime), size, added, kind
        # None is never a file name; the folders make a new empty group folder count as a change
        found[None] = (self.root / "index.json").stat().st_mtime_ns, tuple(sorted(folders))
        return found

    # --- the whole user folder ------------------------------------------------
    def start_home_scan(self):
        if self.home_scan:
            self.home_scan.cancel()
        self.generation += 1
        self.home_scan = sources.HomeScan(self.lib, [self.root]).start()
        self.source_row.setVisible(True)
        self.source_button.setText(tr("Annuler"))
        if not self.home_ready:
            self.source_label.setText(tr("Analyse du dossier…"))
        self.source_timer.stop()
        self.home_timer.start()

    def poll_home(self):
        scan = self.home_scan
        if scan.running:
            if not self.home_ready:
                self.source_label.setText(tr("Analyse du dossier… {0} élément(s)").format(scan.count))
            return
        self.home_timer.stop()
        self.home_scan = None
        self.source_button.setText(tr("Actualiser"))
        if scan.cancelled.is_set() or scan.failed:  # a partial list would look like deleted files
            return self.source_label.setText(tr("Analyse annulée") if not scan.failed else tr("Dossier illisible"))
        first, self.home_ready = not self.home_ready, True
        self.home_errors = scan.errors
        changed = first or (scan.found, scan.folders, scan.within) != (self.home_found, self.home_folders, self.home_within)
        self.home_found, self.home_folders, self.home_within = scan.found, scan.folders, scan.within
        self.offline = {nfc(key) for key in scan.offline}
        text = tr("{0} : {1} élément(s), {2} dossier(s)").format(self.lib, len(scan.found), len(scan.folders))
        if scan.within:
            text += tr(" · {0} fichier(s) dans les projets (visibles par la recherche)").format(len(scan.within))
        if scan.errors:
            text += tr(" · {0} illisible(s) (survoler pour le détail)").format(len(scan.errors))
        self.source_label.setText(text)
        self.source_label.setToolTip("\n".join(f"{path} : {error}" for path, error in scan.errors[:20]))
        if changed:
            self.scan()
            self.redraw()
        if first and not self.indexing:
            QTimer.singleShot(0, self, self.ask_indexing)

    # --- the projects of the user folder (Programmer workspace) ------------------
    def start_project_scan(self):
        if self.project_scan:
            self.project_scan.cancel()
        skip = [self.root, *workspaces.other_roots()]
        self.generation += 1
        self.project_scan = sources.ProjectScan(sources.user_folder(), skip).start()
        self.project_row(tr("Recherche des projets…"), tr("Annuler"))
        self.project_timer.start()

    def project_row(self, text, button):
        if not self.roots:  # else the row is about the scanned folders
            self.source_row.show()
            self.source_label.setText(text)
            self.source_button.setText(button)

    def poll_projects(self):
        scan = self.project_scan
        if scan.running:
            return self.project_row(tr("Recherche des projets… {0} élément(s)").format(scan.count), tr("Annuler"))
        self.project_timer.stop()
        self.project_scan = None
        if scan.cancelled.is_set() or scan.failed:  # keep what the last search found
            return self.project_row(tr("Recherche des projets interrompue"), tr("Actualiser"))
        self.project_row(tr("{0} projet(s) trouvé(s) dans {1}").format(len(scan.found), scan.home), tr("Actualiser"))
        if not self.roots:
            self.source_label.setToolTip("\n".join(f"{path} : {error}" for path, error in scan.errors[:20]))
        if scan.found != self.discovered:
            # what an earlier search found leaves, unless a scanned folder lists it too
            others = {key: values for key, values in self.external.items()
                      if key not in self.discovered or values[4] in self.roots}
            self.discovered = scan.found
            self.settings.setValue("found_projects", json.dumps(scan.found))
            self.external = {**scan.found, **others}
            self.scan()
            self.redraw()

    # --- the text index ---------------------------------------------------------
    def index_size(self):
        files = (self.cache / name for name in ("library.db", "library.db-wal"))
        return sum(x.stat().st_size for x in files if x.exists())

    def index_estimate(self, everything=False):
        """(number of files to read, rough size of their index in bytes)."""
        known = {} if everything else dict(self.db.execute("SELECT name, mtime FROM files"))
        count = size = 0
        for d in self.docs:
            if not self.readable(d) or known.get(d["key"]) == d["mtime"]:
                continue
            count += 1
            if d["kind"] == filetypes.PDF:
                size += 30_000  # a PDF's size says little about its text
            elif d["kind"] == "image":
                size += 3_000  # nor does an image's
            else:
                size += int(min(self.seen[d["name_"]][1], TEXT_LIMIT) * 1.6)
        return count, size

    def readable(self, d):
        """Files whose text can be indexed. The user folder and the Programmer workspace also get their
        other texts, and the latter the README and manifests of projects."""
        if d["key"] in self.offline:  # reading online files would download them
            return False
        if d["kind"] == "image" and not self.image_ocr():
            return False
        return searchable(d["path"], d["kind"], self.home, self.programmer)

    def image_ocr(self):
        """True if the text of images can be recognised now."""
        return CFG["ocr"] and self.ocr_status == OCR_READY

    def image_note(self, d):
        """Why the text of this image can't be searched, "" if nothing is wrong."""
        if d["kind"] != "image" or d["path"].suffix.lower() not in IMAGES:
            return ""
        if not CFG["ocr"]:
            return tr("La reconnaissance du texte des images est désactivée (paramètre OCR).")
        if self.ocr_status != OCR_READY:
            return tr("Le texte de cette image n’est pas reconnu : {0}").format(self.ocr_status)
        if self.db.execute("SELECT 1 FROM files WHERE name=? AND failed=1", (d["key"],)).fetchone():
            return tr("Texte de l’image non lu : fichier illisible ou trop grand (plus de 20 Mo ou 40 mégapixels).")
        return ""

    def image_marks(self, d):
        """The regions of an image matching the current search, as fractions of its size."""
        needles = actions.search_needles(self)
        if d["kind"] != "image" or not needles:
            return ()
        row = self.db.execute("SELECT words FROM regions JOIN files USING (name) WHERE name=? AND mtime=?",
                              (d["key"], d["mtime"])).fetchone()
        return tuple(matching_regions(json.loads(row[0]), needles)) if row else ()

    def index_warning(self, count, size):
        return (tr("{0} fichier(s) à lire.\nL’index prendrait environ {1} de plus sur le disque (il occupe {2} "
                "en ce moment).\nIl peut devenir très gros, et la première fois prend plusieurs minutes.").format(count, megabytes(size), megabytes(self.index_size())))

    def ask_indexing(self):
        count, size = self.index_estimate()
        if count <= self.ask_above:  # up to date or small
            self.indexing = True
            if count:
                self.scan()
                self.redraw()
            return
        box = QMessageBox(QMessageBox.Question, tr("Indexation"), self.index_warning(count, size) +
                          tr("\n\nSans index, la recherche trouve les noms mais pas le contenu des fichiers."), parent=self)
        yes = box.addButton(tr("Indexer"), QMessageBox.AcceptRole)
        box.addButton(tr("Pas maintenant"), QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        always = QCheckBox(tr("Ne plus demander : indexer automatiquement"))
        box.setCheckBox(always)
        box.exec()
        if box.clickedButton() is yes:
            if always.isChecked():
                self.settings.setValue("index_consent", "always")
            self.indexing = True
            self.scan()
            self.redraw()

    def build_index(self, parent=None):
        """Index everything again, after saying what it costs."""
        count, size = self.index_estimate(everything=True)
        question = self.index_warning(count, max(0, size - self.index_size())) + tr("\n\nFaire l’indexation au complet ?")
        if QMessageBox.question(parent or self, tr("Indexation"), question) != QMessageBox.Yes:
            return
        self.indexing = True
        self.reindex()

    def stop_indexing(self):
        for _, job, *_ in self.jobs.values():
            job.cancel()
        self.jobs, self.retry, self.total = {}, {}, 0

    def delete_index(self, parent=None):
        parent = parent or self
        question = (tr("Supprimer l’index ({0}) ?\nAucun fichier, favori ou liste n’est touché. La recherche ne "
                "trouvera plus le contenu des fichiers avant une nouvelle indexation.").format(megabytes(self.index_size())))
        if QMessageBox.question(parent, tr("Indexation"), question) != QMessageBox.Yes:
            return
        self.indexing = False
        self.settings.setValue("index_consent", "")
        self.stop_indexing()
        try:
            for table in ("pages", "files", "ocr", "regions", "gone"):
                self.db.execute(f"DELETE FROM {table}")
            self.db.commit()
            self.db.execute("VACUUM")  # deleting rows alone does not give the space back
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError:
            self.db.rollback()
            return QMessageBox.warning(parent, tr("Indexation"), tr("L’index est occupé. Réessaie dans un instant."))
        self.similarity = None
        self.redraw()
        QMessageBox.information(parent, tr("Indexation"), tr("Index supprimé. Il reste {0}.").format(megabytes(self.index_size())))

    # --- groups, folders and renaming -----------------------------------------
    def level_of(self, folder):
        return groups.level_for(folder, LEVELS) if folder else "autres"

    def folder_of(self, level):
        """The folder of a group: the one it already has, else the one it would get."""
        return self.level_folders.get(level) or groups.folder_for(level)

    def protected(self, path):
        """Why this file or folder must keep its name, or None."""
        path = os.path.abspath(path)
        if os.path.isdir(path):
            top = sources.same_folder(os.path.dirname(path), sources.canonical(Path.home()))
            name = os.path.basename(path).casefold()
            if top and (name in sources.SYSTEM_FOLDERS or name.startswith("onedrive")) \
                    or any(sources.same_folder(path, x) for x in sources.standard_folders()):
                return tr("Windows et tes programmes s’attendent à trouver ce dossier sous ce nom.")
        for root in [*workspaces.other_roots(), str(self.root)]:
            root = sources.canonical(root)
            if sources.inside(root, path) or self.home and sources.inside(path, root):
                return tr("La bibliothèque d’un espace ou d’un utilisateur s’y trouve.")

    def follow(self, key):
        """Apply a renaming of file keys to favorites, lists, planner and the search index."""
        def swap(values):
            return [key(x) for x in values]

        def rename(mapping):
            return {key(k): v for k, v in mapping.items()}

        self.favs = set(swap(self.favs))
        self.recent = swap(self.recent)
        self.opens = rename(self.opens)
        reading.follow(self.settings, key)
        self.lists = {name: swap(values) for name, values in self.lists.items()}
        self.copies = {name: rename(counts) for name, counts in self.copies.items()}
        for week in self.planner.values():
            for day in week:
                week[day] = swap(week[day])
        for week in self.agenda.values():
            if "times" in week:
                week["times"] = {day: rename(times) for day, times in week["times"].items()}
        for (name,) in self.db.execute("SELECT name FROM files").fetchall():
            if key(name) != name:
                self.forget(key(name))
                for table in ("files", "pages", "ocr", "regions"):
                    self.db.execute(f"UPDATE {table} SET name=? WHERE name=?", (key(name), name))
        self.db.commit()

    def renamed_on_disk(self, key):
        """Keep what is already listed in step, without waiting for the next scan."""
        self.external = {key(k): v for k, v in self.external.items()}
        self.discovered = {key(k): v for k, v in self.discovered.items()}
        self.home_found = {key(k): v for k, v in self.home_found.items()}
        self.home_within = {key(k): v for k, v in self.home_within.items()}
        self.offline = {key(k) for k in self.offline}

    def close_viewers(self, keys):
        """The PDF viewers and reading views of these entries."""
        for k in set(keys):
            for windows in (self.viewers, self.readers):
                if k in windows:
                    windows[k].done(0)

    def ask_rename(self, key, parent):
        d = self.docs[self.number[key]]
        whole = d["kind"] == filetypes.PROJECT or not d["path"].suffix
        current = d["path"].name if whole else d["path"].stem
        extension = "" if whole else tr("\nL’extension {0} est conservée.").format(d['path'].suffix)
        name, ok = QInputDialog.getText(parent, tr("Renommer"),
                                        tr("Nouveau nom sur le disque :{0}").format(extension), text=current)
        if ok:
            self.rename_entry(key, name.strip(), parent)

    def rename_entry(self, key, name, parent=None):
        """Rename a file (or project folder) on disk. Returns its new key, or None."""
        parent = parent or self
        d = self.docs[self.number[key]]
        path = d["path"]
        if d["kind"] != filetypes.PROJECT:
            name += path.suffix
        if name == path.name:
            return None
        if not groups.valid_name(name):
            QMessageBox.warning(parent, tr("Renommer"), tr("« {0} » n’est pas un nom de fichier valide.").format(name))
            return None
        problem = self.protected(path)
        if problem:
            QMessageBox.warning(parent, tr("Renommer"), problem)
            return None
        if d["source"]:  # outside the library: keyed by full path
            old, new = path.as_posix(), (path.parent / name).as_posix()
        else:
            old = path.relative_to(self.lib).as_posix()
            new = f"{old.rpartition('/')[0]}/{name}" if "/" in old else name

        renamed = groups.under(nfc(old), nfc(new))  # a project also takes the files inside it
        self.close_viewers([k for k in (*self.viewers, *self.readers) if renamed(k) != k])
        try:
            groups.move(self.root, self.lib, old, new, renamed)
            saved = self.root / "modifications.json"
            if saved.exists():  # an older custom title would hide the new name
                edits = json.loads(saved.read_text(encoding="utf-8"))
                if edits.get(nfc(new), {}).pop("title", None) is not None:
                    groups.write(saved, json.dumps(edits, ensure_ascii=False, indent=2))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            QMessageBox.warning(parent, tr("Renommer"), tr("Impossible de renommer (fichier ouvert ?) :\n{0}").format(error))
            return None
        self.follow(renamed)
        self.renamed_on_disk(renamed)
        self.archived = lifecycle.archived(self.root)
        self.save_state()
        self.scan()
        self.redraw()
        return nfc(new)

    def can_rename_group(self, level):
        """Groups with a folder, except the built-in school years."""
        builtin = not FOLDERS["literal"] and level.startswith(("primaire_", "secondaire_"))
        return level in self.level_folders and not builtin

    def rename_group(self, level, name, parent=None):
        """Rename the folder of a group on disk, after confirmation. True if it was done."""
        parent = parent or self
        name = name.strip()
        if not self.can_rename_group(level) or not name:
            return False
        old = self.level_folders[level]
        part = name if FOLDERS["literal"] else "_".join(name.split())
        above = old.rpartition("/")[0]
        new = f"{above}/{part}" if above else part
        if new == old:
            return False
        if not groups.valid_name(part) or filetypes.ignored_folder(part) or SEP.strip() in part:
            QMessageBox.warning(parent, tr("Renommer"), tr("« {0} » ne peut pas servir de nom de dossier.").format(name))
            return False
        problem = self.protected(self.lib / old)
        if problem:
            QMessageBox.warning(parent, tr("Renommer"), problem)
            return False
        if QMessageBox.question(parent, tr("Renommer"), tr("Renommer le dossier sur le disque ?\n\n{0}\n  →  {1}").format(self.lib / old, self.lib / new)) != QMessageBox.Yes:
            return False
        above_level = level.rpartition(SEP)[0]
        leaf = name if FOLDERS["literal"] else " ".join(name.split())
        new_level = above_level + SEP + leaf if above_level else leaf
        key, group = groups.under(nfc(old), nfc(new)), groups.under(level, new_level, SEP)
        self.close_viewers([k for k in (*self.viewers, *self.readers) if key(k) != k])
        try:
            groups.move(self.root, self.lib, old, new, key, group)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            QMessageBox.warning(parent, tr("Renommer"), tr("Impossible de renommer (fichier ouvert ?) :\n{0}").format(error))
            return False
        self.follow(key)
        self.renamed_on_disk(key)
        self.home_folders = {key(f) for f in self.home_folders}
        self.rename_levels(group)
        self.archived = lifecycle.archived(self.root)
        self.save_state()
        self.scan()
        self.redraw()
        return True

    def rename_levels(self, group):
        """The group ids everywhere they are saved as settings."""
        LEVELS[:] = list(dict.fromkeys(group(x) for x in LEVELS))  # two folders may have merged
        self.opened = {group(x) for x in self.opened}
        self.temp = {group(x) for x in self.temp}
        for view in self.views.values():
            if "years" in view:
                view["years"] = [group(x) for x in view["years"]]
        if not FOLDERS["literal"]:
            pack = json.loads(self.settings.value("taxonomy", "{}"))
            self.settings.setValue("taxonomy", json.dumps({**pack, "levels": list(LEVELS)}))
        cats = dict(CFG["categories"])
        for field in ("names", "level_colors"):  # a renamed group drops its old display name
            if field in cats:
                cats[field] = {group(k): v for k, v in cats[field].items() if field != "names" or group(k) == k}
        for field in ("order", "hidden"):
            if field in cats:
                cats[field] = [group(x) for x in cats[field]]
        CFG["categories"] = cats
        appearance.save_cfg(self.settings)
        self.refill_year(group)

    def refill_year(self, group):
        """Rebuild the group filter after folders were renamed, keeping what is chosen."""
        selected = [group(x) for x in self.year.selected]
        self.year.items = [x for x in self.year.items if not FOLDERS["literal"] and group(x[1]) == x[1]]
        workspaces.add_missing_groups(self.year)
        self.year.select(selected)

    # --- folders outside the library -----------------------------------------
    def start_source_scan(self):
        """(Re)scan the folders of the chosen scope in the background."""
        if self.home:  # everything is already listed
            return
        if self.source_scan:
            self.source_scan.cancel()
            self.source_scan = None
            self.source_timer.stop()
        self.roots = sources.resolve_roots(CFG["scope"], CFG["folders"], self.root, self.lib)
        self.sync_watches()
        self.remember_volumes()
        kept = {key: values for key, values in self.external.items()
                if values[4] in self.roots and not self.excluded(key, values[4])}
        if len(kept) != len(self.external):  # a narrower scope applies at once
            self.show_sources(kept)
        if not self.roots:
            self.last_scan = None
            return self.source_row.setVisible(self.discovers)
        # our own data, other workspaces and users, and what the user left out
        skip = [self.root, *workspaces.other_roots(), *CFG["excluded"]]
        self.generation += 1
        self.source_scan = sources.SourceScan(self.roots, self.lib, skip).start()
        self.source_row.show()
        self.source_button.setText(tr("Annuler"))
        self.source_label.setText(tr("Analyse des dossiers…"))
        self.source_label.setToolTip("\n".join(self.roots))
        self.source_timer.start()

    def excluded(self, path, root):
        """True if a file of a scanned folder is in a folder left out of it. A folder chosen
        inside an excluded one is scanned."""
        path = os.path.normpath(path)
        return any(sources.inside(path, x) and not sources.inside(root, x) for x in CFG["excluded"])

    def remember_volumes(self):
        """Note which disk each scanned folder is on. A folder taken off the list is forgotten."""
        try:
            saved = json.loads(self.settings.value("volumes", "{}"))
            saved = {root: serial for root, serial in saved.items() if root in self.roots}
        except (ValueError, TypeError, AttributeError):
            saved = {}
        for root in self.roots:
            if root not in saved and not drives.is_network(root) and os.path.isdir(root):
                serial = drives.volume_id(root)
                if serial is not None:
                    saved[root] = serial
        self.settings.setValue("volumes", json.dumps(saved))
        sources.VOLUMES.clear()
        sources.VOLUMES.update(saved)

    def toggle_source_scan(self):
        if self.refreshing:
            self.refreshing.cancel()  # its changes are kept for later
        if self.home:
            self.auto_sources = not self.home_scan
            return self.home_scan.cancel() if self.home_scan else self.start_home_scan()
        if self.discovers and not self.roots:
            self.auto_sources = not self.project_scan
            return self.project_scan.cancel() if self.project_scan else self.start_project_scan()
        if self.source_scan:  # no automatic rescan until asked again
            self.auto_sources = False
            self.source_scan.cancel()
        else:
            self.auto_sources = True
            self.start_source_scan()

    def poll_sources(self):
        scan = self.source_scan
        if scan.running:
            where = f" ({scan.current})" if scan.current else ""
            return self.source_label.setText(tr("Analyse des dossiers… {0} élément(s){1}").format(scan.count, where))
        self.source_timer.stop()
        self.source_scan, self.last_scan = None, scan
        stopped = scan.cancelled.is_set()
        # keep what a stopped scan did not reach, and what is temporarily unreadable
        found = {key: values for key, values in self.external.items()
                 if (stopped or scan.unreadable(os.path.normpath(key))) and values[4] in self.roots
                 and not self.excluded(key, values[4])}
        found.update(scan.found)
        self.offline = {nfc(key) for key in scan.offline}
        self.show_sources(found)
        self.purge_index()  # also when the list of entries did not change
        text = tr("{0} élément(s) hors de la bibliothèque").format(len(found))
        if stopped:
            text += tr(" · analyse annulée")
        if scan.away:
            text += tr(" · non disponible : {0} (rien n’est supprimé)").format(', '.join(scan.away))
        if len(scan.errors) > len(scan.away):
            text += tr(" · {0} élément(s) illisible(s)").format(len(scan.errors) - len(scan.away))
        if scan.errors:
            text += tr(" (survoler pour le détail)")
        self.source_label.setText(text)
        self.source_label.setToolTip("\n".join(f"{path} : {error}" for path, error in scan.errors[:20])
                                     or "\n".join(self.roots))
        self.source_button.setText(tr("Actualiser"))

    def show_sources(self, found):
        found = {**self.discovered, **found}
        if found != self.external:
            self.external = found
            self.scan()
            self.redraw()

    def files_changed(self):
        """After the app itself added, changed or removed files."""
        if self.home:
            self.start_home_scan()
        if self.roots:
            self.start_source_scan()
        self.scan()
        self.redraw()

    # --- changes reported by the filesystem ------------------------------------
    def sync_watches(self):
        """Follow the folders that are listed now."""
        data = [self.root, *workspaces.other_roots()]
        if self.home:
            wanted = {"home": (self.lib, True, [self.root])}
        else:
            wanted = {"library": (self.lib, False, [])}
            for root in self.roots:  # the library and nested roots are followed on their own
                nested = [x for x in self.roots if x != root and sources.inside(x, root)]
                wanted["source", root] = root, True, [*data, self.lib, *nested, *CFG["excluded"]]
            if self.discovers:
                wanted["projects"] = sources.user_folder(), True, data
        self.watched_skips = {name: skip for name, (_, _, skip) in wanted.items()}
        self.notifications.set(wanted)
        self.show_watch_note()

    def show_watch_note(self):
        lines = [f"{path} : {reason}" + (tr(" (fichiers conservés)") if reason == tr("dossier inaccessible") else "")
                 for path, reason in self.notifications.unwatched()]
        self.watch_label.setText(tr("Actualisation périodique seulement — ") + " · ".join(lines))
        self.watch_label.setVisible(bool(lines))

    def reading(self, kind):
        """True while the folders of this kind are being read as a whole."""
        return bool({"home": self.home_scan, "source": self.source_scan, "projects": self.project_scan}.get(kind))

    def pump_watch(self):
        """Apply what was read, then read what changed since."""
        if self.notifications.check():
            self.show_watch_note()
            if not self.home:  # a folder that was away may be there for the first time
                self.remember_volumes()
        if self.refreshing:
            if self.refreshing.running:
                return
            self.apply_refresh()
        jobs = []
        for name, folder in list(self.notifications.folders.items()):
            kind = name if isinstance(name, str) else name[0]
            if self.reading(kind) or kind != "library" and not self.auto_sources:
                continue  # the changes wait
            if kind == "source" and sources.other_disk(folder.path):
                continue  # they wait for the right disk
            # large folders are not read as a whole again and again
            paths = folder.take(30 if kind in ("library", "source") else watching.POLL)
            if not paths or kind == "library" and not folder.observer:  # then check_folder reads it
                continue
            if watching.EVERYTHING in paths and kind == "home":
                self.start_home_scan()
            elif watching.EVERYTHING in paths and kind == "projects":
                self.start_project_scan()
            else:
                jobs.append((name, folder.path, paths, sources.read_options(kind, self.watched_skips[name])))
        if jobs:
            self.refreshing, self.refresh_generation = watching.Refresh(jobs).start(), self.generation

    def apply_refresh(self):
        """Put what changed into the lists of entries; the index then follows."""
        refresh, self.refreshing = self.refreshing, None
        def listed():
            return (self.lib_found, self.lib_folders, self.external, self.offline,
                    *((self.home_found, self.home_folders, self.home_within) if self.home else ()))
        before = listed()  # each is replaced, never changed in place, except offline
        before = (*before[:3], set(self.offline), *before[4:])
        external, merge = self.external, watching.merge
        for patch in refresh.patches:
            folder = self.notifications.folders.get(patch.name)
            if not folder:  # no longer listed
                continue
            kind = patch.name if isinstance(patch.name, str) else patch.name[0]
            if refresh.cancelled.is_set() or self.reading(kind) or self.refresh_generation != self.generation:
                folder.requeue(patch.paths)  # stale: read again afterwards
                continue
            for path, error in patch.errors:
                self.skipped_entry(path, error)
            if patch.failed:  # unplugged, perhaps: nothing is removed
                continue
            covered, kept = patch.covered, patch.unreadable
            prefix = Path(patch.path).as_posix().rstrip("/") + "/"
            if kind == "library" and self.lib_found is not None:
                self.lib_found = merge(self.lib_found, covered, patch.found, kept)
                self.lib_folders = set(merge(dict.fromkeys(self.lib_folders), covered, dict.fromkeys(patch.folders), kept))
            elif kind == "home" and self.home_ready:
                self.home_found = merge(self.home_found, covered, patch.found, kept)
                self.home_folders = set(merge(dict.fromkeys(self.home_folders), covered,
                                              dict.fromkeys(patch.folders), kept))
                self.home_within = merge(self.home_within, patch.inside_covered, patch.inside, kept)
                self.offline = set(merge(dict.fromkeys(self.offline), patch.inside_covered,
                                         dict.fromkeys(map(nfc, patch.offline)), kept))
            elif kind == "source":
                mine = {key[len(prefix):]: values[:4] for key, values in external.items()
                        if values[4] == patch.path and key.startswith(prefix)}
                external = {key: values for key, values in external.items()
                            if not (values[4] == patch.path and key.startswith(prefix))}
                external.update((prefix + key, (*values, patch.path))
                                for key, values in merge(mine, covered, patch.found, kept).items())
                marked = {key[len(prefix):] for key in self.offline if key.startswith(nfc(prefix))}
                self.offline -= {nfc(prefix) + key for key in marked}
                self.offline |= {nfc(prefix + key) for key in
                                 merge(dict.fromkeys(marked), covered, dict.fromkeys(patch.offline), kept)}
                if self.last_scan:
                    self.last_scan.refreshed(patch.path, covered, patch.errors)
            elif kind == "projects":
                mine = {key[len(prefix):]: values for key, values in self.discovered.items() if key.startswith(prefix)}
                new = {key: (*values, str((Path(patch.path) / key).parent))
                       for key, values in patch.found.items() if values[3] == filetypes.PROJECT}
                found = {prefix + key: values for key, values in merge(mine, covered, new, kept).items()}
                if found != self.discovered:
                    external = {**found, **{key: values for key, values in external.items()
                                            if key not in self.discovered or values[4] in self.roots}}
                    self.discovered = found
                    self.settings.setValue("found_projects", json.dumps(found))
        self.external = external
        if listed() != before:  # most reports change nothing that is listed
            self.check_folder()

    def skipped_entry(self, path, error):
        if path not in self.unreadable:
            self.unreadable.add(path)
            print(f"Ignoré (illisible) : {path} : {error}", flush=True)

    def report(self, path):
        if path.name not in self.reported:
            self.reported.add(path.name)
            print(f"Problème de police (à vérifier à l’écran et à l’impression) : {path.name}", flush=True)

    def paint_submit(self, *args):
        try:
            return self.painter_pool.submit(*args)
        except RuntimeError:  # a worker crashed: start a new pool
            self.painter_pool = ProcessPoolExecutor(2)
            return self.painter_pool.submit(*args)

    def check_folder(self):
        for key in list(self.retry):
            self.submit(self.retry.pop(key), "retry after locked file")
        try:
            cached = self.notifications.watching("library")  # its changes are reported
            if self.signature(cached) != self.seen:
                self.tries.clear()
                self.no_picture.clear()
                self.project_cards.clear()
                self.scan(cached)
                self.redraw()
        except OSError:
            pass  # file being moved: try again at the next tick

    def scan(self, cached=False):
        seen, meta = self.signature(cached), {}
        try:
            for v in json.loads((self.root / "index.json").read_text(encoding="utf-8")).values():
                if isinstance(v, dict):
                    meta.update({nfc(f): v for f in v["fichiers"]})
        except ValueError:
            if self.filter_key:
                return  # index.json is being written
            raise
        self.seen, self.docs, self.words = seen, [], {}
        folder_levels = self.register_folders(seen[None][1])
        try:
            self.edits = json.loads((self.root / "modifications.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.edits = {}
        except (OSError, ValueError):
            self.edits = None  # unreadable: never overwrite it
        for filename in sorted((n for n in seen if n is not None), key=norm):
            path, mtime, kind = self.lib / filename, seen[filename][0], seen[filename][3]
            mine = (self.edits or {}).get(nfc(filename), {})
            saved_corrections = mine.get("corrige_pages", [])
            corrected_pages = {page for page in saved_corrections if type(page) is int} if isinstance(saved_corrections, list) else set()
            info = {**meta.get(nfc(filename), {}), **mine}
            stem = path.name if kind == filetypes.PROJECT else path.stem
            title = stem if kind == filetypes.PROJECT or self.home else \
                re.sub(r"_\d+$", "", nfc(stem)).replace("_", " ").replace("-", " ")
            title = nfc(title)
            title = mine.get("title") or title
            levels, subjects = info.get("niveaux") or ["autres"], info.get("matieres") or ["autres"]
            if not info.get("niveaux") and kind == filetypes.PROJECT and filename in self.external and "Projets" in LEVELS:
                levels = ["Projets"]
            folder = "" if filename in self.external else filename.rpartition("/")[0]
            if folder:  # the folder is its group; other saved groups stay
                group = folder_levels.get(folder) or self.level_of(folder)  # also folders inside projects
                levels = [group, *(x for x in levels if x not in ("autres", group))]
            years = [f"{n}{'re 1ere' if n == '1' else 'e'} annee" for n in (l.rsplit("_", 1)[-1] for l in levels) if n.isdigit()]
            years += norm(" ".join([title, *mine.get("tags", []), mine.get("notes", "")])).split()
            source = self.external[filename][4] if filename in self.external else None
            cached = path.stem
            if kind != filetypes.PDF or "/" in filename:  # two entries may share a name without extension
                cached += "-" + hashlib.sha1(nfc(filename).encode("utf-8")).hexdigest()[:8]
            if kind != filetypes.PDF:  # searchable by type: "xlsx", "image", "projet"
                label_ = "projet" if kind == filetypes.PROJECT else f"{filetypes.KINDS[kind][0]} {path.suffix}"
                years += norm(label_).split()
            spoken, framework = programmer.language(self.languages, path, kind, mtime) if self.programmer else ("", "")
            years += norm(f"{spoken} {framework}").split()
            # covers of outside files end in ".ext.png": they are kept when the scope narrows
            png = self.cache / f"{cached}.{mtime}{'.ext' if source else ''}.png"
            self.docs.append(dict(language=spoken, framework=framework, path=path, name_=filename, key=nfc(filename), kind=kind, inner=filename in self.home_within, mtime=mtime, png=png,
                                  source=Path(source).name or source if source else None,
                                  added=seen[filename][2], meta=set(norm(" ".join([*levels, *subjects, *years])).split()), title=title, levels=levels, subjects=subjects, name=set(norm(title).split()),
                                  corrige_pages=corrected_pages if kind == filetypes.PDF else set(), tags=[str(t) for t in mine.get("tags", [])],
                                  notes=str(mine.get("notes", "")),
                                  about=[norm(title), norm(stem), *(norm(str(t)) for t in mine.get("tags", [])),
                                         norm(mine.get("notes", ""))]))
            self.add_words(len(self.docs) - 1, norm(" ".join([stem, *levels, *subjects, *years])))
        self.number = {d["key"]: i for i, d in enumerate(self.docs)}
        trackers.badge(self, self.tracked_button)

        valid = {d["png"].name for d in self.docs}
        for png in self.cache.glob("*.png") if not self.home or self.home_ready else ():
            if re.fullmatch(r".*\.\d{12,}\.png", png.name) and png.name not in valid:
                png.unlink(missing_ok=True)
        self.purge_index()
        known = {r[0]: r[1:] for r in self.db.execute("SELECT name, mtime, hash, failed FROM files")}
        for key in [k for k in self.jobs if k not in self.number]:  # no longer in scope
            _, job, reason, _ = self.jobs.pop(key)
            job.cancel()
            self.total -= bool(reason)
        self.retry = {k: d for k, d in self.retry.items() if k in self.number}
        if not self.image_ocr():  # a changed image can't be read again: its old text goes
            for d in self.docs:
                if d["kind"] == "image" and d["key"] not in self.offline and d["key"] in known \
                        and known[d["key"]][0] != d["mtime"]:
                    self.forget(d["key"])
            self.db.commit()
        for d in sorted(self.docs, key=lambda d: d["kind"] == "image"):  # slow to read: after the rest
            if not self.indexing or not self.readable(d):
                continue
            row = known.get(d["key"])
            if row is None:
                self.submit(d, "new")
            elif row[0] != d["mtime"]:
                self.submit(d, "previously failed, file changed" if row[2] else "modified date changed", row[1])
            elif row[1] is None:
                self.submit(d, "previously locked" if row[2] else None)  # entry from the old version: only record its hash

        self.filters.rebuild()
        if self.planner_window:
            self.planner_window.fill()

    def register_folders(self, folders):
        """{folder: group}, adding the groups that only exist as folders so far."""
        if FOLDERS["literal"]:  # the folders are the groups, nothing else
            found = {folder: nfc(folder).replace("/", SEP) for folder in folders}
            self.level_folders = {level: folder for folder, level in found.items()}
            levels = [*sorted(self.level_folders, key=str.casefold), "autres"]
            if levels != LEVELS:
                LEVELS[:] = levels
                self.refill_year(lambda x: x)
            return found
        found, known = {}, len(LEVELS)
        for folder in sorted(folders, key=len):  # parents first
            level = groups.level_for(folder, LEVELS)
            if level not in LEVELS:
                parent, _, leaf = level.rpartition(SEP)
                workspaces.add_group(leaf, parent)
            found[folder] = level
        self.level_folders = {level: folder for folder, level in found.items()}
        if len(LEVELS) != known:
            workspaces.add_missing_groups(self.year)
        return found

    def move_to_group(self, keys, level, parent=None):
        """Move files into the folder of a group, after confirmation. Their information follows."""
        parent = parent or self
        docs = [self.docs[self.number[k]] for k in keys if k in self.number]
        try:
            folder = self.folder_of(level)
        except ValueError as error:
            return QMessageBox.warning(parent, "Ranger", str(error))
        moves = []
        for d in docs:
            if d["source"]:
                continue  # files of scanned folders stay where they are
            old = d["path"].relative_to(self.lib).as_posix()
            new = f"{folder}/{d['path'].name}" if folder else d["path"].name
            if nfc(new) != nfc(old):
                problem = self.protected(d["path"])
                if problem:
                    return QMessageBox.warning(parent, "Ranger", f"{old} : {problem}")
                moves.append((d, old, new))
        outside = sum(bool(d["source"]) for d in docs)
        if not moves:
            if outside:
                QMessageBox.information(parent, tr("Ranger"), tr("Les fichiers hors de la bibliothèque ne sont pas déplacés."))
            return
        lines = "\n".join(f"{old}  →  {new}" for _, old, new in moves[:10]) + ("\n…" if len(moves) > 10 else "")
        note = tr("\n\n{0} fichier(s) hors de la bibliothèque resteront en place.").format(outside) if outside else ""
        if QMessageBox.question(parent, tr("Ranger"), tr("Déplacer dans « {0} » ?\n\n{1}{2}").format(label(level), lines, note)) != QMessageBox.Yes:
            return
        failed = []
        for d, old, new in moves:
            self.close_viewers([d["key"]])
            try:
                groups.move(self.root, self.lib, old, new)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                failed.append(f"{old} : {error}")
                continue
            self.follow_move(d["key"], nfc(new), old.rpartition("/")[0], level)
            if folder:
                self.home_folders.update("/".join(folder.split("/")[:n]) for n in range(1, folder.count("/") + 2))
        self.archived = lifecycle.archived(self.root)
        self.save_state()
        self.scan()
        self.redraw()
        if failed:
            QMessageBox.warning(parent, "Ranger", tr("Non déplacé :\n") + "\n".join(failed))

    def follow_move(self, old, new, old_folder, level):
        """Favorites, lists, planner, search index and saved groups of a moved file."""
        def renamed(k):
            return new if k == old else k
        self.follow(renamed)
        self.renamed_on_disk(renamed)
        self.regroup(new, old_folder, level)

    def regroup(self, new, old_folder, level):
        """Saved groups of a moved file: the new one replaces that of the folder it left."""
        try:
            path = self.root / "modifications.json"
            edits = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            saved = edits.get(new, {}).get("niveaux")
            if saved:
                left = self.level_of(old_folder)
                others = [x for x in saved if x not in (left, level, "autres")]
                edits[new]["niveaux"] = others if level == "autres" and others else [level, *others]
                groups.write(path, json.dumps(edits, ensure_ascii=False, indent=2))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Ranger", tr("Groupes non enregistrés : {0}").format(error))

    def choose_group(self, chosen, parent):
        levels = [x for x in sorted(LEVELS, key=order) if x != "autres"] + ["autres"]
        names = [tr("Aucun groupe (racine de la bibliothèque)") if x == "autres" else label(x) for x in levels]
        name, ok = QInputDialog.getItem(parent, "Ranger", tr("Déplacer dans le dossier du groupe :"), names, 0, False)
        if ok:
            self.move_to_group(list(dict.fromkeys(self.docs[i]["key"] for i in chosen)), levels[names.index(name)], parent)

    def purge_index(self):
        """Drop the index rows of files confirmed gone. An unreadable folder or an absent
        drive keeps them. Their fingerprint is remembered, to recognise a moved file."""
        if self.home and not self.home_ready:
            return  # nothing is listed yet: that does not mean the files are gone
        def confirmed(name):
            if os.path.isabs(name):  # outside files: a finished scan must show it
                return self.last_scan is not None and self.last_scan.confirmed_missing(name)
            return sources.state(self.lib / name, [self.lib])[0] == sources.MISSING
        gone = [n for (n,) in self.db.execute("SELECT name FROM files").fetchall()
                if n not in self.number and confirmed(n)]
        for name in gone:
            self.db.execute("INSERT OR REPLACE INTO gone SELECT name, mtime, hash FROM files WHERE name=?", (name,))
            self.forget(name)
        if gone:
            self.db.execute("INSERT INTO pages(pages) VALUES ('optimize')")  # purge vocabulary
        self.db.commit()

    def forget(self, name):
        self.db.execute("DELETE FROM regions WHERE name = ?", (name,))
        row = self.db.execute("SELECT first, last FROM files WHERE name = ?", (name,)).fetchone()
        if row:
            self.db.execute("DELETE FROM pages WHERE rowid BETWEEN ? AND ?", row)
            self.db.execute("DELETE FROM files WHERE name = ?", (name,))

    def submit(self, d, reason, old_hash=None):
        old = self.jobs.get(d["key"])
        if old and old[0]["mtime"] == d["mtime"]:
            return
        if reason:
            print(f"Indexing {d['key']}: {reason}", flush=True)
        args = (index_job, str(d["path"]), str(self.cache / "library.db"), d["key"], old_hash, reason is None, CFG["ocr"])
        try:
            job = self.pool.submit(*args)
        except RuntimeError:  # a worker crashed: start a new pool
            self.pool = ProcessPoolExecutor(2)
            job = self.pool.submit(*args)
        self.jobs[d["key"]] = d, job, reason, old_hash
        if reason:
            self.total += 1

    def collect(self):
        finished = 0
        for key, (d, job, reason, old_hash) in list(self.jobs.items()):
            if finished >= 200:  # the rest at the next tick, so the window stays responsive
                break
            if not job.done():
                continue
            del self.jobs[key]
            finished += 1
            try:
                digest, pages, warned = job.result()
            except Exception:  # the worker died, not necessarily because of this file
                self.tries[key] = self.tries.get(key, 0) + 1
                if self.tries[key] < 3:
                    self.submit(d, reason, old_hash)
                continue
            if key not in self.number:
                continue
            if digest is None:
                self.tries[key] = self.tries.get(key, 0) + 1
                if not (d["source"] or self.home) or self.tries[key] < 3:  # some may never become readable
                    self.retry[key] = d
                continue
            if warned:
                self.report(d["path"])
            if pages == "same":
                self.db.execute("UPDATE files SET mtime=?, hash=? WHERE name=?", (d["mtime"], digest, key))
            elif pages is None and self.db.execute(
                    "SELECT 1 FROM files WHERE name=? AND last >= first", (key,)).fetchone():
                # it can't be read now (half copied, locked, damaged): the earlier text stays searchable
                self.db.execute("UPDATE files SET mtime=?, hash=?, failed=1 WHERE name=?", (d["mtime"], digest, key))
                self.db.execute("DELETE FROM regions WHERE name=?", (key,))  # they were of the earlier image
            else:
                self.forget(key)
                first = last = None
                if pages is not None:
                    first = self.db.execute("SELECT coalesce(max(last), 0) + 1 FROM files").fetchone()[0]
                    last = first + len(pages) - 1
                    self.db.executemany("INSERT INTO pages(rowid, name, page, body) VALUES (?, ?, ?, ?)",
                                        [(first + n, key, n, t) for n, t in enumerate(pages)])
                self.db.execute("INSERT INTO files VALUES (?,?,?,?,?,?)",
                                (key, d["mtime"], first, last, digest, int(pages is None)))
                self.db.execute("DELETE FROM ocr WHERE name=?", (key,))
                if words := getattr(pages, "words", None):
                    self.db.execute("INSERT INTO regions VALUES (?, ?)", (key, json.dumps(words)))
        if finished:
            self.db.commit()
        if finished and "ocr" in self.filters.status:
            self.redraw()
        left = sum(1 for j in self.jobs.values() if j[2])
        if not left:
            self.total = 0
        self.bar.setVisible(bool(left))
        self.bar.setMaximum(max(1, self.total))
        self.bar.setValue(self.total - left)

    def incomplete_ocr(self):
        """Keys of unreadable documents and of those with a scanned page that has no text."""
        bad = {r[0] for r in self.db.execute("SELECT name FROM files WHERE failed = 1")}
        if not self.image_ocr():  # images never read
            read = {r[0] for r in self.db.execute("SELECT name FROM files")}
            bad.update(d["key"] for d in self.docs
                       if d["kind"] == "image" and d["path"].suffix.lower() in IMAGES and d["key"] not in read)
        empty = {}
        for name, page in self.db.execute(
                "SELECT name, page FROM pages WHERE trim(body, char(9, 10, 12, 13, 32)) = ''"):
            empty.setdefault(name, []).append(page)
        for name, pages in empty.items():
            if name not in self.number:
                continue
            d = self.docs[self.number[name]]
            seen = name, d["mtime"]
            if seen not in self.ocr_checked:  # a blank page without a picture is not a missed scan
                try:
                    with pymupdf.open(d["path"]) as pdf:
                        self.ocr_checked[seen] = any(pdf[n].get_images() for n in pages)
                except Exception:
                    continue
            if self.ocr_checked[seen]:
                bad.add(name)
        return bad

    def print_results(self):
        if not self.shown_ids:
            return QMessageBox.information(self, tr("Impression"), tr("Aucun document à imprimer."))
        self.print_paths([self.docs[i]["path"] for i in self.shown_ids])

    def write_edits(self, edits, parent):
        """Save modifications.json and reload. True if it worked."""
        try:
            temp = self.root / "modifications.json.tmp"
            temp.write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.root / "modifications.json")
        except OSError as error:
            QMessageBox.warning(parent, marks_title(), tr("Non enregistré : {0}").format(error))
            return False
        self.scan()
        self.redraw()
        return True

    def retagged(self, keys, mark, new):
        """modifications.json content with `mark` removed from these documents and `new` added."""
        edits = dict(self.edits)
        for key in keys:
            entry = dict(edits.get(key, {}))
            tags = [t for t in entry.get("tags", []) if nfc(t).casefold() not in
                    (nfc(mark).casefold(), nfc(new or mark).casefold())]
            entry["tags"] = tags + ([new] if new else [])
            edits[key] = entry
        return edits

    def set_mark(self, chosen, mark, on, parent):
        if self.edits is None:
            return QMessageBox.warning(parent, marks_title(), tr("modifications.json est illisible : corrige-le ou renomme-le."))
        keys = list(dict.fromkeys(self.docs[i]["key"] for i in chosen))
        self.write_edits(self.retagged(keys, mark, mark if on else None), parent)

    def save_marks(self, values):
        self.set_setting("categories", {**CFG["categories"], "marks": values})

    def new_mark(self, parent):
        """Ask for a tag name and add it to the workspace. Returns it, or None."""
        name, ok = QInputDialog.getText(parent, marks_title(), tr("Nom du marqueur :"))
        name = clean_mark(name)
        if not ok or not name:
            return None
        existing = next((m for m in marks() if m.casefold() == name.casefold()), None)
        if not existing:
            self.save_marks([*marks(), name])
        return existing or name

    def rename_mark(self, old):
        if self.edits is None:
            return QMessageBox.warning(self, marks_title(), tr("modifications.json est illisible : corrige-le ou renomme-le."))
        new, ok = QInputDialog.getText(self, marks_title(), tr("Nouveau nom :"), text=old)
        new = clean_mark(new)
        if not ok or not new or new == old:
            return
        if any(m != old and m.casefold() == new.casefold() for m in marks()):
            return QMessageBox.warning(self, marks_title(), tr("Ce marqueur existe déjà."))
        tagged = [d["key"] for d in self.docs if old in doc_marks(d)]
        if tagged and not self.write_edits(self.retagged(tagged, old, new), self):
            return
        for view in self.views.values():
            view["marks"] = [new if m == old else m for m in view["marks"]]
        self.save_state()
        if old in self.filters.marks:
            self.filters.marks = self.filters.marks - {old} | {new}
        self.save_marks([new if m == old else m for m in marks()])

    def remove_mark(self, mark):
        question = tr("Retirer « {0} » de la barre ?\nLes documents gardent cette étiquette.").format(mark)
        if QMessageBox.question(self, marks_title(), question) == QMessageBox.Yes:
            self.save_marks([m for m in marks() if m != mark])

    def new_mark_for(self, chosen, parent):
        mark = self.new_mark(parent)
        if mark:
            self.set_mark(chosen, mark, True, parent)

    def page_search(self, expression, record):
        """Documents whose indexed pages match an FTS5 expression."""
        sql = "SELECT name, page, snippet(pages, 2, '', '', '…', 12) FROM pages WHERE pages MATCH ?"
        ids = set()
        for name, page, text in self.db.execute(sql, (expression,)):
            if name in self.number and (self.page_wanted is None or page == self.page_wanted):
                ids.add(self.number[name])
                if record:
                    self.hits.setdefault(self.number[name], (page, " ".join(text.split())))
        return ids

    def lookup(self, word, record=True, begins=False, content_only=False):
        """One word, in titles and categories and in the page text. With begins,
        only word beginnings count, so that excluding a word stays predictable."""
        if record:
            self.terms.add(word)
            self.current.add(word)
            self.needles.append(([word], False))
        ids = set()
        if self.page_wanted is None and not content_only:
            ids = set().union(*(v for k, v in self.words.items()
                                if word == k or (len(word) > 2 and (k.startswith(word) if begins else word in k))))
        if CFG["content"] or content_only or self.page_wanted is not None:
            ids |= self.page_search(f'"{word}"*', record)
        return ids

    def phrase(self, words, exact, record=True, content_only=False):
        if record:
            self.current.add(" ".join(words))
            self.terms.update(w for w in words if len(w) > 2)
            self.needles.append((list(words), exact))
        ids = set()
        if self.page_wanted is None and not content_only:
            ids = {i for i, d in enumerate(self.docs) if any(search.phrase_in(words, t, exact) for t in d["about"])}
        if CFG["content"] or content_only or self.page_wanted is not None:
            ids |= self.page_search(search.fts_query(words, exact), record)
        return ids

    def field_matches(self, field, value):
        """Documents with a subject, tag or group that starts like the value."""
        def names(d):
            if field in ("subject", "tag"):
                for s in d["subjects"]:
                    yield from (s, default_label(s))
            if field in ("tag", "group"):
                yield from d["tags"]
            if field == "group":
                for level in d["levels"]:
                    for part in chain(level):
                        yield from (part, label(part))
        return {i for i, d in enumerate(self.docs) if any(f" {value}" in f" {norm(x)}" for x in names(d))}

    def term_ids(self, term):
        record, content_only = not term.negated, term.field == "page"
        if term.field == "page" and term.text.isdigit():
            number = int(term.text) - 1
            return {self.number[r[0]] for r in self.db.execute("SELECT name FROM pages WHERE page = ?", (number,))
                    if r[0] in self.number}
        if term.field in ("subject", "tag", "group"):
            return self.field_matches(term.field, term.text)
        self.current = self.variants.setdefault(term.text, set()) if record else set()
        if term.quoted or (content_only and len(term.words) > 1):
            return self.phrase(term.words, term.quoted, record, content_only)
        each = [self.lookup(w, record, term.negated, content_only) for w in term.words]
        ids = set.intersection(*each)
        for words in term.alternatives:
            ids |= self.phrase(words, False, record)
        if not ids and term.plain and len(term.words) == 1 and len(term.text) > 3 and CFG["typos"]:
            vocab = set(self.words)
            if CFG["content"] and not self.home:  # too many words in a whole user folder
                vocab |= {r[0] for r in self.db.execute("SELECT term FROM vocab")}
            for close, *_ in process.extract(term.text, vocab, scorer=fuzz.ratio, score_cutoff=75, limit=10):
                ids |= self.lookup(close)
        return ids

    def matches(self, clauses):
        """Every clause must match, and no excluded term. None when there is nothing to search."""
        self.hits, self.terms, self.variants, self.scored, self.needles = {}, set(), {}, [], []
        if not clauses:
            return None
        # "page:3 mot" looks for the other words on that page
        pages = [int(c[0].text) - 1 for c in clauses
                 if len(c) == 1 and c[0].field == "page" and c[0].text.isdigit() and not c[0].negated]
        self.page_wanted = pages[0] if pages else None
        found = set(range(len(self.docs)))
        for clause in clauses:
            either = set()
            for term in clause:
                ids = self.term_ids(term)
                if term.negated:
                    ids = set(range(len(self.docs))) - ids
                elif not term.field or (term.field == "page" and not term.text.isdigit()):
                    self.scored.append(term.text)
                either |= ids
            found &= either
        return found

    def quick_search(self, text, limit=30):
        """[(key, hit, needles)] for the box of the global shortcut, best first: the entries listed
        here and their index. The search of this window is left as it was."""
        names = ("hits", "terms", "variants", "scored", "needles", "page_wanted", "current")
        saved = {name: getattr(self, name) for name in names if hasattr(self, name)}
        try:
            clauses, year = search.take_year(search.parse(text))
            if CFG["synonyms"]:
                clauses = search.add_synonyms(clauses, self.synonyms.load())
            found = self.matches(clauses)
            if found is None and not year:
                return []
            query = " ".join(self.scored)
            ids = range(len(self.docs)) if found is None else found
            ids = sorted(ids, key=lambda i: (self.score(i, query) if query else (), i))
            hidden = set(CFG["categories"].get("hidden", []))
            results = []
            for i in ids:
                d = self.docs[i]
                levels = [l for l in d["levels"] if not set(chain(l)) & hidden
                          and (not year or year in chain(l) or chain(l)[0].endswith("_" + year))]
                if d["key"] in self.archived or not levels or self.outside_roots(d):
                    continue
                results.append((d["key"], self.hits.get(i), list(self.needles)))
                if len(results) == limit:
                    break
            return results
        finally:
            for name, value in saved.items():
                setattr(self, name, value)

    def outside_roots(self, d):
        """True for a project the Programmer workspace found outside the scanned folders."""
        key = d["name_"]
        return key in self.discovered and self.external[key][4] not in self.roots

    def score(self, i, query):
        """(tier, number of inexact words, title length): smaller is better."""
        d = self.docs[i]
        title = norm(d["title"])
        words = title.split()
        if title == query:
            return 1, 0, 0
        in_title, inexact = 0, 0
        for w in self.scored:
            exact = w in words or (" " in w and f" {w} " in f" {title} ")
            partial = any((v in title) if " " in v else any(v in t if len(v) > 2 else v == t for t in words)
                          for v in self.variants.get(w, ()))
            in_title += exact or partial
            inexact += not (exact or (not partial and w in d["meta"]))
        total = len(self.scored)
        if in_title == total:
            return 2, inexact, len(title)
        if in_title:
            return 3, inexact, total - in_title
        in_meta = any(v in m for vs in self.variants.values() for v in vs for m in d["meta"])
        return (4 if in_meta else 5), inexact, 0

    def similar_to(self, key, step=None):
        """[(key, score, shared words)] among the files and projects listed. Uses the indexed
        text, and reads what this workspace does not index. Only reads. step is that of
        with_progress; cancelling raises duplicates.Cancelled."""
        groups = self.synonyms.load() if CFG["synonyms"] else []
        # a project stands for the files inside it; one of them is still compared when asked about
        docs = [d for d in self.docs if not d["inner"] or d["key"] == key]
        # rebuilt only after the index, the documents or the synonyms change (a README
        # edited in place does not change its folder's date)
        state = (self.db.total_changes, repr(groups), tuple(
            (d["key"], programmer.stamp(d["path"], d["mtime"]) if d["kind"] == filetypes.PROJECT else d["mtime"],
             d["title"]) for d in docs))
        if not self.similarity or self.similarity[0] != state:
            indexed = {}
            for name, body in self.db.execute("SELECT name, body FROM pages ORDER BY name, page"):
                indexed.setdefault(name, []).append(body)
            read_at = dict(self.db.execute("SELECT name, mtime FROM files"))
            offline, texts = set(self.offline), {}
            for n, d in enumerate(docs):
                duplicates.check(step, n, len(docs))
                name = d["key"]
                # text left from another workspace mode may be out of date
                if name in indexed and (self.readable(d) or read_at.get(name) == d["mtime"] or name in offline):
                    texts[name] = "\n".join(indexed[name])
                elif name in offline:
                    continue  # reading it would download it
                elif d["kind"] == filetypes.PROJECT:
                    texts[name] = project_text(d["path"])
                elif not self.home and has_text(d["path"]):  # a whole user folder is only read when indexed
                    texts[name] = ligatures(file_text(d["path"]))
            titles = {d["key"]: d["title"] for d in docs}
            self.similarity = state, similar.Index(texts, titles, groups)
        return self.similarity[1].similar(key)

    def show_similar(self, key, parent=None):
        parent = parent or self
        if key not in self.number:
            return
        found = self.with_progress(parent, tr("Comparaison des documents…"), lambda step: self.similar_to(key, step))
        if found is None or key not in self.number:
            return
        # the list may have been scanned again while comparing
        found = [x for x in found if x[0] in self.number]
        if not found:
            later = tr("\nL’indexation n’est pas terminée.") if self.jobs else ""
            if self.home and not self.indexing:
                later += tr("\nSans index, le contenu des fichiers n’est pas comparé.")
            return QMessageBox.information(parent, tr("Documents similaires"),
                                           tr("Aucun élément assez proche. Sans texte lisible, seul le titre est comparé.") + later)
        dialog = QDialog(parent)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(tr("Documents similaires"))
        dialog.resize(620, 480)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("Proches de « {0} ». Double-clic pour ouvrir, barre d’espace pour un aperçu.").format(self.docs[self.number[key]]['title']), wordWrap=True, textFormat=Qt.PlainText))
        items = QListWidget(selectionMode=QListWidget.ExtendedSelection)
        for other, value, shared in found:
            d = self.docs[self.number[other]]
            kind = tr("Projet") if d["kind"] == filetypes.PROJECT else filetypes.KINDS[d["kind"]][0]
            item = QListWidgetItem(tr("{0}\n    {1} · {2}\n    {3} %  ·  mots communs : {4}").format(d['title'], kind, d['path'].name, round(value * 100), ', '.join(shared)), items)
            item.setData(Qt.UserRole, other)
            item.setToolTip(str(d["path"]))
        layout.addWidget(items)
        reveal.attach(items, lambda item: item.data(Qt.UserRole) in self.number
                      and self.docs[self.number[item.data(Qt.UserRole)]]["path"])

        def chosen():
            """Indexes of the selected documents, or of all of them."""
            picked = items.selectedItems() or [items.item(n) for n in range(items.count())]
            return [self.number[x.data(Qt.UserRole)] for x in picked if x.data(Qt.UserRole) in self.number]

        def open_item(item):
            if item.data(Qt.UserRole) in self.number:
                self.open_document(self.number[item.data(Qt.UserRole)])
        items.itemDoubleClicked.connect(open_item)

        def preview():
            item = items.currentItem()
            if item and item.data(Qt.UserRole) in self.number:
                actions.quick_preview(self, item.data(Qt.UserRole), dialog)
        QShortcut(QKeySequence(Qt.Key_Space), items, preview, context=Qt.WidgetShortcut)
        row = QHBoxLayout()
        listing = [(tr("Ajouter à une liste…"), lambda: self.add_to_list([self.number[key], *chosen()], dialog))]
        for text, action in ((tr("Aperçu"), preview), *(listing if modes.visible("organize") else []),
                             (tr("Imprimer"), lambda: self.print_paths([self.docs[i]["path"] for i in chosen()], dialog)),
                             (tr("Fermer"), dialog.accept)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        layout.addWidget(QLabel(tr("Sans sélection, les boutons prennent tous les éléments affichés. La liste reçoit aussi "
                                "l’élément de départ ; aucun fichier n’est déplacé."), wordWrap=True))
        layout.addLayout(row)
        dialog.show()

    def edit_synonyms(self):
        parent = QApplication.activeModalWidget() or self
        self.synonyms.load()
        if self.synonyms.error:
            return QMessageBox.warning(parent, tr("Synonymes"),
                                       tr("Corrige ou renomme ce fichier :\n{0}\n\n{1}").format(self.synonyms.path, self.synonyms.error))
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr("Synonymes de recherche"))
        dialog.resize(560, 520)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("Un groupe d’équivalents par ligne, séparés par des virgules."), wordWrap=True))
        text = QPlainTextEdit("\n".join(", ".join(g) for g in self.synonyms.groups))
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            groups = [[t.strip() for t in line.split(",") if t.strip()] for line in text.toPlainText().splitlines()]
            try:
                self.synonyms.save([g for g in groups if len(g) > 1])
                self.redraw()
            except OSError as error:
                QMessageBox.warning(parent, tr("Synonymes"), tr("Non enregistré : {0}").format(error))
        dialog.deleteLater()

    def refresh(self):
        self.delay.stop()
        typed_text = self.search.text().strip()
        clauses = search.parse(typed_text)
        state = self.filters.state()
        years, cycles, subjects, chosen_marks, status = (state[n] for n in ("years", "cycles", "subjects", "marks", "status"))
        key = (typed_text if clauses else "", *(tuple(v) for v in state.values()))
        new_filter = key != self.filter_key
        if new_filter:
            self.filter_key, self.temp, self.picked = key, set(), set()
        clauses, typed_year = search.take_year(clauses)
        if typed_year:
            years = years or [typed_year]
        if CFG["synonyms"]:
            clauses = search.add_synonyms(clauses, self.synonyms.load())
        ids = self.matches(clauses)
        query = " ".join(self.scored)  # the words that results are ranked by
        scores = {}
        if not query:  # nothing to rank: only categories, exclusions or a year
            found_ids = None if ids is None else ids
            order_by = self.sort.currentData()
            ids = list(range(len(self.docs)))
            if order_by == "added":
                ids.sort(key=lambda i: -self.docs[i]["added"])
            elif order_by == "opens":
                ids.sort(key=lambda i: -self.opens.get(self.docs[i]["key"], 0))
            if found_ids is not None:
                ids = [i for i in ids if i in found_ids]
        else:
            scores = {i: self.score(i, query) for i in ids}
            ids = sorted(ids, key=lambda i: (scores[i], i))
        smart = state.get("smart")
        if smart == "recent" and not query:  # newest first
            ids.sort(key=lambda i: -programmer.changed(self.changes, self.docs[i])
                     if self.docs[i]["kind"] == filetypes.PROJECT else 0)
        groups, shown = {}, set()
        incomplete = self.incomplete_ocr() if "ocr" in status else set()
        for i in ids:
            d = self.docs[i]
            if (d["key"] in self.archived) != self.archive_button.isChecked():
                continue
            if smart and not programmer.in_view(smart, d, doc_marks(d), self.changes):
                continue
            if subjects and not set(subjects) & set(d["subjects"]):
                continue
            if chosen_marks and not set(chosen_marks) & set(doc_marks(d)):
                continue
            if ("nokey" in status and (d["corrige_pages"] or d["kind"] != filetypes.PDF)) or ("unopened" in status and self.opens.get(d["key"])) \
                    or ("ocr" in status and d["key"] not in incomplete):
                continue
            levels = [l for l in d["levels"] if (not cycles or l.startswith(tuple(cycles))) and (
                      not years or any(y in chain(l) or chain(l)[0].endswith("_" + y) for y in years))]
            if not levels:
                continue
            levels = [l for l in levels if not set(chain(l)) & set(CFG["categories"].get("hidden", []))]
            if not clauses:
                for group, keys in ([("*fav", self.favs)] if CFG["show_fav"] else []) + ([("*recent", self.recent[:CFG["recent_count"]])] if CFG["show_recent"] else []) + [("*list:" + n, k) for n, k in self.lists.items()]:
                    if d["key"] in keys:
                        groups.setdefault(group, []).append(i)
                        shown.add(i)
                if d["inner"]:  # inside a project: listed when searched, or where you put it
                    continue
            if levels:
                shown.add(i)
            for level in levels:
                groups.setdefault(level, []).append(i)
        if not (clauses or years or subjects or chosen_marks or status or smart or self.archive_button.isChecked()):
            hidden = set(CFG["categories"].get("hidden", []))
            for level in self.level_folders:  # empty folders are groups too
                if not set(chain(level)) & hidden:
                    groups.setdefault(level, [])
        for name, keys in self.lists.items():
            if "*list:" + name in groups:
                groups["*list:" + name].sort(key=lambda i: keys.index(self.docs[i]["key"]))
        for level in list(groups):
            for parent in chain(level)[:-1]:  # a parent shows even without its own documents
                groups.setdefault(parent, [])
        if new_filter and any(key) and len(shown) <= 60:
            self.temp.update(groups)
        if scores and shown and CFG["best"]:
            groups["*best"] = [i for i in ids if i in shown][:6]
            if new_filter:
                self.temp.add("*best")
        if "*recent" in groups:
            groups["*recent"].sort(key=lambda i: self.recent.index(self.docs[i]["key"]))
        self.shown_levels = set(groups)
        self.shown_ids = [i for i in ids if i in shown]
        self.filters.print_button.setText(tr("Imprimer les résultats ({0})").format(len(self.shown_ids)))
        self.filters.print_button.setVisible(any(key) and bool(shown))
        if self.layout():
            tab_order(self)  # the pills may have been rebuilt
        self.empty.setText(tr("Aucun fichier pour l’instant. Utilise « Ajouter des fichiers », glisse-les ici "
                           "ou place-les dans le dossier de la bibliothèque.")
                           if not self.docs and not self.home and not self.project else
                           tr("Aucun résultat. Essaie un autre mot ou efface les filtres."))
        self.empty.setVisible(not shown)
        old, old_selection = self.view.model(), self.view.selectionModel()
        if old and not new_filter:  # remember the selection, including in closed sections
            rows = [old.index(r, 0) for r in range(old.rowCount())]
            self.picked -= {self.pair(x) for x in rows}
            self.picked |= {self.pair(x) for x in old_selection.selectedIndexes()}
        current = self.view.currentIndex()
        place = current.data(HEADER) or (self.pair(current) if current.isValid() else None)
        model = QStandardItemModel(self)
        inside, best = {}, {}  # documents and best search score, sub-categories included
        for group, members in groups.items():
            for parent in chain(group):
                inside.setdefault(parent, set()).update(members)
                if scores and members:
                    best[parent] = min(best.get(parent, scores[members[0]]), scores[members[0]])
        for level in sorted(groups, key=lambda g: [(p != "*best", best.get(p, ()), order(p)) for p in chain(g)]):
            parents = chain(level)[:-1]
            if any(p not in self.active for p in parents):
                continue  # inside a closed category
            name = label(level).split(SEP)[-1]
            header = QStandardItem(f"{'      ' * len(parents)}{name} ({len(inside[level])})")
            header.setData(level, HEADER)
            header.setSelectable(False)
            state = tr("groupe ouvert") if level in self.active else tr("groupe fermé")
            header.setData(tr("{0}, {1}, {2} élément(s)").format(name, state, len(inside[level])), Qt.AccessibleTextRole)
            model.appendRow(header)
            if level in self.active:
                for i in groups[level]:
                    item = QStandardItem()
                    item.setData(i, DOC)
                    item.setData(level, LEVEL)
                    hit = self.hits.get(i)
                    tagged = doc_marks(self.docs[i]) if modes.visible("organize") else []
                    item.setToolTip(self.docs[i]["title"] + (f"\n{', '.join(tagged)}" if tagged else "")
                                    + f"\n{os.path.abspath(self.docs[i]['path'])}"
                                    + ("" if not hit else f"\np. {hit[0] + 1} : {hit[1]}"
                                       if self.docs[i]["kind"] == filetypes.PDF else f"\n{hit[1]}"))
                    item.setData(self.spoken_entry(self.docs[i], tagged), Qt.AccessibleTextRole)
                    model.appendRow(item)
        previewed = self.number.get(self.preview_key)
        if previewed is not None and self.docs[previewed]["kind"] == "image":
            self.preview_delay.start()  # the highlighted words follow the search
        self.view.setModel(model)
        if place is not None:
            for row in range(model.rowCount()):
                index = model.index(row, 0)
                if (index.data(HEADER) or self.pair(index)) == place:
                    self.view.selectionModel().setCurrentIndex(index, QItemSelectionModel.NoUpdate)
                    break
        self.view.selectionModel().currentChanged.connect(self.current_changed)
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if not index.data(HEADER) and self.pair(index) in self.picked:
                self.view.selectionModel().select(index, QItemSelectionModel.Select)
        for stale in (old_selection, old):
            if stale:
                stale.deleteLater()
        found = len(self.shown_ids) if any(key) else None
        if found != self.announced:
            self.announced = found
            if found is not None:
                announce(self.view, tr("{0} résultat(s)").format(found) if found else self.empty.text())

    def spoken_entry(self, doc, tagged):
        """What a screen reader says for a cover: its title and what the picture shows."""
        parts = [doc["title"], doc["path"].suffix[1:].upper(), *(default_label(s) for s in doc["subjects"]), *tagged]
        if doc["key"] in self.favs:
            parts.append(tr("favori"))
        if doc["key"] in self.offline:
            parts.append(tr("En ligne seulement"))
        return ", ".join(filter(None, parts))

    @property
    def active(self):
        return self.temp if self.filter_key and any(self.filter_key) else self.opened

    def pair(self, index):
        i = index.data(DOC)
        return None if i is None or i >= len(self.docs) else (index.data(LEVEL), self.docs[i]["key"])

    def toggle(self, level):
        self.active.symmetric_difference_update({level})
        self.redraw()

    def redraw(self):
        position = self.view.verticalScrollBar().value()
        self.refresh()
        self.view.doItemsLayout()
        self.view.verticalScrollBar().setValue(position)

    def open(self, index):
        level = index.data(HEADER)
        if level:
            self.toggle(level)
        elif index.isValid():
            i = index.data(DOC)
            self.open_document(i, self.hits.get(i), self.needles if self.filter_key[0] else ())

    def space_pressed(self):
        """A preview of the current file, or open and close the current group."""
        level = self.view.currentIndex().data(HEADER)
        if level:
            self.toggle(level)
        else:
            self.quick_preview()

    def quick_preview(self):
        index = self.view.currentIndex()
        i = index.data(DOC) if index.isValid() else None
        if i is not None and i < len(self.docs):
            actions.quick_preview(self, self.docs[i]["key"])

    def record_open(self, key):
        self.recent = [key] + [k for k in self.recent if k != key][:29]
        self.opens[key] = self.opens.get(key, 0) + 1
        self.save_state()

    def open_document(self, i, hit=None, needles=()):
        key = self.docs[i]["key"]
        self.record_open(key)
        # Windows hides the questions of a minimized window: opened from the quick search, it comes back
        if self.isMinimized() and self.docs[i]["kind"] != filetypes.PROJECT \
                and (self.docs[i]["kind"] != filetypes.PDF or CFG["open"] == "external"):
            bring_to_front(self)
        if self.docs[i]["kind"] == filetypes.PROJECT:
            self.open_project(self.docs[i]["path"])
            return self.redraw()
        if self.docs[i]["kind"] != filetypes.PDF:
            route_dialogs.open_entry(self, self.docs[i], needles)
            return self.redraw()
        if CFG["open"] == "external":
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.docs[i]["path"].resolve()))):
                QMessageBox.warning(self, tr("Ouverture"), tr("Impossible d’ouvrir le fichier."))
            return self.redraw()
        if self.show_viewer(i, hit, needles):
            QTimer.singleShot(0, self, self.redraw)  # "recent" and "most opened"

    def show_viewer(self, i, hit=None, needles=()):
        """The window of a PDF, the same one if it is already open. None if it can't be read."""
        key = self.docs[i]["key"]
        viewer = self.viewers.get(key)
        if viewer:  # already open: bring it forward, with the new search if there is one
            if needles:
                viewer.set_search(needles, hit)
        else:
            try:
                viewer = Viewer(self, self.docs[i], hit, needles)
            except OSError as error:
                QMessageBox.warning(self, tr("Ouverture"), tr("Impossible d’ouvrir le fichier.\n{0}").format(error))
                return None
            self.viewers[key] = viewer
        bring_to_front(viewer)
        return viewer

    def compare_pdf(self, i, other=None):
        """The viewer with its side by side view open, on the other PDF if one is given."""
        viewer = self.show_viewer(i)
        if viewer:
            viewer.compare_with(other)
        return viewer

    def open_project(self, path):
        """A temporary workspace over the project, in a window of its own. It runs as its own
        program, because groups and settings are shared by everything in one."""
        path = path.resolve()
        process, started = self.project_windows.get(path, (None, 0))
        if process and process.poll() is None:
            if time.monotonic() - started > 3:  # not the second half of a double click
                QMessageBox.information(self, tr("Projet"), tr("La fenêtre de « {0} » est déjà ouverte.").format(path.name))
            return
        program = [sys.executable] if getattr(sys, "frozen", False) else \
            [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py")]
        try:
            if not path.is_dir():
                raise OSError(tr("Ce dossier n’existe plus."))
            allow_foreground()  # Windows otherwise opens another program's window behind this one
            self.project_windows[path] = subprocess.Popen([*program, "--project", str(path)]), time.monotonic()
        except OSError as error:
            QMessageBox.warning(self, tr("Projet"), tr("Impossible d’ouvrir le projet :\n{0}").format(error))

    def open_in_vscode(self, folder, parent=None):
        command = sources.vscode_command(folder.resolve())
        if not command:
            return QMessageBox.warning(parent or self, "VS Code", tr("VS Code est introuvable sur cet ordinateur."))
        # set when this app was started from VS Code itself: Code would then not open a window
        environment = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
        try:
            allow_foreground()
            subprocess.Popen(command, env=environment)
        except OSError as error:
            QMessageBox.warning(parent or self, "VS Code", tr("Impossible d’ouvrir VS Code :\n{0}").format(error))

    def open_with_system(self, doc):
        """Everything that is not a PDF: the computer's own application, or its file manager."""
        path = doc["path"].resolve()
        if doc["kind"] != filetypes.PROJECT and path.suffix.lower() in filetypes.RUNNABLE:
            question = (tr("« {0} » est un script : l’ouvrir pourrait l’exécuter.\nOuvrir plutôt le dossier qui le "
                    "contient ?").format(path.name))
            if QMessageBox.question(self, tr("Ouverture"), question) != QMessageBox.Yes:
                return
            path = path.parent
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, tr("Ouverture"), tr("Impossible d’ouvrir :\n{0}").format(path))

    def star(self, index):
        """Toggle a favourite while keeping the clicked cover where it is."""
        pair, y = self.pair(index), self.view.visualRect(index).y()
        self.favs ^= {pair[1]}
        self.save_state()
        self.redraw()
        if self.planner_window:
            self.planner_window.fill()
        model = self.view.model()
        for row in range(model.rowCount()):
            other = model.index(row, 0)
            if self.pair(other) == pair:
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() + self.view.visualRect(other).y() - y)
                break

    def toggle_fav(self, doc):
        self.favs ^= {doc["key"]}
        self.save_state()
        self.view.viewport().update()
        if self.planner_window:
            self.planner_window.fill()

    # --- files: clipboard and explorer --------------------------------------------
    def browse(self, folder=None, select=None):
        """The explorer window, on a folder if one is given."""
        if self.explorer_window is None:
            self.explorer_window = explorer.Explorer(self)
        window = self.explorer_window
        bring_to_front(window)
        if folder:
            window.active.navigate(str(folder), select)
        return window

    def show_entry(self, key):
        """Select an entry in the grid, opening its group."""
        if key not in self.number:
            return
        self.clear()
        self.archive_button.setChecked(key in self.archived)
        self.active.update(chain(self.docs[self.number[key]]["levels"][0]))
        self.redraw()
        model = self.view.model()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            pair = self.pair(index)
            if pair and pair[1] == key:
                self.view.selectionModel().setCurrentIndex(index, QItemSelectionModel.ClearAndSelect)
                self.view.scrollTo(index)
                break
        bring_to_front(self)

    def selected_paths(self):
        rows = sorted(self.view.selectedIndexes(), key=lambda x: x.row())
        return list(dict.fromkeys(self.docs[x.data(DOC)]["path"] for x in rows if x.data(DOC) is not None))

    def copy_files(self, chosen=None, cut=False):
        """Put files on the clipboard, for this application or another one."""
        if cut and not modes.visible("organize"):
            return
        paths = [self.docs[i]["path"] for i in chosen] if chosen else self.selected_paths()
        transfer.to_clipboard(list(dict.fromkeys(paths)), cut)

    def cut_changed(self):
        cut = transfer.cut_places()
        if cut == self.cut:
            return
        self.cut = cut
        self.view.viewport().update()
        if self.explorer_window:
            for pane in self.explorer_window.panes:
                pane.files.viewport().update()
                pane.update_status()

    def escape(self):
        """Give up what was cut, else clear the search."""
        if not transfer.cancel_cut():
            self.search.clear()

    def paste_group(self):
        """The group of the current item of the grid, None for the library itself."""
        index = self.view.currentIndex()
        level = (index.data(HEADER) or index.data(LEVEL)) if index.isValid() else None
        return None if not level or level == "autres" or level.startswith("*") else level

    def paste_files(self, level=""):
        """Paste into a group's folder. level "": the group of the current item."""
        level = self.paste_group() if level == "" else level
        paths, cut = transfer.from_clipboard()
        if not paths:
            return QMessageBox.information(self, tr("Coller"), tr("Le presse-papiers ne contient aucun fichier."))
        if not cut and level is None and not self.home:  # the usual import: groups and subjects are asked
            files = [p for p in paths if self.importable(str(p))]
            others = [p for p in paths if p not in files]
            if files:
                self.ask_import(files)
            if others:
                transfer.transfer(self, others, self.lib, fileops.COPY)
            return
        try:
            folder = self.lib / (self.folder_of(level) if level else "")
            folder.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            return QMessageBox.warning(self, tr("Coller"), str(error))
        transfer.paste(self, folder)

    def menu(self, point):
        index = self.view.indexAt(point)
        level = index.data(HEADER)
        if level and level.startswith("*list:"):
            self.list_menu(level[6:], self.view.viewport().mapToGlobal(point + QPoint(4, 4)))
        elif level or not index.isValid():  # a group's title, or empty space
            self.group_menu(level or self.group_at(point), self.view.viewport().mapToGlobal(point + QPoint(4, 4)))
        else:
            menu = QMenu(self)
            self.document_menu(menu, index.data(DOC), [x.data(DOC) for x in self.targets(index)],
                               index in self.view.selectedIndexes(), self)
            group = index.data(LEVEL)
            if group.startswith("*list:") and modes.visible("organize"):
                key = self.docs[index.data(DOC)]["key"]
                menu.addAction(tr("Nombre d’exemplaires…"), lambda: self.set_copies(group[6:], key))
                menu.addAction(tr("Retirer de cette liste"), lambda: (self.lists[group[6:]].remove(key), self.save_state(), self.redraw()))
            menu.exec(self.view.viewport().mapToGlobal(point + QPoint(4, 4)))
            menu.deleteLater()

    def group_at(self, point):
        """The open group whose content covers this point of the grid, "autres" if none."""
        model, level = self.view.model(), "autres"
        for row in self.view.headers:
            index = model.index(row, 0)
            if self.view.visualRect(index).top() > point.y():
                break
            level = index.data(HEADER)
        if level.startswith("*"):
            return "autres"
        return next((x for x in reversed(chain(level)) if x in self.active), "autres")

    def group_actions(self, menu, level):
        """What can be added to a group, or to the library itself for "autres" and "*…"."""
        inside = level != "autres" and not level.startswith("*")
        menu.addAction(tr("Nouveau fichier ici…") if inside else tr("Nouveau fichier…"),
                       lambda: self.new_file(level if inside else "autres"))
        menu.addAction(tr("Nouveau sous-groupe ici…") if inside else tr("Nouveau groupe…"),
                       lambda: self.new_group(level if inside else ""))
        paste = menu.addAction(tr("Coller ici") if inside else tr("Coller dans la bibliothèque"),
                               lambda: self.paste_files(level if inside else None))
        paste.setEnabled(bool(transfer.from_clipboard()[0]))
        if not self.project and (not inside or level in self.level_folders):
            menu.addAction(tr("Parcourir ce dossier"),
                           lambda: self.browse(self.lib / (self.level_folders[level] if inside else "")))
        if inside and modes.visible("organize") and self.can_rename_group(level):
            menu.addAction(tr("Renommer le dossier…"), lambda: self.ask_rename_group(level))

    def group_menu(self, level, position):
        menu = QMenu(self)
        self.group_actions(menu, level)
        menu.exec(position)
        menu.deleteLater()

    def new_group(self, parent="", over=None):
        """Ask for a name, then add the group and its folder. True if it was added."""
        over = over or self
        title = tr("Sous-catégorie de « {0} »").format(label(parent)) if parent else tr("Nouveau groupe")
        name, ok = QInputDialog.getText(over, title, tr("Nom (ou un chemin, ex. : Document/PowerPoint) :"))
        if not ok:
            return False
        before = set(LEVELS)
        problem = workspaces.add_group(name, parent)
        if problem:
            QMessageBox.warning(over, tr("Nouveau groupe"), problem)
            return False
        new = [x for x in LEVELS if x not in before]
        workspaces.make_folders(over, self.lib, new)
        if self.home:
            self.home_folders.update(groups.folder_for(x) for x in new if (self.lib / groups.folder_for(x)).is_dir())
        for level in new:  # open what holds it, so that it can be seen
            self.active.update(chain(level)[:-1])
        self.scan()
        self.redraw()
        workspaces.add_missing_groups(self.year)
        return True

    def ask_rename_group(self, level):
        current = self.level_folders[level].rpartition("/")[2]
        if not FOLDERS["literal"]:
            current = current.replace("_", " ")
        name, ok = QInputDialog.getText(self, tr("Renommer le dossier"), tr("Nouveau nom sur le disque :"), text=current)
        if ok:
            self.rename_group(level, name)

    def list_menu(self, name, position):
        menu = QMenu(self)
        menu.addAction(tr("Imprimer la liste"), lambda: self.print_list(name))
        organize = modes.visible("organize")
        present = [m for m in marks() if organize and any(
            m in doc_marks(self.docs[self.number[k]]) for k in self.lists[name] if k in self.number)]
        if present:
            sub_menu = menu.addMenu(tr("Imprimer un sous-groupe"))
            for mark in present:
                sub_menu.addAction(mark.replace("&", "&&"), lambda m=mark: self.print_list(name, m))
        if organize:
            menu.addAction(tr("Renommer la liste…"), lambda: self.rename_list(name))
            menu.addAction(tr("Réorganiser la liste…"), lambda: self.reorder_list(name))
        if modes.visible("output"):
            menu.addAction(tr("Partager la liste (ZIP)…"), lambda: self.share_list(name))
            menu.addAction(tr("Exporter la liste en un PDF…"), lambda: self.export_list_pdf(name))
            menu.addAction(tr("Exporter le sommaire (CSV, Markdown, HTML)…"),
                           lambda: exports.export_syllabus(self, self, name, self.list_entries(name)))
        if organize:
            menu.addAction(tr("Supprimer la liste"), lambda: self.delete_list(name))
        menu.exec(position)
        menu.deleteLater()

    def document_menu(self, menu, i, chosen, selected, parent):
        """Actions on a document, shared by the library and the planner."""
        organize, projects = modes.visible("organize"), modes.visible("projects")
        actions.add_actions(menu, self, i, chosen, parent)
        menu.addSeparator()
        menu.addAction(tr("Copier\tCtrl+C"), lambda: self.copy_files(chosen))
        if organize:  # cutting is for moving
            menu.addAction(tr("Couper\tCtrl+X"), lambda: self.copy_files(chosen, cut=True))
        if not self.project:
            menu.addAction(tr("Parcourir le dossier"), lambda path=self.docs[i]["path"]: self.browse(path.parent, path.name))
        menu.addSeparator()
        menu.addAction(tr("★ Ajouter ou retirer des favoris"), lambda: (self.toggle_fav(self.docs[i]), self.redraw()))
        menu.addAction(tr("Imprimer la sélection") if selected else tr("Imprimer"),
                       lambda: self.print_paths([self.docs[x]["path"] for x in chosen], parent))
        teaching = modes.teaching()
        if teaching:
            for text, options in ((tr("Imprimer le corrigé"), {"content": "answers"}),
                                  (tr("Imprimer les exercices"), {"content": "exercises"}),
                                  (tr("Imprimer en livret"), {"layout": "book"})):
                menu.addAction(text, lambda o=options: self.print_paths(
                    [self.docs[x]["path"] for x in chosen], parent, **o))
        if modes.visible("search"):
            menu.addAction(tr("Documents similaires"), lambda key=self.docs[i]["key"]: self.show_similar(key, parent))
        if organize:
            menu.addAction(tr("Ajouter à une liste…"), lambda: self.add_to_list(chosen, parent))
        if self.docs[i]["kind"] == filetypes.PROJECT:
            if projects:
                menu.addAction(tr("Ouvrir dans VS Code"), lambda p=self.docs[i]["path"]: self.open_in_vscode(p, parent))
            menu.addAction(tr("Ouvrir le dossier dans l’Explorateur"), lambda d=self.docs[i]: self.open_with_system(d))
        if organize:
            if len(chosen) == 1:
                menu.addAction(tr("Renommer le fichier…"), lambda key=self.docs[i]["key"]: self.ask_rename(key, parent))
            if any(not self.docs[x]["source"] for x in chosen):
                menu.addAction(tr("Ranger dans un groupe (déplacer)…"), lambda: self.choose_group(chosen, parent))
            tag_menu = menu.addMenu(marks_title())
            for mark in marks():
                action = tag_menu.addAction(mark.replace("&", "&&"))
                action.setCheckable(True)
                action.setChecked(all(mark in doc_marks(self.docs[x]) for x in chosen))
                action.triggered.connect(lambda on, m=mark: self.set_mark(chosen, m, on, parent))
            tag_menu.addSeparator()
            tag_menu.addAction(tr("Nouveau marqueur…"), lambda: self.new_mark_for(chosen, parent))
            if len(chosen) > 1:
                menu.addAction(tr("Modifier la sélection ({0} éléments)…").format(len(chosen)),
                               lambda: batch_dialog.edit(self, chosen, parent))
            if batch_dialog.can_undo(self):
                menu.addAction(tr("Annuler une modification groupée…"), lambda: batch_dialog.undo(self, parent))
            if len(chosen) > 1:
                menu.addAction(tr("Renommer en lot ({0} fichiers sur le disque)…").format(len(chosen)),
                               lambda: rename_dialog.edit(self, chosen, parent))
            if rename_dialog.can_undo(self):
                menu.addAction(tr("Annuler un renommage en lot…"), lambda: rename_dialog.undo(self, parent))
        if modes.visible("output"):
            menu.addAction(tr("Exporter la sélection en ZIP…") if selected else tr("Exporter en ZIP…"),
                           lambda: self.share_selection(chosen, parent))
        if organize or (teaching and self.docs[i]["kind"] == filetypes.PDF):
            fields = tr("titre, étiquettes, pages de corrigé") if self.docs[i]["kind"] == filetypes.PDF else tr("titre, étiquettes, notes")
            menu.addAction(tr("Modifier ({0})…").format(fields), lambda: self.edit_document(i, parent))
        if organize:
            menu.addAction(tr("Suivi (dates, lecture, garantie…)"), lambda: (
                trackers.edit(self, i, parent), trackers.badge(self, self.tracked_button)))
        if (projects or teaching) and self.docs[i]["kind"] == filetypes.PDF:
            menu.addAction(tr("Outils PDF…"), lambda: lifecycle.tools(self, i, parent))
        if organize:
            keys = [self.docs[x]["key"] for x in chosen]
            hidden = all(k in self.archived for k in keys)
            menu.addAction(tr("Désarchiver") if hidden else tr("Archiver"),
                           lambda: lifecycle.set_archived(self, keys, not hidden))
            menu.addAction(tr("Mettre à la corbeille…"), lambda: self.trash(
                list(dict.fromkeys(self.docs[x]["path"] for x in chosen)), parent))

    def targets(self, index):
        chosen = self.view.selectedIndexes()
        return sorted(chosen, key=lambda x: x.row()) if index in chosen else [index]

    def save_state(self):
        for name, value in (("favs", sorted(self.favs)), ("recent", self.recent), ("lists", self.lists), ("opens", self.opens), ("copies", self.copies),
                            ("planner", self.planner), ("agenda", self.agenda), ("views", self.views)):
            self.settings.setValue(name, json.dumps(value))
        self.settings.sync()

    def rename_list(self, name):
        new, ok = QInputDialog.getText(self, tr("Renommer"), tr("Nouveau nom :"), text=name)
        new = new.strip()
        if ok and new and new != name:
            if new in self.lists:
                return QMessageBox.warning(self, tr("Renommer"), tr("Une liste porte déjà ce nom."))
            self.lists[new] = self.lists.pop(name)
            self.copies[new] = self.copies.pop(name, {})
            self.save_state()
            self.redraw()

    def delete_list(self, name):
        if QMessageBox.question(self, tr("Supprimer"), tr("Supprimer la liste « {0} » ?").format(name)) == QMessageBox.Yes:
            self.lists.pop(name)
            self.copies.pop(name, None)
            self.save_state()
            self.redraw()

    def backup_data(self):
        return {"favs": sorted(self.favs), "lists": self.lists, "copies": self.copies, "planner": self.planner, "agenda": self.agenda,
                "views": self.views, "students": CFG["students"]}

    def backup(self):
        target = QFileDialog.getSaveFileName(self, tr("Sauvegarder"), "favoris-et-listes.json", "JSON (*.json)")[0]
        if target:
            try:
                Path(target).write_text(json.dumps(self.backup_data(), ensure_ascii=False), encoding="utf-8")
            except OSError as error:
                QMessageBox.warning(self, tr("Sauvegarder"), str(error))

    def restore(self):
        source = QFileDialog.getOpenFileName(self, tr("Restaurer une sauvegarde"), "", "JSON (*.json)")[0]
        if not source:
            return
        try:
            data = read_backup(json.loads(Path(source).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, AttributeError):
            return QMessageBox.warning(self, tr("Restaurer"), tr("Ce fichier n’est pas une sauvegarde valide."))
        box = QMessageBox(QMessageBox.Question, tr("Restaurer"),
                          tr("Fusionner : ajoute la sauvegarde à ce que tu as déjà.\n"
                          "Remplacer : revient exactement à la sauvegarde."), parent=self)
        merge = box.addButton(tr("Fusionner"), QMessageBox.AcceptRole)
        replace = box.addButton(tr("Remplacer"), QMessageBox.DestructiveRole)
        box.addButton(tr("Annuler"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() not in (merge, replace):
            return
        try:  # keep a way back
            safety = self.root / f"sauvegarde-avant-restauration-{time.time_ns()}.json"
            safety.write_text(json.dumps(self.backup_data(), ensure_ascii=False), encoding="utf-8")
        except OSError as error:
            return QMessageBox.warning(self, tr("Restaurer"), tr("Rien n’a été changé.\n{0}").format(error))
        self.apply_backup(data, box.clickedButton() is merge)
        QMessageBox.information(self, tr("Restaurer"), tr("Sauvegarde restaurée.\nL’état précédent est dans :\n{0}").format(safety))

    def apply_backup(self, data, merge):
        """Parts missing from an older backup are left as they are."""
        def joined(old, new):
            return list(dict.fromkeys([*old, *new]))

        if "favs" in data:
            self.favs = set(data["favs"]) | (self.favs if merge else set())
        if "lists" in data:
            lists = dict(self.lists) if merge else {}
            for name, entries in data["lists"].items():
                lists[name] = joined(lists.get(name, []), entries)
            self.lists = lists
        if "copies" in data:
            copies = {k: dict(v) for k, v in self.copies.items()} if merge else {}
            for name, counts in data["copies"].items():
                copies[name] = {**counts, **copies.get(name, {})}
            self.copies = copies
        if "planner" in data:
            planner = {k: dict(v) for k, v in self.planner.items()} if merge else {}
            for monday, days in data["planner"].items():
                week = planner.setdefault(monday, {})
                for day, entries in days.items():
                    week[day] = joined(week.get(day, []), entries)
            self.planner = planner
        if "agenda" in data:
            agenda = dict(self.agenda) if merge else {}
            for monday, week in data["agenda"].items():
                agenda[monday] = merge_week(agenda.get(monday, {}), week)
            self.agenda = agenda
        if "views" in data:
            views = {name: clean_view(view) for name, view in data["views"].items()}
            self.views = {**views, **self.views} if merge else views
        if "students" in data and not merge:
            self.set_setting("students", data["students"])
        self.save_state()
        self.redraw()
        if self.planner_window:
            self.planner_window.fill()

    def apply_theme_auto(self, *_):
        self.apply_theme()

    def system_is_dark(self):
        hints = QApplication.styleHints()
        if hasattr(hints, "colorScheme") and hints.colorScheme() != Qt.ColorScheme.Unknown:
            return hints.colorScheme() == Qt.ColorScheme.Dark
        return self.light.color(QPalette.Window).lightness() < 128

    def apply_theme(self, preview=None):
        name = preview or CFG["theme"]
        if name == "system":
            name = CFG["dark_scheme" if self.system_is_dark() else "light_scheme"]
        self.scheme_name = name if name in scheme_names() else "Clair"
        c = scheme(self.scheme_name)
        self.dark = QColor(c["window"]).lightness() < 128
        QApplication.setStyle(tr("Fusion"))
        palette = QPalette(QColor(c["buttons"]), QColor(c["window"]))
        for role, key in (("Window", "window"), ("WindowText", "text"), ("Text", "text"), ("ButtonText", "text"),
                          ("Base", "field"), ("Button", "buttons"), ("Highlight", "selection"), ("HighlightedText", "text"),
                          ("Midlight", "hover"), ("ToolTipBase", "field"), ("ToolTipText", "text"),
                          ("PlaceholderText", "text"), ("Link", "accent")):
            palette.setColor(getattr(QPalette, role), QColor(c[key]))
        QApplication.setPalette(palette)
        QApplication.instance().setStyleSheet(build_stylesheet(c))
        self.view.viewport().update()
        self.view.update_pinned()
        if self.planner_window:
            self.planner_window.apply_look()

    def toggle_dark(self):
        self.set_setting("theme", "Clair" if self.dark else "Sombre")

    def apply_text(self):
        font = type(self.font_base)(self.font_base)
        if CFG["font"]:
            font.setFamily(CFG["font"])
        if CFG["text"]:
            font.setPointSize(max(7, CFG["text"]))
        QApplication.setFont(font)
        for widget in QApplication.allWidgets():
            if widget.property("fontRole"):
                style_font(widget)
            else:
                widget.setFont(font)
        if self.planner_window:
            self.planner_window.apply_look()

    def apply_appearance(self):
        """Show every appearance setting again, after several of them may have changed."""
        self.apply_theme()
        self.apply_text()
        self.slider.blockSignals(True)
        self.slider.setValue(CFG["size"])
        self.slider.blockSignals(False)
        self.resize_thumbs(CFG["size"])
        self.redraw()

    def build_toolbar(self):
        while self.tools.count():
            self.tools.takeAt(0)
        wanted = [b for b in CFG["buttons"] if b in BUTTONS and modes.visible(modes.BUTTONS.get(b))]
        if "settings" not in wanted:
            wanted.append("settings")
        for key, widget in self.controls.items():
            widget.setVisible(key in wanted)
        for key in wanted:
            self.tools.addWidget(self.controls[key])
        for button in self.teacher_buttons:
            button.setVisible(modes.teaching())
            if modes.teaching():
                self.tools.addWidget(button)
        self.all_button.setVisible(modes.CURRENT["mode"] != "advanced")
        if modes.CURRENT["mode"] != "advanced":
            self.tools.addWidget(self.all_button)
        self.tools.invalidate()
        if self.layout():
            tab_order(self)

    def all_subjects(self):
        """Built-in subjects, those you added and those found in the library."""
        cats = CFG["categories"]
        known = (set(SUBJECT_COLORS) | set(cats.get("subjects", []))) - set(cats.get("removed", []))
        return sorted(known | {x for d in self.docs for x in d["subjects"]} | {"autres"}, key=norm)

    def matching_subject(self, name, but=None):
        return next((x for x in self.all_subjects() if x != but and norm(x) == norm(name)), None)

    def ask_subject_name(self, parent, title, current=""):
        name, ok = QInputDialog.getText(parent, title, tr("Nom de la matière :"), text=current)
        if not ok:
            return None
        if not norm(name):
            QMessageBox.warning(parent, title, tr("Le nom doit contenir des lettres ou des chiffres."))
            return None
        return nfc("_".join(name.replace("_", " ").split()))

    def add_subject(self, parent):
        """Ask for a new subject and save it. Returns its id (existing one if already there), or None."""
        subject = self.ask_subject_name(parent, tr("Nouvelle matière"))
        if not subject:
            return None
        existing = self.matching_subject(subject)
        if existing:
            QMessageBox.information(parent, tr("Nouvelle matière"), tr("La matière « {0} » existe déjà.").format(default_label(existing)))
            return existing
        cats = CFG["categories"]
        subject = next((x for x in cats.get("removed", []) if norm(x) == norm(subject)), subject)
        self.set_setting("categories", {**cats, "subjects": [*cats.get("subjects", []), subject],
                                        "removed": [x for x in cats.get("removed", []) if x != subject]})
        return subject

    def rename_subject(self, parent, old):
        new = self.ask_subject_name(parent, tr("Renommer la matière"), default_label(old))
        if not new or new == old or new == default_label(old).replace(" ", "_"):
            return False
        existing = self.matching_subject(new, but=old)
        if existing:
            question = (tr("« {0} » existe déjà. Fusionner « {1} » avec elle ?").format(default_label(existing), default_label(old)))
            if QMessageBox.question(parent, tr("Fusionner"), question) != QMessageBox.Yes:
                return False
            new = existing
        return self.replace_subject(parent, old, new)

    def delete_subject(self, parent, old):
        used = sum(old in d["subjects"] for d in self.docs)
        question = tr("Supprimer la matière « {0} » ?").format(default_label(old))
        if used:
            question += (tr("\n{0} document(s) l’utilisent. Ceux qui n’ont aucune autre matière iront dans « Autres "
                    "».\nAucun PDF n’est supprimé.").format(used))
        if QMessageBox.question(parent, tr("Supprimer la matière"), question) != QMessageBox.Yes:
            return False
        return self.replace_subject(parent, old, None)

    def replace_subject(self, parent, old, new):
        """Rename (or delete, if new is None) a subject in index.json, modifications.json and the settings."""
        if self.edits is None:
            QMessageBox.warning(parent, tr("Matière"), tr("modifications.json est illisible : corrige-le ou renomme-le."))
            return False

        def swapped(values):
            result = list(dict.fromkeys(new if nfc(x) == nfc(old) else x for x in values))
            result = [x for x in result if x is not None]
            if len(result) > 1:
                result = [x for x in result if x != "autres"]
            return result or ["autres"]

        changes = []
        try:
            for name in ("index.json", "modifications.json"):
                path = self.root / name
                if not path.exists():
                    continue
                data, changed = json.loads(path.read_text(encoding="utf-8")), False
                for entry in data.values():
                    if isinstance(entry, dict) and any(nfc(x) == nfc(old) for x in entry.get("matieres") or []):
                        entry["matieres"], changed = swapped(entry["matieres"]), True
                if changed:
                    changes.append((path, data))
            for path, data in changes:  # back up and write everything before replacing anything
                shutil.copy2(path, path.with_name(f"{path.stem}.backup-{time.time_ns()}.json"))
                path.with_name(path.name + ".tmp").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            for path, _ in changes:
                os.replace(path.with_name(path.name + ".tmp"), path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(parent, tr("Matière"), tr("Modification impossible.\n{0}").format(error))
            return False
        cats = CFG["categories"]
        colors = dict(cats.get("colors", {}))
        if new and new not in self.all_subjects():
            colors[new] = subject_color(old)
        colors.pop(old, None)
        added = [x for x in cats.get("subjects", []) if x not in (old, new)] + ([new] if new else [])
        removed = [x for x in cats.get("removed", []) if x not in (old, new)] + [old]
        swap = lambda values: list(dict.fromkeys(new if x == old else x for x in values if new or x != old))
        for view in self.views.values():
            view["subjects"] = swap(view["subjects"])
        self.filters.subjects = set(swap(self.filters.subjects))
        self.save_state()
        self.scan()  # before saving settings, which redraws the library
        self.set_setting("categories", {**cats, "colors": colors, "subjects": added, "removed": removed})
        self.redraw()
        return True

    def edit_categories(self, parent):
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr("Catégories"))
        dialog.resize(560, 680)
        outer, tabs = QVBoxLayout(dialog), QTabWidget()
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(10)
        outer.addWidget(tabs)
        pages = []
        for title in (tr("Arborescence"), tr("Matières") if workspaces.is_teacher() else tr("Étiquettes")):
            page = QWidget()
            pages.append(QVBoxLayout(page))
            pages[-1].setSpacing(10)
            tabs.addTab(page, title)
        layout, subject_layout = pages
        layout.addWidget(QLabel(tr("Décocher pour masquer, glisser pour déplacer, double-cliquer pour renommer. "
                                "Cliquer dans la colonne Couleur pour changer une seule couleur."), wordWrap=True))
        palettes = QComboBox()
        palettes.addItem(tr("Colorer tous les groupes d’un coup…"), None)
        for name in PALETTES:
            palettes.addItem(tr(name), name)
        palettes.addItem(tr("Une seule couleur pour tous…"), "one")
        palettes.addItem(tr("Retirer toutes les couleurs"), "none")
        layout.addWidget(palettes)
        items = CategoryTree()
        layout.addWidget(items)
        subject_layout.addWidget(QLabel(tr("Matières : clique pour renommer, changer la couleur ou supprimer."), wordWrap=True))
        grid, swatches = QGridLayout(), {}
        grid.setSpacing(6)
        subject_layout.addLayout(grid)
        new_subject = QPushButton(tr("Ajouter une matière…"), autoDefault=False)
        subject_layout.addWidget(new_subject)
        subject_layout.addStretch()

        def levels_shown():
            return sorted(set(LEVELS) | {l for d in self.docs for l in d["levels"]}, key=order)

        def fill():
            items.fill(levels_shown(), CFG["categories"].get("hidden", []))
            subjects = self.all_subjects()
            for subject in [x for x in swatches if x not in subjects]:
                button = swatches.pop(subject)
                grid.removeWidget(button)
                button.hide()
                button.deleteLater()
            for n, subject in enumerate(subjects):
                if subject not in swatches:
                    swatches[subject] = button = QPushButton(default_label(subject), autoDefault=False)
                    menu = QMenu(button)
                    menu.addAction(tr("Couleur…"), lambda x=subject: pick(x))
                    if subject != "autres":
                        menu.addAction(tr("Renommer…"), lambda x=subject: self.rename_subject(dialog, x) and fill())
                        menu.addAction(tr("Supprimer…"), lambda x=subject: self.delete_subject(dialog, x) and fill())
                    button.setMenu(menu)
                button = swatches[subject]
                grid.removeWidget(button)  # a new subject shifts the others
                grid.addWidget(button, n // 2, n % 2)
                button.setStyleSheet(f"text-align: left; border-left: 16px solid {subject_color(subject)}; padding: 6px 10px")

        def changed(*_):
            rows = items.rows()
            for level, text, _ in rows:  # an edited group that has a folder renames it
                if text and text != label(level).split(SEP)[-1] and self.can_rename_group(level):
                    self.rename_group(level, text, dialog)
                    return fill()
            names = {level: text for level, text, _ in rows
                     if text not in ("", default_label(level.split(SEP)[-1]))}
            if FOLDERS["literal"]:
                names = {}
            self.set_setting("categories", {**CFG["categories"], "names": names,
                             "order": [level for level, _, _ in rows],
                             "hidden": [level for level, _, shown in rows if not shown]})
            items.refresh()

        def set_level_colors(colors):
            self.set_setting("categories", {**CFG["categories"], "level_colors": colors})
            items.refresh()

        def recolor(n):
            choice = palettes.itemData(n)
            palettes.setCurrentIndex(0)
            if choice == "none":
                set_level_colors({})
            elif choice == "one":
                color = QColorDialog.getColor(QColor("#2f80ed"), dialog, tr("Couleur de tous les groupes"))
                if color.isValid():
                    set_level_colors({level: color.name() for level in levels_shown()})
            elif choice:
                set_level_colors(palette_colors(choice, [level for level, _, _ in items.rows()]))

        def pick_level(item, column):
            if column != 1:
                return
            level = item.data(0, Qt.UserRole)
            color = QColorDialog.getColor(QColor(level_color(level) or "#808080"), dialog, label(level))
            if color.isValid():
                set_level_colors({**CFG["categories"].get("level_colors", {}), level: color.name()})

        def print_tree():
            found = {level: sum(any(level in chain(x) for x in d["levels"]) for d in self.docs)
                     for level, _, _ in items.rows()}
            print_schedule(dialog, tree_html(items.rows(), found), QPageLayout.Portrait)

        def pick(subject):
            color = QColorDialog.getColor(QColor(subject_color(subject)), dialog, default_label(subject))
            if color.isValid():
                colors = {**CFG["categories"].get("colors", {}), subject: color.name()}
                self.set_setting("categories", {**CFG["categories"], "colors": colors})
                fill()

        def add():
            if self.add_subject(dialog):
                fill()
        new_subject.clicked.connect(add)

        def reset():  # names, order, colours and hidden levels; subjects are kept
            self.set_setting("categories", {k: v for k, v in CFG["categories"].items() if k in ("subjects", "removed", "marks")
                                           and (v or k == "marks")})
            fill()
        buttons = QDialogButtonBox(QDialogButtonBox.Reset | QDialogButtonBox.Close)
        printing = buttons.addButton(tr("Imprimer l’arborescence…"), QDialogButtonBox.ActionRole)
        printing.setAutoDefault(False)
        printing.clicked.connect(lambda _: print_tree())
        buttons.button(QDialogButtonBox.Reset).setText(tr("Réinitialiser"))
        buttons.button(QDialogButtonBox.Reset).clicked.connect(reset)
        buttons.rejected.connect(dialog.reject)
        add = QPushButton(tr("Ajouter un groupe…"), autoDefault=False)
        add_child = QPushButton(tr("Ajouter une sous-catégorie…"), autoDefault=False)

        def add_group(parent=""):
            if not self.new_group(parent, dialog):
                return
            fill()
            if CFG["categories"].get("order"):  # keep a custom order, with the new group in it
                changed()
        def add_sub():
            item = items.currentItem()
            if not item:
                return QMessageBox.information(dialog, tr("Sous-catégorie"), tr("Sélectionne d’abord la catégorie parente."))
            add_group(item.data(0, Qt.UserRole))
        add.clicked.connect(lambda _: add_group())
        add_child.clicked.connect(lambda _: add_sub())
        layout.addWidget(add)
        layout.addWidget(add_child)
        outer.addWidget(buttons)
        fill()
        items.itemChanged.connect(changed)
        items.moved.connect(changed)
        items.itemClicked.connect(pick_level)
        palettes.activated.connect(recolor)
        dialog.exec()
        dialog.deleteLater()

    def edit_colors(self, parent):
        before, renames = CFG["schemes"], []
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr("Couleurs"))
        layout, names, warning = QVBoxLayout(dialog), QComboBox(), QLabel(wordWrap=True)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(names)
        grid, swatches = QGridLayout(), {}
        grid.setSpacing(6)
        layout.addLayout(grid)

        def show(name=None):
            name = name or names.currentText()
            names.blockSignals(True)
            names.clear()
            names.addItems(scheme_names())
            names.setCurrentText(name)
            names.blockSignals(False)
            colors = scheme(name)
            for key, button in swatches.items():
                button.setText(colors[key])
                ink = "#000000" if contrast(colors[key], "#000000") > contrast(colors[key], "#ffffff") else "#ffffff"
                button.setStyleSheet(f"background:{colors[key]};color:{ink};border-radius:6px;padding:6px 10px")
            hard = [COLORS[k] for k in ("window", "buttons", "field", "header", "hover", "selection")
                    if contrast(colors["text"], colors[k]) < 4.5]
            if contrast(colors["star"], colors["buttons"]) < 3:
                hard.append(tr("Étoile favori"))
            warning.setText(tr("⚠ Difficile à lire sur : ") + ", ".join(hard) if hard else "")
            self.apply_theme(preview=name)

        def store(name, colors):
            CFG["schemes"] = {**CFG["schemes"], name: colors}
            show(name)

        def pick(key):
            name = names.currentText()
            color = QColorDialog.getColor(QColor(scheme(name)[key]), dialog, COLORS[key])
            if color.isValid():
                store(name, {**scheme(name), key: color.name()})

        def ask(default):
            name, ok = QInputDialog.getText(dialog, tr("Schéma"), tr("Nom :"), text=default)
            name = name.strip()
            if ok and name in scheme_names() + ["system"]:
                QMessageBox.warning(dialog, tr("Schéma"), tr("Ce nom est déjà utilisé."))
            elif ok:
                return name

        def add(source):
            name = ask(tr("Mon schéma"))
            if name:
                store(name, scheme(source))

        def remove(rename):
            old = names.currentText()
            if old in BUILTIN:
                return QMessageBox.information(dialog, tr("Schéma"), tr("Les schémas intégrés ne peuvent être ni renommés ni supprimés."))
            new = ask(old) if rename else None
            if rename and not new:
                return
            if not rename and QMessageBox.question(dialog, tr("Supprimer"), tr("Supprimer « {0} » ?").format(old)) != QMessageBox.Yes:
                return
            others = {k: v for k, v in CFG["schemes"].items() if k != old}
            CFG["schemes"] = {**others, new: scheme(old)} if new else others
            renames.append((old, new))
            show(new or "Clair")

        def reset():
            CFG["schemes"] = {k: v for k, v in CFG["schemes"].items() if k != names.currentText() or k not in BUILTIN}
            show()

        def export():
            name = names.currentText()
            target = QFileDialog.getSaveFileName(dialog, tr("Exporter"), "schema.json", "JSON (*.json)")[0]
            if target:
                try:
                    Path(target).write_text(json.dumps({"name": name, "colors": scheme(name)}, ensure_ascii=False), encoding="utf-8")
                except OSError as error:
                    QMessageBox.warning(dialog, tr("Exporter"), str(error))

        def load():
            source = QFileDialog.getOpenFileName(dialog, tr("Importer"), "", "JSON (*.json)")[0]
            if not source:
                return
            try:
                data = json.loads(Path(source).read_text(encoding="utf-8"))
                base, colors = str(data["name"]), {k: QColor(data["colors"][k]) for k in COLORS}
                if not all(c.isValid() for c in colors.values()):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError):
                return QMessageBox.warning(dialog, tr("Importer"), tr("Fichier de schéma non valide."))
            name, n = base, 2
            while name in scheme_names() + ["system"]:
                name, n = f"{base} ({n})", n + 1
            store(name, {k: c.name() for k, c in colors.items()})

        for i, (key, text) in enumerate(COLORS.items()):
            swatches[key] = QPushButton(autoDefault=False)
            swatches[key].clicked.connect(lambda _, k=key: pick(k))
            grid.addWidget(QLabel(text), i, 0)
            grid.addWidget(swatches[key], i, 1)
        actions = QGridLayout()
        actions.setSpacing(6)
        for i, (text, action) in enumerate(((tr("Ajouter"), lambda: add("Clair")), (tr("Dupliquer"), lambda: add(names.currentText())),
                                            (tr("Renommer"), lambda: remove(True)), (tr("Supprimer"), lambda: remove(False)),
                                            (tr("Couleurs d’origine"), reset), (tr("Importer…"), load), (tr("Exporter…"), export))):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            actions.addWidget(button, i // 3, i % 3)
        layout.addWidget(warning)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        names.currentTextChanged.connect(lambda name: show(name))
        show(self.scheme_name)
        if dialog.exec() == QDialog.Accepted:
            appearance.save_value(self.settings, "schemes", CFG["schemes"])
            appearance.rename_schemes([(old, new) for old, new in renames if old not in CFG["schemes"]])
            appearance.load(self.settings)
        else:
            CFG["schemes"] = before
        self.apply_theme()
        dialog.deleteLater()

    def set_setting(self, key, value):
        if CFG[key] == value:
            return
        CFG[key] = value
        if key in appearance.ALL:
            appearance.save_value(self.settings, key, value)
        else:
            appearance.save_cfg(self.settings)
        if key in ("theme", "light_scheme", "dark_scheme", "schemes"):
            self.apply_theme()
        elif key == "buttons":
            self.build_toolbar()
        elif key == "shortcuts":
            for action, shortcut in self.shortcuts.items():
                shortcut.setKey(keys(action))
            return
        elif key == "categories":
            for n in range(self.year.count()):
                if self.year.itemData(n) in LEVELS:
                    self.year.setItemText(n, label(self.year.itemData(n)))
            self.filters.rebuild()  # subject names, colours and tags
            self.redraw()
        elif key in ("titles", "lines", "bold"):
            self.redraw()
            self.view.doItemsLayout()
        elif key in ("text", "font"):
            self.apply_text()
        elif key == "students":
            self.students.setValue(value)
            return
        elif key == "size":
            self.slider.setValue(value)
            self.resize_thumbs(value)
        elif key == "sort":
            self.sort.setCurrentIndex(self.sort.findData(value))
        elif key == "library":
            QTimer.singleShot(0, self, self.switch_library)
            return
        elif key in ("scope", "folders", "excluded"):
            self.auto_sources = True
            self.start_source_scan()
        elif key == "ocr" and value:  # redo documents that had no text
            names = [r[0] for r in self.db.execute(
                "SELECT name FROM files WHERE failed = 0 AND name NOT IN (SELECT name FROM pages WHERE trim(body) <> '')")]
            for name in names:
                self.forget(name)
            self.db.commit()
            self.scan()
        self.redraw()

    def switch_library(self):
        if self.home:
            return  # this workspace is always the user folder
        folder = Path(CFG["library"]) if CFG["library"] else self.start_folder
        if find_root(folder) is None:
            QMessageBox.warning(self, tr("Bibliothèque"), tr("Ce dossier n’a pas index.json et bibliothèque."))
            return
        if workspaces.used_elsewhere(find_root(folder)):
            QMessageBox.warning(self, tr("Bibliothèque"), tr("Un autre espace utilise déjà ce dossier."))
            self.set_setting("library", "")
            return
        if not actions.close_editors(self):
            return
        touring = self.set_tutorial_aside()
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QDialog) and widget is not self.tutorial:
                widget.close()
        self.close()
        QApplication.instance().window = window = Library(find_root(folder))
        window.start_folder = self.start_folder
        window.show()
        if touring:
            tutorial.show(window)

    def choose_space(self):
        key = self.space.currentData()
        if not actions.close_editors(self):
            return self.space.setCurrentIndex(max(0, self.space.findData(workspaces.current())))
        if not key and not workspaces.manage(self):
            self.space.setCurrentIndex(max(0, self.space.findData(workspaces.current())))
            return
        if key:
            workspaces.registry().setValue("current", key)
        self.reopen()

    def choose_user(self):
        name = self.user.currentData()
        if name != workspaces.current_user() and not actions.close_editors(self):
            return self.user.setCurrentIndex(self.user.findData(workspaces.current_user()))
        if name:
            if name == workspaces.current_user():
                return
            workspaces.registry().setValue("user", name)
        else:
            name, ok = QInputDialog.getText(self, tr("Nouvel utilisateur"), tr("Nom :"))
            problem = workspaces.add_user(name) if ok else None
            if problem:
                QMessageBox.warning(self, tr("Nouvel utilisateur"), problem)
            if not ok or problem:
                return self.user.setCurrentIndex(self.user.findData(workspaces.current_user()))
        self.reopen()

    def reopen(self):
        """Replace the window with the one of the current user and workspace."""
        touring = self.set_tutorial_aside()
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QDialog) and widget is not self.tutorial:
                widget.close()
        self.close()  # saves where the window was opened from
        QApplication.instance().window = window = open_window(Path("."))
        window.show()
        if touring:
            tutorial.show(window)

    def set_tutorial_aside(self):
        """Hide an open tutorial before this window is replaced. True if the new one should show it."""
        if self.tutorial:
            self.tutorial.hide()
        return bool(self.tutorial)

    def manage_spaces(self):
        self.space.setCurrentIndex(self.space.findData(""))
        QTimer.singleShot(0, self, self.choose_space)

    def reindex(self):
        """Read every listed file again. Each keeps its text until the new one is ready, and
        files that can't be reached now keep theirs."""
        self.stop_indexing()
        again = [(d["key"],) for d in self.docs if self.readable(d)]
        try:
            self.db.executemany("UPDATE files SET mtime=-1, hash=NULL WHERE name=?", again)
            self.db.executemany("DELETE FROM ocr WHERE name=?", again)
            self.db.commit()
        except sqlite3.OperationalError:
            self.db.rollback()
            return QMessageBox.warning(self, "Index", tr("L’index est occupé. Réessaie dans un instant."))
        self.scan()
        self.redraw()

    def clear_cache(self):
        question = tr("Effacer les vignettes et l’index ? Les fichiers, favoris et listes sont conservés.")
        if QMessageBox.question(self, tr("Vider le cache"), question) != QMessageBox.Yes:
            return
        for png in self.cache.glob("*.png"):
            if re.fullmatch(r".*\.\d{12,}(\.ext)?\.png", png.name):
                png.unlink(missing_ok=True)
        self.pixmaps.clear()
        self.project_cards.clear()
        self.no_picture.clear()
        self.reindex()

    def open_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Paramètres"))
        dialog.resize(640, 480)
        layout, tabs, forms = QVBoxLayout(dialog), QTabWidget(), {}
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(tabs)
        loaders = []
        page = QWidget()
        QVBoxLayout(page).addWidget(choice := modes.Choice())
        page.layout().addWidget(language_row())
        page.layout().addStretch()
        tabs.addTab(page, "Interface")
        shown_rows, extras, shortcut_rows = {}, [], []  # what each setting and button needs to be shown
        look_boxes, look_buttons = {}, []  # the per-workspace choices of the appearance
        pages = {}  # tab name: what the tab holds

        def reload():
            for load in loaders:
                load()
            for key, box in look_boxes.items():
                box.blockSignals(True)
                box.setChecked(key in appearance.overrides(self.settings))
                box.blockSignals(False)
            if look_buttons:
                look_buttons[0].setEnabled(bool(appearance.overrides(self.settings)))

        def change_look(change, *args):
            change(self.settings, *args)
            self.apply_appearance()
            reload()
        for tab, key, text, _, choices in SETTINGS:
            if tab not in forms:
                page = QWidget()
                form = QFormLayout(page)
                form.setContentsMargins(14, 14, 14, 14)
                form.setVerticalSpacing(10)
                forms[tab], pages[tab] = form, page
                form.setRowWrapPolicy(QFormLayout.WrapLongRows)
                pages[tab] = QScrollArea(widgetResizable=True)  # long, and longer with a large text
                pages[tab].setObjectName("plain")
                pages[tab].setWidget(page)
                tabs.addTab(pages[tab], tr(tab))
                if tab == "Apparence":
                    note = tr("Apparence globale : ces réglages valent pour tous les espaces de travail.")
                    if not self.project:
                        note += (tr(" Coche « Cet espace seulement » pour qu’un réglage ne change que l’espace « {0} ».").format(self.space.currentText()))
                    form.addRow(QLabel(note, wordWrap=True))
            if choices is bool:
                widget = QCheckBox()
                loaders.append(lambda w=widget, k=key: w.setChecked(CFG[k]))
                loaders[-1]()
                widget.toggled.connect(lambda v, k=key: self.set_setting(k, v))
            elif choices == "folder":
                widget = QPushButton(CFG[key] or tr("Choisir…"), autoDefault=False)

                def choose(_, k=key, button=widget):
                    folder = QFileDialog.getExistingDirectory(dialog, tr("Dossier de la bibliothèque"))
                    if folder and find_root(Path(folder)) is None:
                        QMessageBox.warning(dialog, tr("Bibliothèque"), tr("Ce dossier n’a pas index.json et bibliothèque."))
                    elif folder:
                        button.setText(folder)
                        self.set_setting(k, folder)
                widget.clicked.connect(choose)
                loaders.append(lambda w=widget, k=key: w.setText(CFG[k] or tr("Choisir…")))
            elif isinstance(choices, tuple):
                widget = QSpinBox(minimum=choices[0], maximum=choices[1])
                loaders.append(lambda w=widget, k=key: w.setValue(CFG[k]))
                loaders[-1]()
                widget.valueChanged.connect(lambda v, k=key: self.set_setting(k, v))
            elif choices in ("folders", "excluded"):
                widget = QWidget()
                column, listed = QVBoxLayout(widget), QListWidget()
                column.setContentsMargins(0, 0, 0, 0)
                column.addWidget(listed)
                row = QHBoxLayout()
                column.addLayout(row)

                def fill(w=listed, k=key):
                    w.clear()
                    w.addItems(CFG[k])

                def add(_, f=fill, k=key):
                    title = tr("Ajouter un dossier à analyser") if k == "folders" else tr("Exclure un dossier de l’analyse")
                    folder = QFileDialog.getExistingDirectory(dialog, title)
                    if folder and sources.canonical(folder) not in CFG[k]:
                        self.set_setting(k, [*CFG[k], sources.canonical(folder)])
                        f()

                def remove(_, w=listed, f=fill, k=key):
                    if w.currentItem():  # only the list changes: no file is touched
                        self.set_setting(k, [x for x in CFG[k] if x != w.currentItem().text()])
                        f()
                for name, action in ((tr("Ajouter un dossier…"), add), (tr("Retirer de la liste"), remove)):
                    button = QPushButton(name, autoDefault=False)
                    button.clicked.connect(action)
                    row.addWidget(button)
                fill()
                loaders.append(fill)
            elif choices == "editor":
                widget = QPushButton(tr("Modifier les couleurs…"), autoDefault=False)

                def edit(_):
                    self.edit_colors(dialog)
                    for load in loaders:
                        load()
                widget.clicked.connect(edit)
            elif choices == "apps":
                widget = QPushButton(tr("Modifier…"), autoDefault=False)
                widget.clicked.connect(lambda _: route_dialogs.edit_routes(self, dialog))
            elif choices == "categories":
                widget = QPushButton(tr("Modifier…"), autoDefault=False)
                widget.clicked.connect(lambda _: self.edit_categories(dialog))
            elif choices == "shortcuts":
                widget = QWidget()
                rows, edits = QFormLayout(widget), {}

                def fill(e=edits):
                    for action, edit in e.items():
                        edit.setKeySequence(keys(action))

                def assign(action, edit):
                    chosen = edit.keySequence()
                    chosen = QKeySequence(chosen[0]) if chosen.count() else chosen
                    text = chosen.toString(QKeySequence.PortableText)
                    problem = shortcut_problem(action, text)
                    if problem:
                        QMessageBox.warning(dialog, tr("Raccourci"), problem)
                    else:
                        self.set_setting("shortcuts", {**CFG["shortcuts"], action: text})
                    edit.setKeySequence(keys(action))
                    edit.clearFocus()
                for action, (name, _) in ACTIONS.items():
                    edits[action] = edit = QKeySequenceEdit()
                    edit.editingFinished.connect(lambda a=action, w=edit: assign(a, w))
                    rows.addRow(name, edit)
                restore = QPushButton(tr("Raccourcis par défaut"), autoDefault=False)

                def defaults(_, f=fill):
                    self.set_setting("shortcuts", {})
                    f()
                restore.clicked.connect(defaults)
                rows.addRow(restore)
                shortcut_rows.append((rows, edits["export"]))
                fill()
                loaders.append(fill)
            elif choices == "buttons":
                widget = buttons_list = QListWidget(dragDropMode=QListWidget.InternalMove, minimumHeight=260)

                def fill(w=widget):
                    w.blockSignals(True)
                    w.clear()
                    for name in CFG["buttons"] + [b for b in BUTTONS if b not in CFG["buttons"]]:
                        if not modes.visible(modes.BUTTONS.get(name)):
                            continue
                        item = QListWidgetItem(BUTTONS.get(name, name), w)
                        item.setData(Qt.UserRole, name)
                        if name != "settings":
                            item.setCheckState(Qt.Checked if name in CFG["buttons"] else Qt.Unchecked)
                    w.blockSignals(False)

                def changed(*_, w=widget):
                    items = [w.item(i) for i in range(w.count())]
                    chosen = [x.data(Qt.UserRole) for x in items
                              if x.data(Qt.UserRole) == "settings" or x.checkState() == Qt.Checked]
                    self.set_setting("buttons", modes.merge_buttons(CFG["buttons"], chosen))
                fill()
                loaders.append(fill)
                widget.itemChanged.connect(changed)
                widget.model().rowsMoved.connect(changed)
            else:
                widget = QComboBox()

                def fill(w=widget, k=key, c=choices):
                    w.blockSignals(True)
                    w.clear()
                    if c in ("theme", "scheme"):
                        pairs = ([(tr("Système"), "system")] if c == "theme" else []) + [(tr(n) if n in BUILTIN else n, n) for n in scheme_names()]
                    elif c == "font":
                        pairs = [(tr("Système"), "")] + [(n, n) for n in QFontDatabase.families()]
                    else:
                        pairs = c
                    for label_, value in pairs:
                        w.addItem(label_, value)
                    w.setCurrentIndex(w.findData(CFG[k]))
                    w.blockSignals(False)
                fill()
                loaders.append(fill)
                widget.currentIndexChanged.connect(lambda _, w=widget, k=key: self.set_setting(k, w.currentData()))
            widget.setObjectName(key)
            row_widget = widget
            if key in appearance.KEYS and not self.project:
                row_widget = QWidget()
                line = QHBoxLayout(row_widget)
                line.setContentsMargins(0, 0, 0, 0)
                line.addWidget(widget, 1)
                look_boxes[key] = box = QCheckBox(tr("Cet espace seulement"))
                box.setObjectName(f"local_{key}")
                box.setChecked(key in appearance.overrides(self.settings))
                box.toggled.connect(lambda on, k=key: change_look(appearance.set_override, k, on))
                line.addWidget(box)
            forms[tab].addRow(text, row_widget)
            shown_rows[key] = forms[tab], row_widget
        for text, action in ((tr("Vérifier la santé de la bibliothèque…"), lambda: health_dialog.show(self)), (tr("Chercher les doublons…"), self.show_duplicates), (tr("Nettoyer les téléchargements…"), lambda: cleanup_dialog.show(self)), (tr("Faire / refaire l’indexation…"), self.build_index), (tr("Supprimer l’index…"), self.delete_index), (tr("Synonymes de recherche…"), self.edit_synonyms), *([] if self.project else [(tr("Espaces de travail…"), self.manage_spaces)]), (tr("Vider le cache…"), self.clear_cache)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(action)
            forms["Bibliothèque"].addRow(button)
            if action in (self.show_duplicates, self.edit_synonyms):
                extras.append((button, "search"))
        controller = getattr(QApplication.instance(), "hotkey", None)  # none in a project window
        if controller and hotkey.supported():
            button = QPushButton(tr("Raccourci de recherche global (Windows)…"), autoDefault=False)
            button.clicked.connect(lambda _: globalsearch.Choice(controller, dialog).exec())
            forms["Recherche"].addRow(button)
        formats = QPushButton(tr("Formats et outils facultatifs…"), autoDefault=False)
        formats.clicked.connect(lambda _: guide.show(dialog))
        forms["Bibliothèque"].addRow(formats)
        if not self.project:
            explorer = QPushButton(tr("Intégration à l’Explorateur de fichiers…"), autoDefault=False)
            explorer.clicked.connect(lambda _: shell.Integration(dialog).exec())
            forms["Ouverture"].addRow(explorer)

            def to_all():
                question = (tr("Donner à tous les espaces l’apparence affichée ici ?\n"
                            "Les réglages propres aux autres espaces seront retirés."))
                if QMessageBox.question(dialog, tr("Apparence"), question) == QMessageBox.Yes:
                    change_look(appearance.apply_to_all)
            for name, text, action in (("reset_look", tr("Revenir à l’apparence globale"),
                                        lambda: change_look(appearance.reset)),
                                       ("look_to_all", tr("Appliquer cette apparence à tous les espaces"), to_all)):
                button = QPushButton(text, autoDefault=False)
                button.setObjectName(name)
                button.clicked.connect(lambda _, a=action: a())
                forms["Apparence"].addRow(button)
                look_buttons.append(button)
            look_buttons[0].setEnabled(bool(appearance.overrides(self.settings)))
        forms["Indexation"].addRow(QLabel(tesseract_status(), wordWrap=True))
        forms["Indexation"].addRow(QLabel(tr("Index actuel : {0}").format(megabytes(self.index_size()))))

        look = pages["Apparence"]  # as wide as its rows: only the height scrolls
        look.setMinimumWidth(look.widget().minimumSizeHint().width() + look.verticalScrollBar().sizeHint().width())

        def show_rows():
            for key, (form, widget) in shown_rows.items():
                form.setRowVisible(widget, modes.visible(modes.SETTINGS.get(key)))
            for form, widget in shortcut_rows:
                form.setRowVisible(widget, modes.visible("output"))
            for button, feature in extras:
                button.setVisible(modes.visible(feature))
            for tab, form in forms.items():
                shown = any(modes.visible(modes.SETTINGS.get(key)) for name, key, *_ in SETTINGS if name == tab)
                tabs.setTabVisible(tabs.indexOf(pages[tab]), shown)

        def change_mode(mode, features):
            self.set_mode(mode, features)
            show_rows()
            reload()
        choice.changed = change_mode
        show_rows()

        def reset():
            for key, value in DEFAULTS.items():
                if not modes.visible(modes.SETTINGS.get(key)):  # hidden settings are left as they are
                    continue
                if key in ("folders", "excluded"):  # keep the lists; the default scope ignores them
                    continue
                if key in appearance.overrides(self.settings):  # this workspace follows the global one again
                    appearance.set_override(self.settings, key, False)
                if key == "schemes":  # keep personal schemes, restore built-in colours
                    value = {k: v for k, v in CFG[key].items() if k not in BUILTIN}
                elif key == "categories":
                    value = {k: v for k, v in CFG[key].items() if k in ("subjects", "removed", "marks") and (v or k == "marks")}
                self.set_setting(key, value)
            self.apply_appearance()
            reload()
        buttons = QDialogButtonBox(QDialogButtonBox.RestoreDefaults | QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.RestoreDefaults).setText(tr("Valeurs par défaut"))
        buttons.button(QDialogButtonBox.RestoreDefaults).setToolTip(
            tr("Rétablit les valeurs par défaut, y compris l’apparence globale de tous les espaces"))
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(reset)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def detach_preview(self):
        if self.preview_window:
            return bring_to_front(self.preview_window)
        self.preview_window = window = PreviewWindow(self)
        window.layout().addWidget(self.panel)
        self.panel.show()
        self.detach_button.setText(tr("Rattacher ↙"))
        self.previewed = None
        bring_to_front(window)

    def attach_preview(self):
        window, self.preview_window = self.preview_window, None
        if not window:
            return
        self.main_split.addWidget(self.panel)
        self.panel.show()
        self.detach_button.setText(tr("Détacher ↗"))
        self.previewed = None
        self.preview_delay.start()
        window.close()
        window.deleteLater()

    def toggle_panel(self):
        if self.preview_window:  # hiding a detached preview also brings it home
            self.preview_window.close()
        self.panel.setVisible(self.panel.isHidden())
        self.previewed = None
        self.preview_delay.start()

    def current_changed(self, index, _=None):
        i = index.data(DOC) if index.isValid() else None
        if i is not None and i < len(self.docs):
            self.preview_key = self.docs[i]["key"]
        self.preview_delay.start()

    def show_preview(self):
        if self.panel.isHidden():
            return
        # by key, not by current item: rebuilding the grid drops the current item
        i = self.number.get(self.preview_key)
        doc = self.docs[i] if i is not None and i < len(self.docs) else None
        state = doc and (doc["png"], self.image_marks(doc))
        if doc and state == self.previewed:
            return
        width = 240
        if self.preview_window:  # larger pages in a window of its own
            width = max(240, min(800, self.panel_scroll.viewport().width() - 50))
        content, ok = self.preview_widget(doc, tr("Clique sur un document. Double-clic pour l’ouvrir."), width)
        self.previewed = state if doc and ok else None
        self.panel_scroll.setWidget(content)

    def preview_widget(self, doc, empty, page_width=240):
        """Title and first pages of a document. Returns (widget, False if the PDF couldn't be read)."""
        content, ok = QWidget(), True
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        title = QLabel(doc["title"] if doc else empty, wordWrap=True, textFormat=Qt.PlainText)
        style_font(title, "title")
        layout.addWidget(title)
        if doc:
            layout.addWidget(actions.buttons(self, doc))
            about = quickview.message(quickview.details(doc))
            about.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(about)
            if modes.visible("search"):
                related = QPushButton(tr("Documents similaires"), autoDefault=False)
                related.clicked.connect(lambda _, key=doc["key"]: self.show_similar(key, related.window()))
                layout.addWidget(related)
            if doc["source"]:
                layout.addWidget(QLabel(tr("Source : {0}").format(doc['path'].parent), wordWrap=True, textFormat=Qt.PlainText))
            if doc["kind"] != filetypes.PDF:
                kind = tr("Projet") if doc["kind"] == filetypes.PROJECT else filetypes.KINDS[doc["kind"]][0]
                layout.addWidget(QLabel(kind))
                if note := self.image_note(doc):
                    layout.addWidget(quickview.message(note))
                shown = quickview.body(doc, page_width, actions.editor_opener(self, doc), self.image_marks(doc))
                shown.setMinimumHeight(360)
                layout.addWidget(shown, 1)
                return content, True
            try:
                with pymupdf.open(doc["path"]) as pdf:
                    widths = [pdf[n].rect.width for n in range(min(3, len(pdf)))]
                for n, width in enumerate(widths):
                    image = page_image(doc["path"], n, int(72 * max(500, page_width) / width), False)
                    page = QLabel(alignment=Qt.AlignCenter)
                    page.setPixmap(QPixmap.fromImage(image).scaledToWidth(page_width, Qt.SmoothTransformation))
                    page.setStyleSheet("border: 1px solid rgba(128,128,128,0.25); border-radius: 6px; padding: 4px;")
                    layout.addWidget(page)
            except Exception:
                ok = False
                layout.addWidget(QLabel(tr("Aperçu impossible pour le moment.")))
        layout.addStretch()
        return content, ok

    def reorder_list(self, name):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Glisse les documents : {0}").format(name))
        dialog.resize(450, 500)
        items = QListWidget()
        items.setDragDropMode(QListWidget.InternalMove)
        for key in self.lists[name]:
            items.addItem(key)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(items)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            self.lists[name] = [items.item(r).text() for r in range(items.count())]
            self.save_state()
            self.redraw()
        dialog.deleteLater()

    @staticmethod
    def importable(name):
        """A local file of a supported kind. Folders are not copied into the library."""
        return bool(name) and filetypes.kind_of(name) is not None and Path(name).is_file()

    def dragEnterEvent(self, event):
        outside = event.source() is None or isinstance(event.source(), explorer.Files)
        if (outside or event.source() is self.view) and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.setDropAction(Qt.CopyAction)  # never move the original
            event.accept()

    def drop_level(self, point):
        """The group under this point of the window, None if there is none."""
        point = self.view.viewport().mapFrom(self, point)
        index = self.view.indexAt(point) if self.view.viewport().rect().contains(point) else None
        level = index and index.isValid() and (index.data(HEADER) or index.data(LEVEL))
        return level if level and not level.startswith("*") else None

    def dragMoveEvent(self, event):
        # the grid's own files can only be dropped on a group
        if event.source() is not self.view or modes.visible("organize") and self.drop_level(event.position().toPoint()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        point, source = event.position().toPoint(), event.source()
        level = self.drop_level(point) if source is not None else None
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if level:
            modifiers, position = event.modifiers(), self.mapToGlobal(point)
            QTimer.singleShot(0, self, lambda: self.drop_on_group(paths, level, modifiers, position))
        elif source is not self.view:
            QTimer.singleShot(0, self, lambda: self.receive_drop(paths))  # let Explorer finish the drop

    def drop_on_group(self, paths, level, modifiers, position):
        """Files of the grid or of the explorer, dropped on a group: copied or moved into it."""
        try:
            folder = self.lib / self.folder_of(level)
        except ValueError as error:
            return QMessageBox.warning(self, "Ranger", str(error))
        paths = [p for p in paths if transfer.place(p.parent) != transfer.place(folder)]
        if not paths:
            return
        mode = transfer.drop_mode(modifiers, position, self)
        if not mode:
            return
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return QMessageBox.warning(self, "Ranger", str(error))
        transfer.transfer(self, paths, folder, mode)

    def receive_drop(self, paths):
        """Supported files can be copied into the library. A folder is searched where it is."""
        folders = [p for p in paths if p.is_dir()]
        files = [p for p in paths if self.importable(str(p))]
        refused = [p.name for p in paths if p not in folders and p not in files]
        if refused:
            QMessageBox.information(self, tr("Ajout"), tr("Type de fichier non pris en charge :\n") + "\n".join(refused[:10]))
        if files:
            self.ask_import(files)
        if not folders:
            return
        names = "\n".join(str(p) for p in folders[:3])
        if len(folders) > 3:
            return QMessageBox.information(self, tr("Dossiers"), tr("Dépose au plus 3 dossiers à la fois."))
        question = (tr("Chercher dans :\n{0}\n\nRien n’est copié ni déplacé : chaque dossier s’ouvre dans une "
                "fenêtre de recherche temporaire.").format(names))
        if QMessageBox.question(self, tr("Dossier"), question) == QMessageBox.Yes:
            for folder in folders:
                self.open_project(folder)

    def new_file(self, level="autres"):
        """Create an empty file in a group, then edit it."""
        dialog = NewFileDialog(self, level)
        if dialog.exec() == QDialog.Accepted:
            self.create_file(dialog.filename(), dialog.group.currentData())
        dialog.deleteLater()

    def create_file(self, name, level="autres"):
        """Returns the editor of the new file, None if it could not be created. A name
        already taken gets a number, as for an added file."""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / name
            try:
                source.write_bytes(f"{{}}{os.linesep}".encode() if source.suffix.lower() == ".json" else b"")
            except OSError as error:
                return QMessageBox.warning(self, tr("Nouveau fichier"), str(error))
            added, skipped = self.import_files([source], [level], ["autres"], new=True)
        if not added:
            return QMessageBox.warning(self, tr("Nouveau fichier"), "\n".join(skipped))
        return actions.edit_file(self, nfc(added[0]), self.lib / added[0])

    def add_pdfs(self):
        patterns = " ".join("*" + extension for extension in filetypes.EXTENSIONS)
        files = QFileDialog.getOpenFileNames(self, tr("Ajouter des fichiers"), "",
                                             tr("Fichiers pris en charge ({0});;PDF (*.pdf)").format(patterns))[0]
        if files:
            self.ask_import([Path(f) for f in files])

    def ask_import(self, paths):
        dialog = ImportDialog(self, list(dict.fromkeys(paths)))
        if dialog.exec() == QDialog.Accepted and dialog.rows:
            per_file = {path: (sorted(levels, key=order) or ["autres"], sorted(subjects, key=norm) or ["autres"])
                        for path, (levels, subjects) in dialog.rows.items()}
            added, skipped = self.import_files(list(per_file), ["autres"], ["autres"], per_file)
            QMessageBox.information(self, tr("Ajout"), tr("{0} fichier(s) ajouté(s).").format(len(added)) + (tr("\nNon ajoutés :\n") + "\n".join(skipped) if skipped else ""))
        dialog.deleteLater()

    def import_files(self, paths, levels, subjects, per_file=None, placed=None, new=False):
        """Copy files into the library and record them. Returns (added names, problems)."""
        index, added, skipped = self.root / "index.json", [], []
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            shutil.copy2(index, self.root / f"index.backup-{time.time_ns()}.json")
        except (OSError, ValueError) as error:
            return [], [tr("index.json illisible ou non sauvegardé : {0}").format(error)]
        taken = {nfc(f).casefold() for v in data.values() if isinstance(v, dict) for f in v["fichiers"]}
        taken |= {nfc(p.name).casefold() for p in self.lib.iterdir()}
        for source in paths:
            target = None
            try:
                if not new and self.lib.resolve() in source.resolve().parents:  # a new file may start anywhere
                    raise ValueError(tr("déjà dans la bibliothèque"))
                kind = filetypes.kind_of(source.name)
                if kind is None or not source.is_file():
                    raise ValueError(tr("type de fichier non pris en charge"))
                if kind == filetypes.PDF:
                    with pymupdf.open(source) as pdf:
                        if not pdf.is_pdf or not len(pdf):
                            raise ValueError(tr("PDF vide ou invalide"))
                extension = ".pdf" if kind == filetypes.PDF else source.suffix
                niveaux, matieres = (per_file or {}).get(source, (levels, subjects))
                try:  # one group: copy into its folder
                    folder = groups.folder_for(niveaux[0]) if len(niveaux) == 1 else ""
                except ValueError:
                    folder = ""
                prefix = folder + "/" if folder else ""
                (self.lib / folder).mkdir(parents=True, exist_ok=True)
                name, n = prefix + source.stem + extension, 2
                while nfc(name).casefold() in taken or (self.lib / name).exists():
                    name, n = f"{prefix}{source.stem} ({n}){extension}", n + 1
                with open(source, "rb") as original, open(self.lib / name, "xb") as copy:  # "x": never overwrite
                    target = self.lib / name
                    shutil.copyfileobj(original, copy)
                taken.add(nfc(name).casefold())
                added.append(name)
                data["local:" + name] = {"fichiers": [name], "niveaux": niveaux, "matieres": matieres}
                if placed is not None:
                    placed[source] = name
            except Exception as error:
                if target:
                    target.unlink(missing_ok=True)
                skipped.append(f"{source.name} : {error}")
        if added:
            if self.home:  # listed at once, without waiting for the next scan
                for name in added:
                    info = (self.lib / name).stat()
                    self.home_found[name] = info.st_mtime_ns, info.st_size, info.st_ctime, filetypes.kind_of(name) or "other"
                    if "/" in name:
                        self.home_folders.add(name.rpartition("/")[0])
            try:
                temp = self.root / "index.json.tmp"
                temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(temp, index)
            except OSError as error:
                for name in added:
                    (self.lib / name).unlink(missing_ok=True)
                if placed is not None:
                    placed.clear()
                return [], skipped + [tr("index.json non mis à jour : {0}").format(error)]
            self.scan()
            self.redraw()
        return added, skipped

    def show_planner(self):
        if self.planner_window is None:
            self.planner_window = Planner(self)
        self.planner_window.fill()
        bring_to_front(self.planner_window)

    def share_list(self, name):
        found = [k for k in self.lists[name] if k in self.number]
        missing = [k for k in self.lists[name] if k not in self.number]
        if not found:
            return tell(self, tr("Partager"), tr("Aucun document de cette liste n’est disponible."),
                        [tr("{0} : introuvable").format(k) for k in missing])
        suggested = re.sub(r'[<>:"/\\|?*]', "_", name) + ".zip"
        target = self.ask_zip_target(self, tr("Partager la liste"), suggested)
        if target:
            self.write_zip(target, name, found, self.copies.get(name, {}), self, missing)

    def share_selection(self, chosen, parent):
        """ZIP of any documents; the colleague gets a list named after the file."""
        found = list(dict.fromkeys(self.docs[i]["key"] for i in chosen))
        target = self.ask_zip_target(parent, tr("Exporter en ZIP"), tr("Documents partagés.zip"))
        if target:
            self.write_zip(target, Path(target).stem, found, {}, parent)

    def ask_zip_target(self, parent, title, suggested):
        # write_zip asks before replacing: the dialog must not ask a first time
        return QFileDialog.getSaveFileName(parent, title, suggested, "ZIP (*.zip)",
                                           options=QFileDialog.DontConfirmOverwrite)[0]

    def write_zip(self, target, name, found, counts, parent, missing=()):
        """ZIP with the files and liste.json describing them. The originals are only read."""
        target = Path(target if target.lower().endswith(".zip") else target + ".zip")
        chosen = [self.docs[self.number[k]] for k in found]
        problems, docs = [tr("{0} : introuvable").format(k) for k in missing], []
        for d in chosen:
            if d["kind"] == filetypes.PROJECT:
                problems.append(tr("{0} : dossier de projet").format(d['key']))
            elif d["kind"] == "other":
                problems.append(tr("{0} : type de fichier non pris en charge").format(d['key']))
            else:
                docs.append(d)
        if not docs:
            return tell(parent, tr("Partager"), tr("Aucun fichier à mettre dans le ZIP."), problems)
        if target.exists():
            if any(d["path"].exists() and os.path.samefile(target, d["path"]) for d in chosen):
                return QMessageBox.warning(parent, tr("Partager"), tr("Ce fichier fait partie des documents à exporter. "
                                           "Choisis un autre nom : l’original ne doit pas être remplacé."))
            if QMessageBox.question(parent, tr("Partager"), tr("« {0} » existe déjà. Le remplacer ?").format(target.name),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        mine, notes = self.edits or {}, False
        if any(d["notes"].strip() for d in docs):
            answer = QMessageBox.question(parent, tr("Partager"), tr("Inclure tes notes sur ces documents dans le ZIP ?\n"
                                          "La personne qui reçoit le ZIP pourra les lire."),
                                          QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.No)
            if answer not in (QMessageBox.Yes, QMessageBox.No):
                return
            notes = answer == QMessageBox.Yes
        names, taken = {}, set()
        for d in docs:  # file names only, never folders or full paths
            shared, n = d["path"].name, 2
            while shared.casefold() in taken:
                shared, n = f"{d['path'].stem} ({n}){d['path'].suffix}", n + 1
            taken.add(shared.casefold())
            names[d["key"]] = shared
        box = progress(parent, tr("Création du ZIP…"), len(docs))
        temp = target.with_name(f"{target.name}.{time.time_ns()}.tmp")
        entries, total = [], 0
        try:
            with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED) as archive:
                for n, d in enumerate(docs):
                    QApplication.processEvents()
                    if box.wasCanceled():
                        return
                    box.setValue(n)
                    shared = names[d["key"]]
                    folder = "pdf/" if d["kind"] == filetypes.PDF else "files/"
                    try:
                        if getattr(os.stat(d["path"]), "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
                            raise ValueError(tr("en ligne seulement : ouvre-le d’abord pour le télécharger"))
                        info = zipfile.ZipInfo.from_file(d["path"], folder + shared, strict_timestamps=False)
                        if total + info.file_size > ZIP_LIMIT - 16 * 1024 ** 2:  # room for liste.json
                            raise ValueError(tr("le ZIP dépasserait 2 Go"))
                        original = open(d["path"], "rb")
                    except FileNotFoundError:
                        problems.append(tr("{0} : introuvable").format(d['key']))
                        continue
                    except (OSError, ValueError) as error:
                        problems.append(f"{d['key']} : {error}")
                        continue
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with original, archive.open(info, "w") as packed:
                        while chunk := original.read(1024 ** 2):
                            packed.write(chunk)
                            QApplication.processEvents()
                            if box.wasCanceled():
                                return
                    total += info.file_size
                    entries.append({"file": shared, "filename": d["path"].name, "type": d["kind"], "title": d["title"],
                                    "niveaux": d["levels"], "matieres": d["subjects"],
                                    "tags": mine.get(d["key"], {}).get("tags", []),
                                    **({"notes": d["notes"]} if notes and d["notes"].strip() else {}),
                                    "corrige_pages": sorted(d["corrige_pages"]), "copies": counts.get(d["key"], 1)})
                manifest = {"format": "bureau-liste", "version": 1, "name": name, "documents": entries}
                archive.writestr("liste.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            if entries:  # an empty ZIP never replaces anything
                os.replace(temp, target)
        except (OSError, ValueError) as error:
            return QMessageBox.warning(parent, tr("Partager"), tr("Échec de la création du ZIP.\n{0}").format(error))
        finally:
            box.close()
            temp.unlink(missing_ok=True)
        text = tr("{0} fichier(s) dans le ZIP.").format(len(entries)) if entries else tr("Aucun ZIP créé.")
        tell(parent, tr("Partager"), text + (tr("\nNon inclus :") if problems else ""), problems)

    def import_zip(self):
        source = QFileDialog.getOpenFileName(self, tr("Importer une liste"), "", "ZIP (*.zip)")[0]
        if not source:
            return
        try:
            name, added, reused, skipped = self.read_zip(source)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError,
                NotImplementedError, zipfile.BadZipFile, zlib.error) as error:
            return QMessageBox.warning(self, tr("Importer"), tr("Ce ZIP n’est pas une liste valide.\n{0}").format(error))
        text = tr("Liste « {0} » importée.").format(name) if name else tr("Aucun document importé.")
        text += tr("\n{0} fichier(s) ajouté(s), {1} déjà dans la bibliothèque.").format(added, reused)
        tell(self, tr("Importer"), text + (tr("\nProblèmes :") if skipped else ""), skipped)

    def read_zip(self, source):
        """Returns (list name or None, number added, number already there, problems)."""
        def digest(path):
            found = hashlib.sha256()
            with open(path, "rb") as stream:
                while chunk := stream.read(1024 ** 2):
                    found.update(chunk)
            return found.hexdigest()

        def strings(value):
            return [x for x in value if isinstance(x, str) and x] if isinstance(value, list) else []

        entries, per_file, skipped = [], {}, []  # entries: (extracted or existing file, description)
        with zipfile.ZipFile(source) as archive, tempfile.TemporaryDirectory() as folder:
            manifest = json.loads(archive.read("liste.json").decode("utf-8"))
            if manifest.get("format") != "bureau-liste" or manifest.get("version") != 1:
                raise ValueError(tr("format inconnu"))
            if sum(x.file_size for x in archive.infolist()) > ZIP_LIMIT:
                raise ValueError(tr("le contenu dépasse 2 Go"))
            sizes = {}  # (extension, size): files of mine that could be the same one
            for d in self.docs:
                if d["kind"] in (filetypes.PROJECT, "other") or d["source"] or d["name_"] in self.offline:
                    continue  # reading an online-only file would download it
                if d["path"].is_file():
                    sizes.setdefault((d["path"].suffix.lower(), d["path"].stat().st_size), []).append(d["path"])
            for n, doc in enumerate(manifest["documents"]):
                original = str(doc["file"])
                # Never trust names from a ZIP as paths: keep only a clean file name
                base = original.replace("\\", "/").rsplit("/", 1)[-1]
                clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(". ")
                if filetypes.kind_of(clean) is None:
                    skipped.append(tr("{0} : type de fichier non pris en charge").format(original))
                    continue
                try:
                    target = Path(folder) / str(n) / clean
                    target.parent.mkdir()
                    member = ("pdf/" if original.lower().endswith(".pdf") else "files/") + original
                    with archive.open(member) as packed, open(target, "xb") as out:
                        shutil.copyfileobj(packed, out)
                    size = target.stat().st_size
                    alike = sizes.get((target.suffix.lower(), size), []) if size else []
                    same = next((p for p in alike if digest(p) == digest(target)), None)
                    if same is None:
                        per_file[target] = (strings(doc.get("niveaux")) or ["autres"], strings(doc.get("matieres")) or ["autres"])
                    entries.append((same or target, doc))
                except (OSError, KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error) as error:
                    skipped.append(f"{original} : {error}")
            placed = {}
            if per_file:
                _, problems = self.import_files(list(per_file), ["autres"], ["autres"], per_file, placed)
                skipped += problems

        members, counts, new_edits = [], {}, {}
        for path, doc in entries:
            key = nfc(placed[path]) if path in placed else \
                nfc(path.relative_to(self.lib).as_posix()) if path not in per_file else None
            if key is None or key not in self.number:
                continue
            members.append(key)
            number = doc.get("copies", 1)
            if type(number) is int and number > 1:
                counts[key] = min(number, 99)
            if path in placed:  # keep my own settings for documents I already had
                pages = doc.get("corrige_pages")
                new_edits[key] = {"title": str(doc.get("title") or "").strip(), "tags": strings(doc.get("tags")),
                                  "corrige_pages": [p for p in pages if type(p) is int and p > 0] if isinstance(pages, list) else []}
                if isinstance(doc.get("notes"), str) and doc["notes"].strip():
                    new_edits[key]["notes"] = doc["notes"].strip()
        if new_edits:
            if self.edits is None:
                skipped.append(tr("modifications.json illisible : titres, étiquettes, notes et pages de corrigé non repris."))
            else:
                try:
                    temp = self.root / "modifications.json.tmp"
                    temp.write_text(json.dumps({**self.edits, **new_edits}, ensure_ascii=False, indent=2), encoding="utf-8")
                    os.replace(temp, self.root / "modifications.json")
                    self.scan()
                except OSError as error:
                    skipped.append(tr("Titres, étiquettes, notes et pages de corrigé non enregistrés : {0}").format(error))
        name = None
        if members:
            base = str(manifest.get("name") or "").strip() or tr("Liste importée")
            name, n = base, 2
            while name in self.lists:
                name, n = f"{base} ({n})", n + 1
            self.lists[name] = list(dict.fromkeys(members))
            self.copies[name] = counts
            self.save_state()
        self.redraw()
        return name, len(placed), sum(path not in per_file for path, _ in entries), skipped

    def edit_document(self, i, parent=None):
        parent = parent or self
        if self.edits is None:
            return QMessageBox.warning(parent, tr("Modifier"), tr("modifications.json est illisible : corrige-le ou renomme-le."))
        doc = self.docs[i]
        key, mine = doc["key"], self.edits.get(doc["key"], {})
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr("Modifier le document"))
        dialog.resize(1150, 750)
        layout, editor = QHBoxLayout(dialog), QWidget()
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        form, row = QFormLayout(editor), QHBoxLayout()
        title, tags = QLineEdit(doc["title"]), QLineEdit(", ".join(mine.get("tags", [])))
        notes = QPlainTextEdit(mine.get("notes", ""))
        is_pdf = doc["kind"] == filetypes.PDF
        pdf = QPdfDocument(dialog)
        if is_pdf:
            pdf.load(str(doc["path"]))
        page_count = pdf.pageCount()
        saved_corrections = mine.get("corrige_pages", [])
        corrected_pages = {page for page in saved_corrections
                           if type(page) is int and 1 <= page <= page_count} if isinstance(saved_corrections, list) else set()
        preview, preview_layout = QWidget(), QVBoxLayout()
        preview.setLayout(preview_layout)
        page_bar = QHBoxLayout()
        page_number = QSpinBox(minimum=1, maximum=max(1, page_count), suffix=f" / {page_count}")
        page_type = QCheckBox(tr("Page de corrigé"))
        page_bar.addWidget(QLabel(tr("Page")))
        page_bar.addWidget(page_number)
        page_bar.addWidget(page_type)
        preview_layout.addLayout(page_bar)
        page_view = QPdfView(preview)
        page_view.setDocument(pdf)
        page_view.setPageMode(QPdfView.PageMode.SinglePage)
        page_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        preview_layout.addWidget(page_view)
        dialog.finished.connect(pdf.close)

        def show_page(number):
            page_type.blockSignals(True)
            page_type.setChecked(number in corrected_pages)
            page_type.blockSignals(False)
            if page_count:
                page_view.pageNavigator().jump(number - 1, QPointF(), 0)

        def mark_page(checked):
            if checked:
                corrected_pages.add(page_number.value())
            else:
                corrected_pages.discard(page_number.value())

        page_number.setEnabled(bool(page_count))
        page_type.setEnabled(bool(page_count))
        page_view.setVisible(bool(page_count))
        if not page_count:
            preview_layout.addWidget(QLabel(tr("Aperçu PDF indisponible.")))
        page_number.valueChanged.connect(show_page)
        page_type.toggled.connect(mark_page)
        show_page(page_number.value())
        boxes = []
        everything = (LEVELS, self.all_subjects())
        for values, chosen, text in zip(everything, (doc["levels"], doc["subjects"]), (label, default_label)):
            box = QListWidget(selectionMode=QListWidget.MultiSelection)
            for value in dict.fromkeys([*values, *chosen]):
                item = QListWidgetItem(text(value), box)
                item.setData(Qt.UserRole, value)
                item.setSelected(value in chosen)
            row.addWidget(box)
            boxes.append(box)
        form.addRow(tr("Titre"), title)
        form.addRow(row)
        form.addRow(tr("Étiquettes (virgules)"), tags)
        form.addRow("Notes", notes)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        layout.addWidget(editor)
        layout.addWidget(preview, 1)
        if not is_pdf:  # no pages to show or to mark as answers
            preview.hide()
            dialog.resize(700, 650)
        if dialog.exec() == QDialog.Accepted:
            levels, subjects = ([x.data(Qt.UserRole) for x in b.selectedItems()] or ["autres"] for b in boxes)
            edits = {**self.edits, key: {"title": title.text().strip(), "niveaux": levels, "matieres": subjects,
                     "tags": [t.strip() for t in tags.text().split(",") if t.strip()], "notes": notes.toPlainText().strip(),
                     "corrige_pages": sorted(corrected_pages) if is_pdf else mine.get("corrige_pages", [])}}
            try:
                temp = self.root / "modifications.json.tmp"
                temp.write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(temp, self.root / "modifications.json")
                self.scan()
                self.redraw()
                new_title = title.text().strip()
                if new_title and new_title != doc["title"] and groups.valid_name(new_title) and QMessageBox.question(
                        parent, tr("Renommer"), tr("Renommer aussi le fichier sur le disque en « {0} » ?").format(new_title)) == QMessageBox.Yes:
                    key = self.rename_entry(key, new_title, parent) or key
                added = sorted((x for x in levels if x not in doc["levels"]), key=order)
                folder = "" if doc["source"] else key.rpartition("/")[0]
                if added or folder and self.level_of(folder) not in levels:
                    self.move_to_group([key], (added or sorted(levels, key=order))[0], parent)
            except OSError as error:
                QMessageBox.warning(parent, tr("Modifier"), tr("Non enregistré : {0}").format(error))
        dialog.deleteLater()

    def trash(self, paths, parent=None, ask=True):
        """ask=False only when these very paths were just confirmed."""
        parent = parent or self
        names = "\n".join(str(p.relative_to(self.lib)) if self.lib in p.parents else str(p) for p in paths[:10]) + ("\n…" if len(paths) > 10 else "")
        if any(p.is_dir() for p in paths):
            names += tr("\nAttention : un projet est envoyé avec tout son dossier.")
        if ask and QMessageBox.question(parent, tr("Corbeille"), tr("Envoyer {0} élément(s) à la corbeille ?\n{1}").format(len(paths), names)) != QMessageBox.Yes:
            return
        for path in paths:
            problem = self.protected(path) if path.is_dir() else None
            if problem:
                return QMessageBox.warning(parent, tr("Corbeille"), f"{path}\n{problem}")
        failed = []
        for path in paths:
            file = QFile(str(path))
            if file.moveToTrash():  # the file object then holds the place in the trash, if known
                lifecycle.record_trash(self, path.name, file.fileName())
                self.external.pop(path.as_posix(), None)
                self.discovered.pop(path.as_posix(), None)
                if self.lib in path.parents:
                    gone = path.relative_to(self.lib).as_posix()
                    self.home_found.pop(gone, None)
                    self.home_within = {k: v for k, v in self.home_within.items()
                                        if k != gone and not k.startswith(gone + "/")}
            else:
                failed.append(path.name)
        if failed:
            QMessageBox.warning(parent, tr("Corbeille"), tr("Impossible de déplacer (fichier ouvert ?) :\n") + "\n".join(failed))
        self.files_changed()

    def duplicate_files(self):
        """[(key, path)] of the files compared: not projects, nor what is inside them."""
        return [(d["key"], d["path"]) for d in self.docs if d["kind"] != filetypes.PROJECT
                and d["key"] not in self.offline and not (d["inner"] and d["kind"] != filetypes.PDF)]

    def with_progress(self, parent, text, work):
        """work(step) behind a progress box that can cancel it. Returns None if cancelled."""
        box = progress(parent, text, 1000)

        def step(done, total):
            if total:
                box.setValue(min(999, done * 1000 // total))
            QApplication.processEvents()
            return not box.wasCanceled()
        try:
            return work(step)
        except duplicates.Cancelled:
            return None
        finally:
            box.close()

    def duplicate_texts(self, keys, step=None):
        """{key: text} of those keys that have some: PDFs from the index, when it is up to date for
        them; other files are read now, as only some workspaces index them."""
        docs = [d for d in self.docs if d["key"] in keys and duplicates.comparable(d["path"])]
        pdfs = {d["key"]: d["mtime"] for d in docs if d["kind"] == filetypes.PDF}
        fresh = {name for name, mtime in self.db.execute("SELECT name, mtime FROM files") if pdfs.get(name) == mtime}
        texts = {}
        for name, body in self.db.execute("SELECT name, body FROM pages ORDER BY name, page"):
            if name in fresh:
                texts.setdefault(name, []).append(body)
        texts = {name: "\n".join(bodies) for name, bodies in texts.items()}
        others = [(d["key"], d["path"]) for d in docs if d["kind"] != filetypes.PDF and has_text(d["path"])]
        for n, (key, path) in enumerate(others):
            duplicates.check(step, n, len(others))
            text = ligatures(file_text(path))
            if text.strip():
                texts[key] = text
        return texts

    def read_archived(self):
        return lifecycle.archived(self.root)

    def size_text(self, size):
        return file_size(size)

    def show_duplicates(self, checked=False, *, files=None, only=None, parent=None):
        """The duplicate review. files: [(key, path)] compared instead of the listed ones;
        only: keep the groups holding one of these keys. checked comes from buttons."""
        parent = parent or QApplication.activeModalWidget() or self
        given = files is not None
        files = files if given else self.duplicate_files()
        found = self.with_progress(parent, tr("Recherche des fichiers identiques…"),
                                   lambda step: duplicates.exact(files, step))
        if found is None:
            return
        groups, skipped = found
        if only is not None:
            groups = [g for g in groups if only.intersection(g["keys"])]
        paths = dict(files)
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr("Doublons : coche les copies à retirer"))
        dialog.resize(820, 640)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        def note(text):
            widget = QLabel(text, wordWrap=True, textFormat=Qt.PlainText)
            layout.addWidget(widget)
            return widget

        def title(key):
            return self.docs[self.number[key]]["title"] if key in self.number else key

        def preview(item):
            key = item.data(0, Qt.UserRole)
            if key in self.number:
                actions.quick_preview(self, key, dialog)

        def tree():
            widget = QTreeWidget()
            widget.setHeaderHidden(True)
            widget.itemDoubleClicked.connect(lambda item, _: preview(item))
            reveal.attach(widget, lambda item: paths.get(item.data(0, Qt.UserRole)))
            layout.addWidget(widget)
            return widget

        def row(owner, text, key=None):
            item = QTreeWidgetItem(owner, [text])
            item.setToolTip(0, text)
            item.setData(0, Qt.UserRole, key)
            return item

        total = sum(map(duplicates.saving, groups))
        note(tr("Fichiers identiques : {0} groupe(s), jusqu’à {1} à récupérer (une fois la corbeille "
                "vidée). Double-clic pour un aperçu.").format(len(groups), file_size(total)) if groups else
             tr("Aucun fichier identique trouvé."))
        items, boxes = tree(), []  # boxes: (item, key)
        for n, group in enumerate(groups):
            head = row(items, tr("Groupe {0} : {1} copies de {2}, {3} à récupérer").format(n + 1, len(group['keys']), file_size(group['size']), file_size(duplicates.saving(group))))
            for key in group["keys"]:
                item = row(head, str(paths[key]), key)
                item.setCheckState(0, Qt.Unchecked)
                boxes.append((item, key))
        items.expandAll()
        items.setVisible(bool(groups))
        if skipped:
            note(tr("{0} fichier(s) non comparé(s) (survoler pour le détail).").format(len(skipped))).setToolTip(
                "\n".join(f"{key} : {why}" for key, why in skipped[:20]))
        chosen = note("")
        chosen.setVisible(bool(groups))
        button = QPushButton(tr("Mettre à la corbeille…"), autoDefault=False)
        button.setObjectName("primary")
        button.setVisible(bool(groups))
        layout.addWidget(button)

        def picked():
            return {key for item, key in boxes if item.checkState(0) == Qt.Checked}

        def count(*_):
            keys = picked()
            size = sum(g["size"] * len(keys.intersection(g["keys"])) for g in groups)
            chosen.setText(tr("Cochés : {0} fichier(s), {1}.").format(len(keys), file_size(size)))

        def remove():
            keys = picked()
            if any(keys.issuperset(g["keys"]) for g in groups):
                return QMessageBox.warning(dialog, tr("Doublons"), tr("Garde au moins une copie de chaque groupe."))
            if not keys:
                return
            checked = self.with_progress(dialog, tr("Vérification des copies…"),
                                         lambda step: (duplicates.unsafe(groups, keys, paths, step),))
            if checked is None:
                return
            if checked[0]:
                return QMessageBox.warning(dialog, tr("Doublons"), checked[0] + tr("\nRien n’a été déplacé."))
            dialog.accept()
            self.trash([paths[key] for _, key in boxes if key in keys])
        items.itemChanged.connect(count)
        button.clicked.connect(remove)
        count()

        compare = QPushButton(tr("Chercher aussi les quasi-doublons (comparaison du texte)"), autoDefault=False)
        compare.setObjectName("near")
        layout.addWidget(compare)

        def show_near():
            # one file of each identical group is enough: the others are listed above
            keys = set(paths) - {key for g in groups for key in g["keys"][1:]}
            def work(step):
                texts = self.duplicate_texts(keys, step)
                return texts, duplicates.near(texts, step)
            done = self.with_progress(dialog, tr("Comparaison des textes…"), work)
            if done is None:
                return
            texts, pairs = done
            compare.hide()
            later = tr(" L’indexation n’est pas terminée.") if self.jobs else ""
            note(tr("Quasi-doublons probables : {0} paire(s). Ce ne sont PAS des copies identiques : seul le "
                    "texte est comparé (ni images ni mise en forme), rien n’est coché ni compté dans l’espace "
                    "à récupérer. {1} fichier(s) sur {2} avaient un texte à comparer ; un PDF doit être "
                    "indexé, et les classeurs Excel ne sont pas comparés.{3}").format(len(pairs), len(texts), len(keys), later)).setObjectName("near_note")
            if not pairs:
                return
            alike = tree()
            alike.setObjectName("near_pairs")
            for pair in pairs:
                a, b = pair["keys"]
                head = row(alike, tr("{0} ↔ {1} : {2} % des passages de {3} mots en commun").format(title(a), title(b), int(pair['score'] * 100), duplicates.PASSAGE))
                for key, only in zip(pair["keys"], pair["only"]):
                    size = duplicates.look(paths[key])
                    text = str(paths[key]) + ("" if isinstance(size, str) else f"  ({file_size(size[1])})")
                    if only:
                        text += tr("  ·  mots absents de l’autre : {0}").format(', '.join(only))
                    if len(texts[key]) >= TEXT_LIMIT:
                        text += tr("  ·  seul le début est comparé")
                    row(head, text, key)
            alike.expandAll()
        compare.clicked.connect(show_near)
        compare.setVisible(not given)  # text is only compared between the listed documents
        dialog.exec()
        dialog.deleteLater()

    def set_copies(self, name, key):
        current = self.copies.get(name, {}).get(key, 1)
        number, ok = QInputDialog.getInt(self, tr("Exemplaires"), tr("Exemplaires dans « {0} » :").format(name), current, 1, 99)
        if ok:
            self.copies[name] = {**self.copies.get(name, {}), key: number}
            self.save_state()
            self.redraw()

    def selection(self):
        rows = sorted(self.view.selectedIndexes(), key=lambda x: x.row())
        paths = list(dict.fromkeys(self.docs[x.data(DOC)]["path"] for x in rows))
        if not paths:
            QMessageBox.information(self, tr("Sélection"), tr("Sélectionne des documents avec {0}clic.").format(CMD))
        return paths

    def pdf_tools(self):
        paths = self.selection()
        if len(paths) != 1:
            if paths:
                QMessageBox.information(self, tr("Outils PDF"), tr("Sélectionne un seul document."))
            return
        lifecycle.tools(self, next(i for i, d in enumerate(self.docs) if d["path"] == paths[0]))

    def print_selection(self, **options):
        paths = self.selection()
        if paths:
            self.print_paths(paths, **options)

    def print_paths(self, paths, parent=None, content="all", layout="one"):
        corrected_pages = {str(doc["path"]): doc["corrige_pages"] for doc in self.docs if doc["path"] in paths}
        if content == "answers" and not any(corrected_pages.values()):
            return QMessageBox.information(parent or self, tr("Corrigé"), tr("Aucune page de corrigé n’est indiquée pour cette "
                                           "sélection. Ajoute-les avec ⋮ › Modifier sur le document."))
        print_files(parent or self, paths, corrected_pages, self.office, content, layout)

    def add_to_list(self, chosen, parent):
        keys = [self.docs[i]["key"] for i in chosen]
        name, ok = QInputDialog.getItem(parent, tr("Liste"), tr("Nom de la liste :"), sorted(self.lists), 0, True)
        if ok and name.strip():
            entries = self.lists.setdefault(name.strip(), [])
            entries.extend(k for k in dict.fromkeys(keys) if k not in entries)
            self.save_state()
            self.redraw()

    def print_list(self, name, mark=None):
        counts = self.copies.get(name, {})
        found = [k for k in self.lists[name] if k in self.number]
        paths = [self.docs[self.number[k]]["path"] for k in found for _ in range(counts.get(k, 1))]
        missing = len(self.lists[name]) - len(found)
        if mark:
            paths = [self.docs[self.number[k]]["path"] for k in found
                     if mark in doc_marks(self.docs[self.number[k]]) for _ in range(counts.get(k, 1))]
        if missing:
            QMessageBox.warning(self, tr("Liste"), tr("{0} document(s) introuvable(s) seront ignorés.").format(missing))
        if paths:
            self.print_paths(paths)

    def choose_list(self):
        if not self.lists:
            return QMessageBox.information(self, tr("Listes"), tr("Fais un clic droit sur un document pour créer une liste."))
        name, ok = QInputDialog.getItem(self, tr("Imprimer"), tr("Liste :"), sorted(self.lists), 0, False)
        if ok:
            self.print_list(name)

    def export(self):
        paths = self.selection()
        if paths:
            exports.export_pdf(self, self, paths)

    def list_entries(self, name):
        counts = self.copies.get(name, {})
        return [{"key": k, "copies": counts.get(k, 1)} for k in self.lists[name]]

    def export_list_pdf(self, name):
        found = [self.docs[self.number[k]]["path"] for k in self.lists[name] if k in self.number]
        missing = len(self.lists[name]) - len(found)
        if missing:
            QMessageBox.warning(self, tr("Liste"), tr("{0} document(s) introuvable(s) seront ignorés.").format(missing))
        if found:
            exports.export_pdf(self, self, found, name)

    def clear(self):
        self.search.clear()
        self.filters.set_state({})
        self.refresh()

    def expand(self, everything):
        self.active.clear()
        if everything:
            self.active.update(self.shown_levels)
        self.redraw()

    def focus_first(self):
        self.refresh()
        model = self.view.model()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if index.data(HEADER):
                if index.data(HEADER) not in self.active:
                    self.active.add(index.data(HEADER))
                    return self.focus_first()
            else:
                self.view.setCurrentIndex(index)
                return self.view.setFocus()

    def resize_thumbs(self, value):
        self.size_px = value
        self.pixmaps.clear()
        self.view.doItemsLayout()
        self.view.viewport().update()

    def thumbnail(self, doc):
        """The picture of an entry, or None while it is made or if its card is a badge."""
        path = doc["png"]
        how = cards.picture_of(doc, self.office)
        if how is None and doc["kind"] in ("document", "presentation") and path.exists():
            how = "office"  # made while LibreOffice was installed
        if doc["kind"] == filetypes.PROJECT:
            if path not in self.project_cards:
                self.enqueue(doc, filetypes.PROJECT)
        elif how and doc["key"] not in self.offline and path not in self.no_picture:
            if path not in self.pixmaps:
                self.enqueue(doc, how)
            return self.pixmaps.get(path)

    def enqueue(self, doc, how):
        path = doc["png"]
        if path not in self.running:
            self.queue[path] = doc, how
            self.thumbs.start()

    def card_note(self, doc):
        """Why an entry that could have a picture shows a badge instead."""
        if doc["key"] in self.offline:
            return tr("En ligne seulement")
        if doc["png"] in self.no_picture:
            return tr("Aperçu impossible")
        if not self.office and doc["kind"] in ("document", "presentation") \
                and doc["path"].suffix.lower() in cards.OFFICE and not doc["png"].exists():
            return tr("Aperçu : LibreOffice requis")
        return ""

    def submit_card(self, doc, how):
        source, png = str(doc["path"]), str(doc["png"])
        if how == filetypes.PDF:
            return self.paint_submit(work, source, png, False)
        if how == "image":
            return self.paint_submit(cards.make_image, source, png)
        if how == filetypes.PROJECT:
            return self.paint_submit(cards.project_info, source)
        try:
            self.office_pool = self.office_pool or ProcessPoolExecutor(1)
            return self.office_pool.submit(cards.make_office, source, png, self.office)
        except RuntimeError:  # its worker crashed: start a new one
            self.office_pool = ProcessPoolExecutor(1)
            return self.office_pool.submit(cards.make_office, source, png, self.office)

    def render(self):
        for path, (doc, how, job) in list(self.running.items()):
            if not job.done():
                continue
            del self.running[path]
            self.view.viewport().update()
            if how == filetypes.PROJECT:
                self.project_cards[path] = {} if job.exception() else job.result()
                continue
            if job.exception() or not path.exists():
                self.tries[path] = self.tries.get(path, 0) + 1
                if how == filetypes.PDF and self.tries[path] < 3:
                    continue  # asked again at the next repaint
                self.no_picture.add(path)  # the card shows a badge
                continue
            if how == filetypes.PDF and job.result():
                self.report(doc["path"])
            box = QSize(self.size_px, int(self.size_px * 1.3))
            pix = QPixmap(str(path))
            if pix.isNull():
                self.no_picture.add(path)
            else:
                self.pixmaps[path] = pix.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        # newest first: what is on screen now; only one conversion at a time
        converting = any(how == "office" for _, how, _ in self.running.values())
        for path in list(reversed(self.queue)):
            if len(self.running) >= 4:
                break
            doc, how = self.queue[path]
            if how == "office":
                if converting:
                    continue
                converting = True
            del self.queue[path]
            self.running[path] = doc, how, self.submit_card(doc, how)
        if not self.running and not self.queue:
            self.thumbs.stop()

    def closeEvent(self, event):
        if self.transferring:  # files are being copied or moved: cancel that first
            return event.ignore()
        if not actions.close_editors(self):  # unsaved text the user wants to keep
            return event.ignore()
        if modes.visible("windows"):  # hidden: the choice made before is kept
            self.settings.setValue("panel_detached", "1" if self.preview_window else "0")
        panel_shown = not self.panel.isHidden()
        if self.preview_window:
            self.preview_window.close()
        if self.quick:
            try:
                self.quick.close()
            except RuntimeError:  # already deleted by Qt
                pass
        for window in list(self.comparisons):
            window.done(0)
        for viewer in list(self.viewers.values()):
            viewer.close()
            viewer.done(0)  # also when it was never shown
        for window in list(self.readers.values()):
            window.done(0)  # stops the voice and keeps the position
        if self.planner_window:
            self.planner_window.close()
            self.planner_window.deleteLater()  # it has no parent to be destroyed with
            self.planner_window = None
        if self.explorer_window:
            self.explorer_window.close()
            self.explorer_window.deleteLater()  # it has no parent to be destroyed with
            self.explorer_window = None
        if self.tutorial:  # hidden, not skipped: quitting in the middle offers it again
            self.tutorial.hide()
        for window in QApplication.topLevelWidgets():  # e.g. a list of similar documents left open
            if isinstance(window, QDialog) and window is not self and window.isVisible():
                window.close()
        for name, value in (("favs", json.dumps(sorted(self.favs))), ("recent", json.dumps(self.recent)),
                            ("opened", json.dumps(sorted(self.opened))), ("lists", json.dumps(self.lists)),
                            ("geometry", self.saveGeometry()), ("query", self.search.text()), ("panel", "1" if panel_shown else "0"), ("opens", json.dumps(self.opens)), ("filters", json.dumps(self.filters.state()))):
            self.settings.setValue(name, value)
        self.watcher.stop()
        self.watch_timer.stop()
        self.notifications.stop()
        if self.refreshing:
            self.refreshing.cancel()
        self.source_timer.stop()
        if self.source_scan:
            self.source_scan.cancel()
        self.project_timer.stop()
        if self.project_scan:
            self.project_scan.cancel()
        self.home_timer.stop()
        if self.home_scan:
            self.home_scan.cancel()
        self.collector.stop()
        self.collect()  # keep results that are already finished
        self.thumbs.stop()
        for pool in filter(None, (self.pool, self.painter_pool, self.office_pool)):
            # kill workers so a long OCR job cannot block closing
            for process_ in list((pool._processes or {}).values()):
                process_.terminate()
            pool.shutdown(wait=True, cancel_futures=True)
        self.db.commit()
        event.accept()


def megabytes(size):
    return tr("{0:.0f} Mo").format(size / 1e6) if size >= 1e6 else tr("moins de 1 Mo")


def file_size(size):
    """The size of one file, or of a few: megabytes() is too coarse for documents."""
    for unit, scale in ((tr("Go"), 1e9), (tr("Mo"), 1e6), (tr("ko"), 1e3)):
        if size >= scale:
            return decimal(f"{size / scale:.1f} {unit}")
    return f"{size} {tr('o')}"


def open_window(start):
    """The library of the current workspace."""
    store = workspaces.store_for()
    load_settings(store)
    appearance.load(store)
    if workspaces.PROJECT:
        window = Library(start)
        window.start_folder = start
        return window
    chosen = Path(CFG["library"]) if CFG["library"] and not workspaces.is_home() else None
    root = chosen and chosen.is_dir() and find_root(chosen)
    if not root:
        space = workspaces.current()
        original = space == "enseignant" and workspaces.current_user() == workspaces.primary_user()
        root = (find_root(start) or create_default_library()) if original else workspaces.other_library_root(space)
    window = Library(root)
    window.start_folder = root
    return window


def greet(window, store):
    """What a new library says once its window is shown: the tutorial on a first
    installation, else where to put the files of an empty library."""
    if tutorial.pending():
        store.setValue("pdf_setup_prompted", True)  # its first step says it
        tutorial.show(window)
    elif (not window.docs and not window.home
            and not store.value("pdf_setup_prompted", False, type=bool)):
        pdf_folder = window.lib
        answer = QMessageBox.question(
            window,
            tr("Bibliothèque prête"),
            tr("Votre bibliothèque a été créée.\n\nAjoutez vos fichiers ici :\n{0}\n\nL’application détectera "
                    "automatiquement les fichiers ajoutés.\nVoulez-vous ouvrir ce dossier dans l’Explorateur ?").format(pdf_folder),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_folder))):
            QMessageBox.warning(window, tr("Bibliothèque"), tr("Impossible d’ouvrir le dossier :\n{0}").format(pdf_folder))
        store.setValue("pdf_setup_prompted", True)


def run_project(app, folder):
    """The temporary window of one project. Everything it records is deleted with it."""
    with tempfile.TemporaryDirectory(prefix="bibliotheque-projet-", ignore_cleanup_errors=True) as temp:
        data = Path(temp)
        (data / "bibliothèque").mkdir()
        (data / "index.json").write_text("{}", encoding="utf-8")
        plain = not filetypes.has_project_marker(os.listdir(folder))
        workspaces.enter_project(folder, data)
        workspaces.PROJECT["plain"] = plain
        app.window = window = open_window(data)
        window.resize(1000, 700)
        window.show()
        QTimer.singleShot(0, window, lambda: raise_above(window))
        code = app.exec()
        app.window.db.close()
        app.window.settings.sync()  # an unsaved value would recreate the folder later
    return code


def run():
    multiprocessing.freeze_support()
    for stream in (sys.stdout, sys.stderr):  # a file name the log cannot show must not stop the app
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if sys.platform == "win32":  # lets the installer ask to close the app before it (un)installs
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "BibliothequeApp")
    if sys.argv[1:2] == ["--self-test"]:  # before anything that reads or writes settings
        sys.exit(selftest.run(sys.argv[2:]))
    feedback.watch_errors()
    app = QApplication(sys.argv)
    app.setOrganizationName("bibliotheque")
    app.setApplicationName("bureau")
    i18n.install_qt_translation(app)
    icon_path = Path(resource_path("assets/images/biblio.png"))
    app_icon = QIcon(str(icon_path))
    if app_icon.isNull():
        QMessageBox.critical(None, tr("Bibliothèque"), tr("Icône de l’application introuvable ou illisible :\n{0}").format(icon_path))
        sys.exit(1)
    app.setWindowIcon(app_icon)
    try:
        app.prepare = access.Prepare()
        app.installEventFilter(app.prepare)
        app.wording = workspaces.Wording()
        app.installEventFilter(app.wording)
        if len(sys.argv) > 2 and sys.argv[1] == "--project":
            sys.exit(run_project(app, Path(sys.argv[2])))
        if len(sys.argv) > 1 and sys.argv[1] == "--shell":  # from Explorer's right-click menu
            sys.exit(shell.run(app, sys.argv[2:], run_project))
        newcomer = modes.needs_onboarding()
        workspaces.first_launch()
        if newcomer:
            modes.onboard()
            tutorial.schedule()
        app.window = window = open_window(Path(sys.argv[1] if len(sys.argv) > 1 else "."))
        store = window.settings
    except (OSError, StopIteration, ValueError) as error:
        QMessageBox.critical(None, tr("Bibliothèque"), tr("index.json ou le dossier bibliothèque est introuvable ou illisible.\n{0}").format(error))
        sys.exit(1)
    if not window.settings.value("geometry"):
        window.resize(1150, 800)
    window.show()
    problem = None
    if hotkey.supported():
        app.hotkey = globalsearch.Controller(app)
        app.aboutToQuit.connect(app.hotkey.stop)
        problem = app.hotkey.start()
    greet(window, store)
    if problem:
        QMessageBox.warning(app.window, tr("Raccourci de recherche global"),
                            tr("{0}\nTu peux le changer dans Paramètres › Recherche.").format(problem))
    sys.exit(app.exec())