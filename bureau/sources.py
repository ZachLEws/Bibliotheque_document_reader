"""Folders scanned besides the library folder, and the background scan of them."""
# Path from repository root: bureau/sources.py
import os
import shutil
import sys
import threading
from pathlib import Path

from . import drives, filetypes
from .i18n import tr


def canonical(path):
    """The real absolute form of a folder, with links and "~" resolved."""
    return os.path.realpath(os.path.expanduser(str(path)))


def inside(path, folder):
    """True if path is folder or somewhere under it. Both canonical."""
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    return path == folder or path.startswith(os.path.join(folder, ""))


def same_folder(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:  # one of them is missing or unreadable
        return os.path.normcase(a) == os.path.normcase(b)


def standard_folders():
    """Documents, Desktop and Downloads as this computer defines them."""
    from ._qt import QStandardPaths
    home, found = canonical(Path.home()), []
    for place in (QStandardPaths.DocumentsLocation, QStandardPaths.DesktopLocation, QStandardPaths.DownloadLocation):
        folder = QStandardPaths.writableLocation(place)
        if folder and not same_folder(canonical(folder), home):  # not the whole home folder
            found.append(folder)
    return found


def user_folder():
    return Path.home()


def resolve_roots(scope, extra, data_folder, library):
    """The canonical folders to scan besides the library, deepest first. Folders already
    covered by the library are left out. Overlapping folders are all kept: the scan walks
    each directory once."""
    chosen = standard_folders() if scope == "documents" else extra if scope == "custom" else []
    data_folder, library, roots = canonical(data_folder), canonical(library), []
    for folder in chosen:
        if not isinstance(folder, str) or not folder.strip():
            continue
        root = canonical(folder)
        if inside(root, library) or same_folder(root, data_folder) or any(same_folder(root, r) for r in roots):
            continue
        roots.append(root)
    return sorted(roots, key=lambda r: (-len(Path(r).parts), os.path.normcase(r)))


OK, MISSING, UNAVAILABLE, UNREADABLE = "ok", "missing", "unavailable", "unreadable"

# {scanned folder: serial number of the disk it was on}, for folders not on the system disk
VOLUMES = {}
OTHER_DISK = (tr("Un autre disque est à cet emplacement. Rebranche le bon, ou retire le dossier de la liste "
              "puis ajoute-le de nouveau."))


def other_disk(path):
    """True if a scanned folder holding this path is now on another disk than before, such as a
    second USB device taking the same drive letter. What is missing there was not deleted."""
    path = os.path.abspath(path)
    root = max((r for r in VOLUMES if inside(path, r)), key=len, default=None)
    if root is None:
        return False
    current = drives.volume_id(root)
    return current is not None and current != VOLUMES[root]


def listing(folder):
    """The names in a folder. Raises OSError."""
    with os.scandir(folder) as entries:
        return {os.path.normcase(entry.name) for entry in entries}


def state(path, bases=()):
    """(state, reason). MISSING is only said when the folder that should hold the file can be
    read and does not: an error or an absent drive is never taken for a deletion.
    bases: the scanned folders, which must themselves be there."""
    path = os.path.abspath(path)
    if other_disk(path):
        return UNAVAILABLE, OTHER_DISK
    try:
        os.stat(path)
        return OK, ""
    except (FileNotFoundError, NotADirectoryError):
        pass
    except (OSError, ValueError) as error:
        return UNREADABLE, getattr(error, "strerror", None) or str(error)
    base = next((b for b in map(os.path.abspath, bases) if inside(path, b)), None)
    try:
        if base:
            listing(base)
    except OSError:
        return UNAVAILABLE, tr("Dossier inaccessible (disque débranché ?) : {0}").format(base)
    child, parent = path, os.path.dirname(path)
    while True:
        try:
            names = listing(parent)
            break
        except FileNotFoundError:
            if parent == os.path.dirname(parent):
                return UNAVAILABLE, tr("Disque ou partage absent.")
            child, parent = parent, os.path.dirname(parent)
        except OSError as error:
            return UNREADABLE, error.strerror or str(error)
    if os.path.normcase(os.path.basename(child)) in names:  # there, but leads nowhere
        return UNAVAILABLE, tr("Lien dont la cible est inaccessible.")
    # outside the scanned folders, a whole folder that is gone may be an unplugged drive
    if not base and child != path:
        return UNAVAILABLE, tr("Dossier introuvable : {0}").format(child)
    return MISSING, ""


# Installed software: the folder is a group, but its thousands of files are not listed
CLOSED_FOLDERS = frozenset(("epic games", "steamapps", "steamlibrary"))
# Downloaded libraries inside a project: not the user's files
PROJECT_DEPENDENCIES = frozenset(("vendor", "pods"))
# Folders Windows and other programs expect under these names
SYSTEM_FOLDERS = frozenset(("appdata", "desktop", "documents", "downloads", "pictures", "music", "videos", "saved games",
                            "favorites", "contacts", "links", "searches", "3d objects"))


def vscode_command(folder):
    """The command opening a folder in VS Code, or None if it is not installed.
    The "code.cmd" script is never run: a folder name could be read as a command."""
    found = shutil.which("code")
    if sys.platform == "darwin":
        if os.path.isdir("/Applications/Visual Studio Code.app"):
            return ["open", "-a", "Visual Studio Code", str(folder)]
    elif sys.platform == "win32":
        places = [Path(os.environ[name]) / part for name, part in (
            ("LOCALAPPDATA", "Programs/Microsoft VS Code"), ("ProgramFiles", "Microsoft VS Code"),
            ("ProgramFiles(x86)", "Microsoft VS Code")) if os.environ.get(name)]
        if found:  # <install>/bin/code.cmd
            places.append(Path(found).parent.parent)
        program = next((x / "Code.exe" for x in places if (x / "Code.exe").is_file()), None)
        return [str(program), str(folder)] if program else None
    return [found, str(folder)] if found else None


def read_options(kind, skip=()):
    """How filetypes.scan reads a folder of this kind ("library", "home", "source" or
    "projects"), the same as when it is read as a whole."""
    if kind == "library":
        return {}
    options = {"broad": True, "skip": {os.path.normcase(canonical(folder)) for folder in skip}}
    if kind == "home":
        options.update(everything=True, closed=CLOSED_FOLDERS, never_project=SYSTEM_FOLDERS,
                       projects={**options, "closed": PROJECT_DEPENDENCIES, "detect": False})
    elif kind == "projects":
        options.update(closed=CLOSED_FOLDERS, never_project=SYSTEM_FOLDERS | {"onedrive"})
    return options


class HomeScan:
    """Every folder and file of the user's home folder, listed on a thread."""
    def __init__(self, home, skip=()):
        self.home = canonical(home)
        self.skip = {os.path.normcase(canonical(folder)) for folder in skip}
        self.found, self.folders, self.offline, self.errors = {}, set(), set(), []
        self.within = {}  # the files inside projects, found only by searching
        self.count, self.cancelled, self.failed = 0, threading.Event(), False
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    @property
    def running(self):
        return self.thread.is_alive()

    def cancel(self):
        self.cancelled.set()

    def tick(self):
        self.count += 1

    def error(self, path, error):
        self.errors.append((str(path), str(error)))

    def run(self):
        try:
            self.found = filetypes.scan(self.home, self.error, broad=True, skip=self.skip, cancelled=self.cancelled.is_set,
                                        progress=self.tick, offline=self.offline, folders=self.folders,
                                        everything=True, closed=CLOSED_FOLDERS, never_project=SYSTEM_FOLDERS)
            for project, values in list(self.found.items()):
                if values[3] == filetypes.PROJECT:
                    self.list_project(project)
        except Exception as error:
            self.failed = True
            self.error(self.home, error)


    def list_project(self, project):
        offline = set()
        try:
            inside_ = filetypes.scan(os.path.join(self.home, project), self.error, broad=True, skip=self.skip,
                                     cancelled=self.cancelled.is_set, progress=self.tick, offline=offline,
                                     closed=PROJECT_DEPENDENCIES, detect=False)
        except OSError as error:
            return self.error(project, error)
        self.within.update((f"{project}/{key}", values) for key, values in inside_.items())
        self.offline.update(f"{project}/{key}" for key in offline)


class ProjectScan(HomeScan):
    """Only the projects of the user's folder, for the Programmer workspace. Nothing is moved."""
    def run(self):
        try:
            found = filetypes.scan(self.home, self.error, broad=True, skip=self.skip, cancelled=self.cancelled.is_set,
                                   progress=self.tick, closed=CLOSED_FOLDERS,
                                   never_project=SYSTEM_FOLDERS | {"onedrive"})
        except Exception as error:
            self.failed = True
            return self.error(self.home, error)
        base = Path(self.home)
        for relative, values in found.items():
            if values[3] == filetypes.PROJECT:
                path = base / relative
                # keyed and described like the entries of scanned folders; its root is the folder around it
                self.found[path.as_posix()] = (*values, str(path.parent))


class SourceScan:
    """Scans the roots on a thread. Read the results once `running` is False."""
    def __init__(self, roots, library, skip=()):
        self.roots, self.library = list(roots), canonical(library)
        self.skip = {os.path.normcase(canonical(folder)) for folder in skip}
        # key (full path): (mtime_ns, size, added, kind, root)
        self.found, self.offline, self.errors, self.done = {}, set(), [], []
        self.count, self.cancelled = 0, threading.Event()
        self.current, self.away = "", {}  # the root being read, and {root that was not there: why}
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    @property
    def running(self):
        return self.thread.is_alive()

    def cancel(self):
        self.cancelled.set()

    def tick(self):
        self.count += 1

    def error(self, path, error):
        self.errors.append((str(path), str(error)))

    def lost(self, root, why):
        self.away[root] = why
        self.error(root, why)

    def run(self):
        visited = {os.path.normcase(self.library)}  # listed by the library's own scan
        for root in self.roots:
            if self.cancelled.is_set():
                return
            offline, self.current = set(), root
            if other_disk(root):
                self.lost(root, OTHER_DISK)
                continue
            try:
                found = filetypes.scan(root, self.error, broad=True, visited=visited, skip=self.skip,
                                       cancelled=self.cancelled.is_set, progress=self.tick, offline=offline)
            except Exception as error:  # reported to the user; the other folders are still scanned
                self.lost(root, str(error))
                continue
            try:  # unplugged while it was read: what was not seen is not missing
                os.scandir(root).close()
                if other_disk(root):
                    self.lost(root, OTHER_DISK)
                    continue
            except OSError as error:
                self.lost(root, str(error))
                continue
            base = Path(root)
            for relative, values in found.items():
                key = (base / relative).as_posix()
                self.found[key] = (*values, root)
                if relative in offline:
                    self.offline.add(key)
            if not self.cancelled.is_set():
                self.done.append(root)

    def unreadable(self, path):
        """True if something on the way to this path could not be read."""
        return any(inside(path, bad) for bad, _ in self.errors)

    def refreshed(self, root, covered, errors):
        """Parts of a root were read again since the scan: they count as scanned."""
        parts = [os.path.normpath(os.path.join(root, part)) for part in covered]
        self.errors = [x for x in self.errors if not any(inside(os.path.normpath(x[0]), p) for p in parts)] + errors
        if root not in self.done:
            self.done.append(root)

    def confirmed_missing(self, key):
        """True only if a completed scan covered this file and it is no longer there."""
        path = os.path.normpath(key)
        return (any(inside(path, root) for root in self.done) and not self.unreadable(path)
                and state(path, self.done)[0] == MISSING)
