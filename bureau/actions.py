"""The actions on an entry shared by the grid, the preview panel, the detached windows and
the Planner: open, quick preview, open with, project or file only, copy the path."""
# Path from repository root: bureau/actions.py
from pathlib import Path

from . import filetypes, modes, programmer, quickview, route_dialogs, routes
from ._qt import QApplication, QDesktopServices, QHBoxLayout, QMenu, QMessageBox, QPushButton, QUrl, QWidget
from .windows import bring_to_front


def search_needles(library):
    return library.needles if library.filter_key and library.filter_key[0] else ()


def open_entry(library, i):
    """The configured default route, exactly like a double-click."""
    library.open_document(i, library.hits.get(i), search_needles(library))


def quick_preview(library, key, parent=None):
    i = library.number.get(key)
    if i is None:
        return
    if library.quick:
        try:
            library.quick.close()
        except RuntimeError:  # already deleted by Qt
            pass
    library.quick = quickview.QuickView(parent or library, library, library.docs[i])
    bring_to_front(library.quick)
    return library.quick


def open_in_editor(library, key, path, line=1, parent=None):
    """Open a text file shown by a preview: a file entry, or a file of a project entry. The
    application chosen for the format is used, else an installed editor, else the computer's
    own. A code file of a project follows the project choice of its route."""
    i = library.number.get(key)
    if i is None:
        return
    doc = library.docs[i]
    if doc["kind"] == filetypes.PROJECT:
        doc = as_file(doc, path)
    path = Path(path).resolve()
    route = route_dialogs.load().get(path.suffix.lower())
    if route is None:
        suffix = path.suffix.lower()
        route = next((found for _, found in routes.detect_apps(suffix if suffix in filetypes.EXTENSIONS else ".txt")), None)
    library.record_open(doc["key"])
    if not (route and route["program"]):
        return library.open_with_system(doc)
    scope = None if modes.visible("projects") else False
    route_dialogs.launch_route(library, doc, path, route, search_needles(library), scope, line if line > 1 else None)


def editor_opener(library, doc, parent=None):
    """edit(path, line) for the preview of this entry."""
    key = doc["key"]
    return lambda path, line=1: open_in_editor(library, key, path, line, parent)


def can_open_with(doc):
    return doc["kind"] == filetypes.PDF or routes.routable(doc["path"], doc["kind"])


def open_with(library, i, parent=None):
    """Choose an application for this once, or for the format when asked to remember."""
    doc = library.docs[i]
    path = Path(doc["path"]).resolve()
    extension, pdf = path.suffix.lower(), doc["kind"] == filetypes.PDF
    current = None if pdf else route_dialogs.load().get(extension)
    result = route_dialogs.choose(parent or library, [extension], current, asking=not pdf, once=True)
    if not result:
        return
    route, remember = result
    if remember and not pdf:
        route_dialogs.save([extension], route)
    library.record_open(doc["key"])
    if not route["program"]:
        return library.open_with_system(doc)
    route_dialogs.launch_route(library, doc, path, route, search_needles(library))


def project_of(library, doc):
    """The project holding a code file, or None."""
    if doc["kind"] != "code":
        return None
    return routes.find_project_root(doc["path"], library.lib, Path.home(), [doc["source"]] if doc.get("source") else [])


def open_project_of(library, i, parent=None):
    """Open the project around a code file, on the file, with an editor that can open folders."""
    doc = library.docs[i]
    path, root = Path(doc["path"]).resolve(), project_of(library, doc)
    if not root:
        return QMessageBox.warning(parent or library, "Projet", "Ce fichier n’est plus dans un projet.")
    open_root(library, doc, path, root, parent)


def open_root(library, doc, path, root, parent=None):
    """Open a project folder on one of its files."""
    route = route_dialogs.load().get(path.suffix.lower())
    if not (route and route["program"] and route["project_args"]):
        route = next((found for _, found in routes.detect_apps(path.suffix) if found["project_args"]), None)
    library.record_open(doc["key"])
    if route:
        return route_dialogs.launch_route(library, doc, path, route, search_needles(library), True)
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(root))):
        QMessageBox.warning(parent or library, "Projet", f"Impossible d’ouvrir :\n{root}")


def open_file_only(library, i):
    open_file(library, library.docs[i])


def open_file(library, doc):
    path = Path(doc["path"]).resolve()
    route = route_dialogs.load().get(path.suffix.lower())
    library.record_open(doc["key"])
    if not (route and route["program"]):
        return library.open_with_system(doc)
    route_dialogs.launch_route(library, doc, path, route, search_needles(library), False)


def as_file(doc, path):
    """A file of a project entry, as the routing feature expects a code file. The search for
    its project root may go up to the folder holding the project."""
    return {**doc, "kind": "code", "path": path, "source": str(Path(doc["path"]).parent)}


def open_project_root(library, i, parent=None):
    doc = library.docs[i]
    files = filetypes.key_files(doc["path"])
    if not files:
        return library.open_in_vscode(doc["path"], parent)
    open_root(library, as_file(doc, files[0]), files[0].resolve(), Path(doc["path"]).resolve(), parent)


def copy_paths(library, chosen):
    paths = dict.fromkeys(str(library.docs[i]["path"]) for i in chosen)
    QApplication.clipboard().setText("\n".join(paths))


def add_actions(menu, library, i, chosen, parent):
    """The top of a document's menu. Indexes are looked up again when an action runs."""
    doc = library.docs[i]
    key, keys_chosen = doc["key"], [library.docs[x]["key"] for x in chosen]

    def act(run):
        return lambda *_: key in library.number and run(library.number[key])
    menu.addAction("Ouvrir", act(lambda n: open_entry(library, n)))
    menu.addAction("Aperçu rapide\tEspace", act(lambda n: quick_preview(library, key, parent)))
    if modes.visible("routing") and can_open_with(doc):
        menu.addAction("Ouvrir avec…", act(lambda n: open_with(library, n, parent)))
    projects = modes.visible("projects")
    if projects and doc["kind"] == filetypes.PROJECT and programmer.active():
        files = filetypes.key_files(doc["path"])
        if files:
            menu.addAction("Ouvrir la racine du projet dans l’éditeur",
                           act(lambda n: open_project_root(library, n, parent)))
            single = menu.addMenu("Ouvrir un fichier seulement")
            for path in files:
                single.addAction(path.name.replace("&", "&&"),
                                 act(lambda n, p=path: open_file(library, as_file(library.docs[n], p))))
    root = project_of(library, doc) if projects else None
    if root:
        name = root.name.replace("&", "&&")
        menu.addAction(f"Ouvrir le projet « {name} »", act(lambda n: open_project_of(library, n, parent)))
        menu.addAction("Ouvrir seulement le fichier", act(lambda n: open_file_only(library, n)))
    menu.addAction("Copier les chemins" if len(chosen) > 1 else "Copier le chemin",
                   lambda *_: copy_paths(library, [library.number[k] for k in keys_chosen if k in library.number]))


def buttons(library, doc):
    """The row of actions above a preview."""
    row_widget = QWidget()
    row = QHBoxLayout(row_widget)
    row.setContentsMargins(0, 0, 0, 0)
    key = doc["key"]
    for text, run in (("Ouvrir", lambda i: open_entry(library, i)),
                      ("Aperçu rapide", lambda i: quick_preview(library, key, row_widget.window()))):
        button = QPushButton(text, autoDefault=False)
        button.clicked.connect(lambda _, r=run: key in library.number and r(library.number[key]))
        row.addWidget(button)
    more = QPushButton("Actions", autoDefault=False)
    menu = QMenu(more)

    def fill():
        menu.clear()
        i = library.number.get(key)
        if i is not None:
            add_actions(menu, library, i, [i], row_widget.window())
    menu.aboutToShow.connect(fill)
    more.setMenu(menu)
    row.addWidget(more)
    row.addStretch()
    return row_widget
