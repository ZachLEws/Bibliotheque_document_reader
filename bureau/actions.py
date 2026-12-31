"""The actions on an entry shared by the grid, the preview panel, the detached windows and
the Planner: open, quick preview, open with, project or file only, copy the path."""
# Path from repository root: bureau/actions.py
from pathlib import Path

from . import (compare, editor, filetypes, indexing, modes, programmer, quickview, reader, reading, reveal, richdoc, richeditor, route_dialogs, routes,
               sheeteditor, sheets, slideeditor, slides,
               textfile, zipbrowser)
from ._qt import QApplication, QDesktopServices, QFileDialog, QHBoxLayout, QMenu, QMessageBox, QPushButton, QUrl, QWidget
from .paths import nfc
from .windows import bring_to_front
from .i18n import tr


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


def read_entry(library, i):
    """The reading view of an entry, the same window if it is already open."""
    doc = library.docs[i]
    window = library.readers.get(doc["key"])
    if not window:
        library.record_open(doc["key"])
        window = library.readers[doc["key"]] = reader.Reader(library, doc)
    bring_to_front(window)
    return window


def open_in_editor(library, key, path, line=None, parent=None):
    """Open a text file shown by a preview: a file entry, or a file of a project entry. The
    application chosen for the format is used, else an installed editor, else the computer's
    own. A code file of a project follows the project choice of its route.
    key None: the project of a project window, which is not one of its entries."""
    if key is None:
        relative = Path(path).relative_to(library.lib).as_posix()
        doc = {"kind": filetypes.PROJECT, "path": library.lib, "key": nfc(relative)}
    else:
        i = library.number.get(key)
        if i is None:
            return
        doc = library.docs[i]
    if doc["kind"] == filetypes.PROJECT:
        doc = as_file(doc, Path(path))
    path = Path(path).resolve()
    route = route_dialogs.load().get(path.suffix.lower())
    if route is None:
        suffix = path.suffix.lower()
        route = next((found for _, found in routes.detect_apps(suffix if suffix in filetypes.EXTENSIONS else ".txt")), None)
    library.record_open(doc["key"])
    if not (route and route["program"]):
        return library.open_with_system(doc)
    scope = None if modes.visible("projects") else False
    route_dialogs.launch_route(library, doc, path, route, search_needles(library), scope, line)


def editor_opener(library, doc, parent=None):
    """edit(path, line) for the preview of this entry. Without a line, the search decides."""
    key = doc["key"]
    return lambda path, line=None: open_in_editor(library, key, path, line, parent)


def can_edit(path):
    return textfile.editable(path) or richdoc.editable(path) or sheets.editable(path) or slides.editable(path)


def editable_files(doc):
    """What « Modifier le texte » can edit: the file of the entry, or the text files at the top of a project."""
    files = filetypes.key_files(doc["path"]) if doc["kind"] == filetypes.PROJECT else [Path(doc["path"])]
    if doc["kind"] in (filetypes.PDF, "image"):
        return []
    return [path for path in files if can_edit(path)]


def edit_file(library, key, path, parent=None):
    """The editor of one file, the same window if it is already open."""
    i = library.number.get(key)
    if i is None:
        return
    path = Path(path).resolve()
    for window in library.editors:
        if window.path == path:
            bring_to_front(window)
            return window

    def saved(_):
        library.previewed = None
        library.check_folder()  # the card, the search and the preview follow the new content
        library.preview_delay.start()
    try:
        window = make_editor(path, saved)
    except textfile.NotEditable as reason:
        QMessageBox.information(parent or library, tr("Modifier"),
                                tr("{0}\n\nUtilise « Ouvrir » pour l’ouvrir avec une application externe.").format(reason))
        return
    library.record_open(library.docs[i]["key"])
    library.editors.append(window)
    window.finished.connect(lambda _: window in library.editors and library.editors.remove(window))
    window.destroyed.connect(lambda *_: window in library.editors and library.editors.remove(window))
    bring_to_front(window)
    window.recover()
    return window


def editor_kind(path, kind):
    """The editor of a file: "table", "slides", "formatted", "text" or None."""
    if kind in (filetypes.PDF, "image") or not can_edit(path):
        return None
    if sheets.editable(path):
        return "table"
    if slides.editable(path):
        return "slides"
    return "formatted" if richdoc.editable(path) else "text"


def make_editor(path, saved):
    """The editor for this format. A CSV file the table can't hold is edited as text."""
    if sheets.editable(path):
        try:
            return sheeteditor.SheetEditor(path, saved)
        except textfile.NotEditable:
            if not textfile.editable(path):
                raise
    if slides.editable(path):
        return slideeditor.SlideEditor(path, saved)
    return (richeditor.DocumentEditor if richdoc.editable(path) else editor.Editor)(path, saved)


def close_editors(library):
    """Close every editor. False if the user kept one open, so nothing else should close."""
    for window in list(library.editors):
        bring_to_front(window)
        if not window.close():
            return False
        if window in library.editors:
            library.editors.remove(window)
    return True


def choose_file(library, key, parent=None):
    """Edit any code or text file of a project, picked in its folder."""
    i = library.number.get(key)
    if i is None:
        return
    patterns = " ".join("*" + suffix for suffix in sorted(indexing.PLAIN))
    name, _ = QFileDialog.getOpenFileName(parent or library, tr("Modifier un fichier du projet"), str(library.docs[i]["path"]),
                                          tr("Code et texte ({0});;Tous les fichiers (*)").format(patterns))
    if not name:
        return
    if not can_edit(name):
        return QMessageBox.information(parent or library, tr("Modifier"), tr("Ce format n’est pas un fichier de code ou de texte."))
    return edit_file(library, key, name, parent)


def file_menu(menu, run, choose, files):
    """The files at the top of a project, then any other of its files."""
    for path in files:
        menu.addAction(path.name.replace("&", "&&"), lambda *_, p=path: run(p))
    if files:
        menu.addSeparator()
    menu.addAction(tr("Autre fichier du projet…"), lambda *_: choose())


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


def browse_archive(library, doc, parent=None):
    """The ZIP browser of an entry. From there the archive can still go to another application."""
    return zipbrowser.show(library, doc, lambda: open_file(library, doc), parent)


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
        return QMessageBox.warning(parent or library, tr("Projet"), tr("Ce fichier n’est plus dans un projet."))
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
        QMessageBox.warning(parent or library, tr("Projet"), tr("Impossible d’ouvrir :\n{0}").format(root))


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


def compare_entry(library, i, chosen=(), parent=None):
    """The PDF viewer with its second document, or the line by line comparison of text files.
    With two entries selected, the other one is shown beside this one."""
    doc = library.docs[i]
    others = [library.docs[x] for x in chosen if x != i] if len(chosen) == 2 else []
    if doc["kind"] == filetypes.PDF:
        return library.compare_pdf(i, others[0]["key"] if others else None)
    try:
        window = compare.TextCompare(library, doc, others[0]["path"] if others else None)
    except compare.Unreadable as reason:
        return QMessageBox.information(parent or library, tr("Comparer"), str(reason))
    library.comparisons.append(window)
    window.finished.connect(lambda _: window in library.comparisons and library.comparisons.remove(window))
    bring_to_front(window)
    return window


def add_actions(menu, library, i, chosen, parent):
    """The top of a document's menu. Indexes are looked up again when an action runs."""
    doc = library.docs[i]
    key, keys_chosen = doc["key"], [library.docs[x]["key"] for x in chosen]

    def act(run):
        return lambda *_: key in library.number and run(library.number[key])
    menu.addAction(tr("Ouvrir"), act(lambda n: open_entry(library, n)))
    menu.addAction(tr("Aperçu rapide\tEspace"), act(lambda n: quick_preview(library, key, parent)))
    if doc["kind"] != filetypes.PROJECT:
        if reading.supported(doc["path"], doc["kind"]):
            menu.addAction(tr("Lire sans distraction"), act(lambda n: read_entry(library, n)))
        else:
            menu.addAction(tr("Lire sans distraction (format non pris en charge)")).setEnabled(False)
    if doc["kind"] != filetypes.PROJECT and Path(doc["path"]).suffix.lower() == ".zip":
        menu.addAction(tr("Parcourir l’archive…"), act(lambda n: (
            library.record_open(key), browse_archive(library, library.docs[n], parent))))
    files = editable_files(doc)
    if doc["kind"] == filetypes.PROJECT:
        file_menu(menu.addMenu(tr("Modifier un fichier")), lambda path: edit_file(library, key, path, parent),
                  lambda: choose_file(library, key, parent), files)
    elif files:
        menu.addAction(tr("Modifier le texte"), act(lambda n: edit_file(library, key, files[0], parent)))
    else:
        legacy = Path(doc["path"]).suffix.lower() in (*richdoc.LEGACY, *sheets.LEGACY, *slides.LEGACY)
        menu.addAction(tr("Modifier le texte ({0})").format(tr('lecture seule') if legacy else tr('aperçu seulement'))).setEnabled(False)
    if modes.visible("routing") and can_open_with(doc):
        menu.addAction(tr("Ouvrir avec…"), act(lambda n: open_with(library, n, parent)))
    if modes.visible("windows") and doc["kind"] != filetypes.PROJECT:
        if doc["kind"] == filetypes.PDF or compare.comparable(doc["path"]):
            indexes = lambda: [library.number[k] for k in keys_chosen if k in library.number]
            menu.addAction(tr("Comparer avec…"), act(lambda n: compare_entry(library, n, indexes(), parent)))
        else:
            menu.addAction(tr("Comparer (format non pris en charge)")).setEnabled(False)
    projects = modes.visible("projects")
    if doc["kind"] == filetypes.PROJECT and programmer.active():
        from . import project_dialog  # it uses this module
        menu.addAction(tr("Accueil du projet…"), act(lambda n: project_dialog.show_home(library, key)))
    if projects and doc["kind"] == filetypes.PROJECT and programmer.active():
        files = filetypes.key_files(doc["path"])
        if files:
            menu.addAction(tr("Ouvrir la racine du projet dans l’éditeur"),
                           act(lambda n: open_project_root(library, n, parent)))
            single = menu.addMenu(tr("Ouvrir un fichier seulement"))
            for path in files:
                single.addAction(path.name.replace("&", "&&"),
                                 act(lambda n, p=path: open_file(library, as_file(library.docs[n], p))))
    root = project_of(library, doc) if projects else None
    if root:
        name = root.name.replace("&", "&&")
        menu.addAction(tr("Ouvrir le projet « {0} »").format(name), act(lambda n: open_project_of(library, n, parent)))
        menu.addAction(tr("Ouvrir seulement le fichier"), act(lambda n: open_file_only(library, n)))
    menu.addAction(reveal.title(), lambda *_: reveal.show(doc["path"], parent))
    menu.addAction(tr("Copier les chemins") if len(chosen) > 1 else tr("Copier le chemin"),
                   lambda *_: copy_paths(library, [library.number[k] for k in keys_chosen if k in library.number]))


def buttons(library, doc):
    """The row of actions above a preview."""
    row_widget = QWidget()
    row = QHBoxLayout(row_widget)
    row.setContentsMargins(0, 0, 0, 0)
    key = doc["key"]
    for text, run in ((tr("Ouvrir"), lambda i: open_entry(library, i)),
                      (tr("Aperçu rapide"), lambda i: quick_preview(library, key, row_widget.window()))):
        button = QPushButton(text, autoDefault=False)
        button.clicked.connect(lambda _, r=run: key in library.number and r(library.number[key]))
        row.addWidget(button)
    row.addWidget(edit_button(library, doc, row_widget))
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


def edit_button(library, doc, holder, before=None):
    """« Modifier le texte » beside the preview and opening. It stays visible, disabled, for the
    formats that are only previewed. before() runs first, to close the window holding it."""
    key, files = doc["key"], editable_files(doc)
    project = doc["kind"] == filetypes.PROJECT
    button = QPushButton(tr("Modifier le texte"), autoDefault=False)
    button.setEnabled(project or bool(files))
    if not (project or files):
        button.setToolTip(richdoc.read_only_reason(doc["path"]))

    def leave():
        parent = None if before else holder.window()
        if before:
            before()
        return parent

    def run(path):
        edit_file(library, key, path, leave())
    if project:
        menu = QMenu(button)
        file_menu(menu, run, lambda: choose_file(library, key, leave()), files)
        button.setMenu(menu)
    elif files:
        button.clicked.connect(lambda _: run(files[0]))
    return button
