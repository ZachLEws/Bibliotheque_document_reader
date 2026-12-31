"""Which files and folders are library entries. No Qt, so it is easy to test."""
# Path from repository root: bureau/filetypes.py
import os
from pathlib import Path
from .i18n import tr

PDF, PROJECT = "pdf", "project"

# kind: (French label, extensions)
KINDS = {
    PDF: ("PDF", "pdf"),
    "document": ("Document", "doc docx docm odt rtf pages epub"),
    "presentation": (tr("Présentation"), "ppt pptx pptm pps ppsx odp key"),
    "spreadsheet": (tr("Feuille de calcul"), "xls xlsx xlsm ods csv tsv numbers"),
    "image": ("Image", "png jpg jpeg gif bmp webp tif tiff svg heic avif"),
    "code": (tr("Code ou texte"), "txt md markdown rst tex log py pyw ipynb js mjs cjs ts jsx tsx java kt c h cpp hpp cc cs go rs rb "
                              "php swift scala lua r sql sh bash zsh ps1 bat cmd vbs html htm css scss less vue svelte json "
                              "jsonc xml yaml yml toml ini cfg conf"),
    "archive": (tr("Archive"), "zip 7z rar tar gz tgz bz2 xz"),
    "video": (tr("Vidéo"), "mp4 m4v mov avi mkv webm wmv mpg mpeg"),
    "audio": ("Audio", "mp3 wav m4a aac flac ogg opus wma aiff mid midi"),
    "other": (tr("Fichier"), ""),  # only listed when the whole user folder is shown
}
EXTENSIONS = {"." + extension: kind for kind, (_, extensions) in KINDS.items() for extension in extensions.split()}

# Opening these with the system's default application could run them
RUNNABLE = frozenset(".py .pyw .js .mjs .cjs .sh .bash .zsh .ps1 .bat .cmd .vbs .rb .php .lua .exe .msi .com .scr .lnk "
                     ".url .reg .jar .vbe .wsf .hta .msc .cpl .appref-ms".split())

PROJECT_MARKERS = frozenset((".git", "pyproject.toml", "package.json", "cargo.toml", "go.mod", ".vscode"))
READMES = ("readme.md", "readme.rst", "readme.txt", "readme")
MANIFESTS = ("pyproject.toml", "requirements.txt", "setup.py", "pipfile", "package.json", "tsconfig.json", "cargo.toml",
             "go.mod", "composer.json", "gemfile", "pom.xml", "build.gradle", "build.gradle.kts", "pubspec.yaml")
# Dependency, build, cache and VCS folders. Folders starting with a dot are skipped too.
IGNORED_FOLDERS = frozenset((".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
                             ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"))
IGNORED_FILES = frozenset(("desktop.ini",))
# Also skipped outside the library, where whole user folders are scanned
BROAD_IGNORED_FOLDERS = frozenset(("appdata", "$recycle.bin", "system volume information", "site-packages", "cache",
                                   "caches", "tmp", "temp", "__macosx"))
HIDDEN, ONLINE_ONLY = 0x2 | 0x4, 0x1000 | 0x400000  # Windows file attributes: hidden or system, not downloaded
MAC_HIDDEN = 0x8000


def kind_of(name):
    """The kind of a file from its name, or None if it is not a library entry."""
    name = os.path.basename(str(name))
    kind = EXTENSIONS.get(os.path.splitext(name)[1].lower())
    if name.startswith(("._", "~$")) or name.lower() in IGNORED_FILES:
        return None
    if name.startswith(".") and kind != PDF:  # hidden PDFs have always been listed
        return None
    return kind


def is_pdf(path):
    """True only for what the PDF tools may be given."""
    return Path(path).suffix.lower() == ".pdf" and not os.path.isdir(path)


def ignored_folder(name):
    return name.startswith(".") or name.casefold() in IGNORED_FOLDERS


def has_project_marker(names):
    """True if a folder holding these names is a project."""
    return any(n.casefold() in PROJECT_MARKERS or n.casefold().endswith(".sln") for n in names)


def key_files(folder):
    """The README, then the manifests, at the top of a project. Links are not followed and
    online-only files are left out: reading one would download it."""
    try:
        with os.scandir(folder) as listing:
            files = {x.name.casefold(): x for x in listing if x.is_file(follow_symlinks=False)}
        readme = [name for name in READMES if name in files][:1]
        names = readme + [n for n in MANIFESTS if n in files] + sorted(n for n in files if n.endswith((".sln", ".csproj")))
        return [Path(files[n].path) for n in names
                if not getattr(files[n].stat(follow_symlinks=False), "st_file_attributes", 0) & ONLINE_ONLY]
    except OSError:
        return []


def is_hidden(info):
    """Hidden or system file, from a stat result."""
    return bool(getattr(info, "st_file_attributes", 0) & HIDDEN or getattr(info, "st_flags", 0) & MAC_HIDDEN)


def scan(library, on_error=None, *, broad=False, visited=None, skip=(), cancelled=None, progress=None, offline=None, folders=None,
         everything=False, closed=(), never_project=(), detect=True, under="", covered=None):
    """{relative path: (mtime_ns, size, added, kind)} of the entries under the library folder.
    A project folder is one entry and is not entered; other folders are. The library folder
    itself is never a project. Raises OSError only if the library folder can't be listed;
    on_error(path, error) is told about anything else that is skipped.

    broad: also skip hidden, system, cache and temporary items.
    visited: real paths (normcase) of folders already walked, shared between overlapping roots.
    skip: folders (normcase real paths) never entered. cancelled() stops the walk, progress() is
    called for each entry, offline collects files that are stored online only and folders
    collects the folders that are not projects.

    everything: also list files of unknown types, as "other". closed: folder names that are
    listed in folders but not entered. never_project: top folder names that are never projects.
    detect=False enters projects like any folder.

    under: a relative path ("/" separated): only it is read, with the same rules as in a full
    scan. covered, a list, receives the part of the tree that the result describes: under, or
    the folder on the way to it that is missing, excluded or a project."""
    found = {}
    visited = set() if visited is None else visited

    def added(info):
        return getattr(info, "st_birthtime", info.st_ctime)

    def skipped(path, error):
        if on_error:
            on_error(path, error)

    def visit(entry, prefix, real):
        """Record one entry. For a folder to be entered: (its entries, its real path)."""
        relative = prefix + entry.name
        try:
            entry.name.encode("utf-8")  # a name that can't be stored raises ValueError
            if broad and is_hidden(entry.stat(follow_symlinks=False)):
                return
            if entry.is_dir():
                if ignored_folder(entry.name) or broad and entry.name.casefold() in BROAD_IGNORED_FOLDERS:
                    return
                # links and junctions are not followed: they can loop or leave the library
                target = os.path.realpath(entry.path)
                if os.path.normcase(target) != os.path.normcase(os.path.join(real, entry.name)):
                    return
                if os.path.normcase(target) in visited or os.path.normcase(target) in skip:
                    return
                visited.add(os.path.normcase(target))
                if entry.name.casefold() in closed:
                    if folders is not None:
                        folders.add(relative)
                    return
                with os.scandir(entry.path) as listing:
                    inside = list(listing)
                top_folder = not prefix and entry.name.casefold() in never_project
                if detect and not top_folder and has_project_marker(x.name for x in inside):
                    info = os.stat(entry.path)
                    found[relative] = info.st_mtime_ns, 0, added(info), PROJECT
                    if progress:
                        progress()
                    return
                if folders is not None:
                    folders.add(relative)
                return inside, target
            kind = kind_of(entry.name)
            if broad and (entry.name.startswith(".") or entry.name.endswith("~")):
                return
            if (everything and not kind and not entry.name.startswith((".", "~$"))
                    and entry.name.lower() not in IGNORED_FILES):
                kind = "other"
            if kind and entry.is_file():
                info = entry.stat()
                found[relative] = info.st_mtime_ns, info.st_size, added(info), kind
                if offline is not None and getattr(info, "st_file_attributes", 0) & ONLINE_ONLY:
                    offline.add(relative)
                if progress:
                    progress()
        except (OSError, ValueError) as error:
            skipped(entry.path, error)

    def walk(entries, prefix, real):
        for entry in entries:
            if cancelled and cancelled():
                return
            folder = visit(entry, prefix, real)
            if folder:
                walk(folder[0], prefix + entry.name + "/", folder[1])

    def descend(real):
        """Go down to `under`, then walk it."""
        parts, prefix, listed = under.split("/"), "", real
        with os.scandir(real) as listing:  # raises if the library folder is gone
            entries = list(listing)
        for n, part in enumerate(parts):
            entry = next((x for x in entries if os.path.normcase(x.name) == os.path.normcase(part)), None)
            covered.append(prefix + (entry.name if entry else part))
            if entry is None:
                return
            if n == len(parts) - 1:
                return walk([entry], prefix, listed)
            folder = visit(entry, prefix, listed)
            if not folder:
                return
            covered.pop()
            prefix, (entries, listed) = prefix + entry.name + "/", folder

    real = os.path.realpath(library)
    if os.path.normcase(real) in visited:
        return found
    visited.add(os.path.normcase(real))
    covered = [] if covered is None else covered
    if under:
        descend(real)
        return found
    covered.append("")
    with os.scandir(library) as listing:
        top = list(listing)
    walk(top, "", real)
    return found
