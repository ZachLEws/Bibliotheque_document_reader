"""Choosing an application for a format, the Settings editor, and opening an entry with the
saved choice. The choices are shared by all users, workspaces and project windows of this
computer account."""
# Path from repository root: bureau/route_dialogs.py
import json
import os
from pathlib import Path

from ._qt import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                  QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                  QPushButton, QSettings, QTimer, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, Qt)
from . import cards, filetypes, modes, routes
from .config import CFG
from .indexing import file_text, needle_spans
from .paths import norm
from .windows import allow_foreground
from .i18n import tr

TITLE = tr("Ouverture")


def store():
    return QSettings("bibliotheque", "apps")


def load():
    """{extension: route} of the saved choices; damaged entries are ignored."""
    try:
        saved = json.loads(store().value("routes", "{}"))
        found = {extension: routes.clean(route) for extension, route in saved.items()}
    except (ValueError, TypeError, AttributeError):
        return {}
    return {extension: route for extension, route in found.items() if route}


def save(extensions, route):
    """Record a route for these extensions; None forgets them."""
    saved = load()
    for extension in extensions:
        if route is None:
            saved.pop(extension, None)
        else:
            saved[extension] = route
    target = store()
    target.setValue("routes", json.dumps(saved, ensure_ascii=False))
    target.sync()


def runs_when_opened(extension):
    return extension in filetypes.RUNNABLE


def system_label(extension):
    if runs_when_opened(extension):
        return tr("Par défaut : ouvrir le dossier (le système exécuterait ce script)")
    name = routes.system_default_name(extension)
    return tr("Application par défaut de l’ordinateur ({0})").format(name) if name else tr("Application par défaut de l’ordinateur")


def kind_label(extension):
    kind = filetypes.EXTENSIONS.get(extension, "other")
    return cards.language_of(extension) if kind == "code" else filetypes.KINDS[kind][0]


class RouteDialog(QDialog):
    """Pick the application for one or several extensions. `chosen` is the accepted route."""
    def __init__(self, parent, extensions, current=None, asking=False, once=False):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.resize(560, 420)
        self.extensions, self.chosen = list(extensions), None
        names = ", ".join(self.extensions)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("Avec quelle application ouvrir les fichiers {0} ({1}) ?").format(names, kind_label(self.extensions[0])), wordWrap=True, textFormat=Qt.PlainText))

        self.apps = QListWidget()
        self.add_choice(system_label(self.extensions[0]), dict(routes.SYSTEM))
        for name, route in routes.detect_apps(self.extensions[0]):
            self.add_choice(name, route)
        self.other = self.add_choice(tr("Autre programme…"), None)
        layout.addWidget(self.apps)

        self.advanced = QWidget()
        form = QFormLayout(self.advanced)
        form.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.program = QLineEdit()
        browse = QPushButton(tr("Parcourir…"), autoDefault=False)
        browse.clicked.connect(self.browse)
        row.addWidget(self.program)
        row.addWidget(browse)
        form.addRow(tr("Programme"), row)
        self.args, self.project_args = QPlainTextEdit(), QPlainTextEdit()
        for box in (self.args, self.project_args):
            box.setMaximumHeight(70)
        form.addRow(tr("Arguments du fichier"), self.args)
        form.addRow(tr("Arguments du projet"), self.project_args)
        self.mode = QComboBox()
        for text, value in ((tr("Demander"), "ask"), (tr("Seulement le fichier"), "file"), (tr("Le projet"), "project")):
            self.mode.addItem(text, value)
        form.addRow(tr("Fichier de code dans un projet"), self.mode)
        form.addRow(QLabel(tr("Un argument par ligne. Variables : {file}, {project_root} (le dossier du fichier s’il "
                           "n’y a pas de projet), {line}. Sans arguments du projet, seul le fichier est proposé."),
                           wordWrap=True, textFormat=Qt.PlainText))
        layout.addWidget(self.advanced)
        more = QPushButton(tr("Options avancées"), checkable=True, autoDefault=False)
        more.toggled.connect(self.advanced.setVisible)
        layout.addWidget(more)

        self.remember = QCheckBox(tr("Retenir ce choix (modifiable dans Paramètres › Ouverture)"))
        self.remember.setChecked(not once)
        if once:  # "Open with…": a single time unless asked
            self.remember.setText(tr("Toujours utiliser ce choix pour ce format"))
        self.remember.setVisible(asking)
        layout.addWidget(self.remember)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.advanced.hide()
        self.apps.currentItemChanged.connect(lambda item, _: self.show_route(item.data(Qt.UserRole)))
        self.apps.itemDoubleClicked.connect(lambda item: item is not self.other and self.accept())
        self.select(current)

    def add_choice(self, text, route):
        item = QListWidgetItem(text, self.apps)
        item.setData(Qt.UserRole, route)
        return item

    def select(self, current):
        """Start on the saved route, else on the system default."""
        if not current:
            return self.apps.setCurrentRow(0)
        for row in range(self.apps.count()):
            route = self.apps.item(row).data(Qt.UserRole)
            if route and route["program"] == current["program"]:
                self.apps.setCurrentRow(row)
                break
        else:
            self.apps.setCurrentItem(self.other)
        self.show_route(current)

    def show_route(self, route):
        if route is None:  # another program
            self.advanced.show()
            route = {**routes.SYSTEM, "args": ["{file}"]}
        self.program.setText(route["program"])
        self.args.setPlainText("\n".join(route["args"]))
        self.project_args.setPlainText("\n".join(route["project_args"]))
        self.mode.setCurrentIndex(self.mode.findData(route["project"]))

    def browse(self):
        path = QFileDialog.getOpenFileName(self, tr("Choisir un programme"))[0]
        if path:
            self.apps.setCurrentItem(self.other)
            self.program.setText(os.path.normpath(path))

    def route(self):
        """The route described by the fields. Raises LaunchError if it can't work."""
        program = self.program.text().strip()
        if not program:
            if self.apps.currentItem() is self.other:
                raise routes.LaunchError(tr("Choisis un programme."))
            return dict(routes.SYSTEM)
        args = [x for x in self.args.toPlainText().splitlines() if x.strip()] or ["{file}"]
        project_args = [x for x in self.project_args.toPlainText().splitlines() if x.strip()]
        routes.check_arguments(args + project_args)
        routes.resolve_program(program)
        return {"program": program, "args": args, "project_args": project_args, "project": self.mode.currentData()}

    def accept(self):
        try:
            self.chosen = self.route()
        except routes.LaunchError as error:
            return QMessageBox.warning(self, TITLE, str(error))
        super().accept()


def choose(parent, extensions, current=None, asking=False, once=False):
    """(route, remember), or None if cancelled."""
    dialog = RouteDialog(parent, extensions, current, asking, once)
    accepted = dialog.exec() == QDialog.Accepted
    result = (dialog.chosen, dialog.remember.isChecked()) if accepted else None
    dialog.deleteLater()
    return result


def first_line(path, needles):
    """The first line of a text file matching the search, else 1."""
    if needles:
        for number, line in enumerate(file_text(path).splitlines(), 1):
            if needle_spans(norm.__wrapped__(line).split(), needles):  # not cached: these are whole lines
                return number
    return 1


def ask_scope(parent, path, root):
    """True for the project, False for the file, None if cancelled."""
    box = QMessageBox(parent)
    box.setWindowTitle(TITLE)
    box.setTextFormat(Qt.PlainText)
    box.setText(tr("« {0} » fait partie du projet « {1} ».\n{2}").format(path.name, root.name, root))
    project = box.addButton(tr("Ouvrir le projet"), QMessageBox.AcceptRole)
    single = box.addButton(tr("Seulement ce fichier"), QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    clicked = box.clickedButton()
    box.deleteLater()
    return True if clicked is project else False if clicked is single else None


def report(parent, extension, message):
    """An application could not be started: say why and offer to change the choice."""
    box = QMessageBox(QMessageBox.Warning, TITLE, message, QMessageBox.Close, parent)
    box.setTextFormat(Qt.PlainText)
    change = box.addButton(tr("Changer d’application…"), QMessageBox.ActionRole) if modes.visible("routing") else None
    box.exec()
    if change and box.clickedButton() is change:
        result = choose(parent, [extension], load().get(extension))
        if result:
            save([extension], result[0])
    box.deleteLater()


def watch(parent, extension, process, program):
    """Many programs fail right after starting: tell the user when that happens."""
    def check():
        code = process.poll()
        if code not in (None, 0):
            report(parent, extension, tr("Le programme s’est arrêté avec une erreur (code {0}) :\n{1}").format(code, program))
    QTimer.singleShot(2000, parent, check)


def open_entry(library, doc, needles=()):
    """Open an entry that is not a PDF or a project with the application chosen for it."""
    path = Path(doc["path"]).resolve()
    if not routes.routable(path, doc["kind"]):
        return library.open_with_system(doc)
    extension = path.suffix.lower()
    route = load().get(extension)
    if route is None and extension == ".zip":  # browsed here unless an application was chosen
        from . import actions  # actions imports this module
        return actions.browse_archive(library, doc)
    if route is None:
        if not CFG["ask_app"] or not modes.visible("routing"):  # nothing is asked or recorded
            return library.open_with_system(doc)
        result = choose(QApplication.activeWindow() or library, [extension], asking=True)
        if not result:
            return
        route, remember = result
        if remember:
            save([extension], route)
    if not route["program"]:
        return library.open_with_system(doc)
    launch_route(library, doc, path, route, needles)


def launch_route(library, doc, path, route, needles=(), scope=None, line=None):
    """Start a program on an entry. scope: True for its project, False for the file only,
    None to follow the route. Without a line, the first one matching the search is used."""
    extension = path.suffix.lower()
    if not path.is_file():
        return QMessageBox.warning(library, TITLE, tr("Ce fichier n’existe plus :\n{0}").format(path))
    root, use_project = None, False
    if doc["kind"] == "code":
        root = routes.find_project_root(path, library.lib, Path.home(), [doc["source"]] if doc.get("source") else [])
    if scope is not None:
        use_project = bool(scope and root and route["project_args"])
    elif root and route["project_args"]:
        use_project = route["project"] == "project" if route["project"] != "ask" else ask_scope(library, path, root)
        if use_project is None:
            return
    template = route["project_args"] if use_project else route["args"]
    if line is None:
        line = first_line(path, needles) if any("{line}" in x for x in template) else 1
    try:
        allow_foreground()  # Windows otherwise opens another program's window behind this one
        process = routes.launch(route, path, root or path.parent, line, use_project)
    except routes.LaunchError as error:
        return report(library, extension, str(error))
    watch(library, extension, process, route["program"])


def edit_routes(library, parent):
    """The Settings editor: every format and the application that opens it."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Applications par format"))
    dialog.resize(620, 520)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(14, 14, 14, 14)
    layout.setSpacing(10)
    layout.addWidget(QLabel(tr("Sélectionne un ou plusieurs formats. Les PDF suivent le réglage « Ouvrir les documents »."),
                            wordWrap=True))
    listed = QTreeWidget(selectionMode=QAbstractItemView.ExtendedSelection, rootIsDecorated=False)
    listed.setHeaderLabels([tr("Format"), tr("Langage ou type"), tr("Application")])
    layout.addWidget(listed)
    present = {Path(d["path"]).suffix.lower() for d in library.docs if routes.routable(d["path"], d["kind"])}
    added = set()

    def described(extension, route):
        if route is None:
            return tr("Demander") if CFG["ask_app"] else tr("Par défaut de l’ordinateur")
        if not route["program"]:
            return tr("Dossier du fichier") if runs_when_opened(extension) else tr("Par défaut de l’ordinateur")
        return Path(route["program"]).stem

    def fill():
        saved, chosen = load(), {x.text(0) for x in listed.selectedItems()}
        listed.clear()
        known = {e for e, kind in filetypes.EXTENSIONS.items() if kind != filetypes.PDF}
        first = present | set(saved) | added  # the formats in use come first
        for extension in sorted(first) + sorted(known - first):
            item = QTreeWidgetItem(listed, [extension, kind_label(extension), described(extension, saved.get(extension))])
            item.setSelected(extension in chosen)
        for column in range(2):
            listed.resizeColumnToContents(column)

    def selected():
        return [x.text(0) for x in listed.selectedItems()]

    def change(*_):
        extensions = selected()
        if extensions:
            result = choose(dialog, extensions, load().get(extensions[0]))
            if result:
                save(extensions, result[0])
                fill()

    def forget():
        save(selected(), None)
        fill()

    def add():
        text, ok = QInputDialog.getText(dialog, tr("Ajouter un format"), tr("Extension (par exemple .blend) :"))
        extension = "." + text.strip().lower().lstrip(".")
        if ok and len(extension) > 1:
            if not routes.routable("x" + extension, filetypes.EXTENSIONS.get(extension, "other")):
                return QMessageBox.information(dialog, TITLE, tr("{0} garde l’ouverture par défaut.").format(extension))
            added.add(extension)
            fill()
    listed.itemDoubleClicked.connect(change)
    row = QHBoxLayout()
    for text, action in ((tr("Choisir l’application…"), change), (tr("Oublier le choix"), forget), (tr("Ajouter un format…"), add),
                         (tr("Fermer"), dialog.accept)):
        button = QPushButton(text, autoDefault=False)
        button.clicked.connect(lambda _, a=action: a())
        row.addWidget(button)
    layout.addLayout(row)
    fill()
    dialog.exec()
    dialog.deleteLater()
