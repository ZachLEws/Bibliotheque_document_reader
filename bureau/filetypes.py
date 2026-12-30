"""Which files and folders are library entries. No Qt, so it is easy to test."""
# Path from repository root: bureau/filetypes.py
import os
from pathlib import Path

PDF, PROJECT = "pdf", "project"

# kind: (French label, extensions)
KINDS = {
    PDF: ("PDF", "pdf"),
    "document": ("Document", "doc docx docm odt rtf pages epub"),
    "presentation": ("Présentation", "ppt pptx pptm pps ppsx odp key"),
    "spreadsheet": ("Feuille de calcul", "xls xlsx xlsm ods csv tsv numbers"),
    "image": ("Image", "png jpg jpeg gif bmp webp tif tiff svg heic avif"),
    "code": ("Code ou texte", "txt md markdown rst tex log py pyw ipynb js mjs cjs ts jsx tsx java kt c h cpp hpp cc cs go rs rb "
                              "php swift scala lua r sql sh bash zsh ps1 bat cmd vbs html htm css scss less vue svelte json "
                              "jsonc xml yaml yml toml ini cfg conf"),
    "archive": ("Archive", "zip 7z rar tar gz tgz bz2 xz"),
    "video": ("Vidéo", "mp4 m4v mov avi mkv webm wmv mpg mpeg"),
    "audio": ("Audio", "mp3 wav m4a aac flac ogg opus wma aiff mid midi"),
}
EXTENSIONS = {"." + extension: kind for kind, (_, extensions) in KINDS.items() for extension in extensions.split()}

# Opening these with the system's default application could run them
RUNNABLE = frozenset(".py .pyw .js .mjs .cjs .sh .bash .zsh .ps1 .bat .cmd .vbs .rb .php .lua".split())

PROJECT_MARKERS = frozenset((".git", "pyproject.toml", "package.json", "cargo.toml", "go.mod", ".vscode"))
# Dependency, build, cache and VCS folders. Folders starting with a dot are skipped too.
IGNORED_FOLDERS = frozenset((".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
                             ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"))
IGNORED_FILES = frozenset(("desktop.ini",))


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


def scan(library, on_error=None):
    """{relative path: (mtime_ns, size, added, kind)} of the entries under the library folder.
    A project folder is one entry and is not entered; other folders are. The library folder
    itself is never a project. Raises OSError only if the library folder can't be listed;
    on_error(path, error) is told about anything else that is skipped."""
    found = {}

    def added(info):
        return getattr(info, "st_birthtime", info.st_ctime)

    def skipped(path, error):
        if on_error:
            on_error(path, error)

    def walk(entries, prefix, real):
        for entry in entries:
            relative = prefix + entry.name
            try:
                if entry.is_dir():
                    if ignored_folder(entry.name):
                        continue
                    # links and junctions are not followed: they can loop or leave the library
                    target = os.path.realpath(entry.path)
                    if os.path.normcase(target) != os.path.normcase(os.path.join(real, entry.name)):
                        continue
                    with os.scandir(entry.path) as listing:
                        inside = list(listing)
                    if has_project_marker(x.name for x in inside):
                        info = os.stat(entry.path)
                        found[relative] = info.st_mtime_ns, 0, added(info), PROJECT
                    else:
                        walk(inside, relative + "/", target)
                else:
                    kind = kind_of(entry.name)
                    if kind and entry.is_file():
                        info = entry.stat()
                        found[relative] = info.st_mtime_ns, info.st_size, added(info), kind
            except OSError as error:
                skipped(entry.path, error)

    with os.scandir(library) as listing:
        top = list(listing)
    walk(top, "", os.path.realpath(library))
    return found
