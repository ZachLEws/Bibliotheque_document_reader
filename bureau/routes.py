"""Which application opens which extension, and how it is started. No Qt.

A route is {"program": "", "args": [...], "project_args": [...], "project": "ask"}. An empty
program means the computer's default application. Programs are started from a list of
arguments, never through a shell."""
# Path from repository root: bureau/routes.py
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from . import filetypes
from .i18n import tr

PLACEHOLDERS = ("file", "project_root", "line")
PROJECT_MODES = ("ask", "file", "project")
SYSTEM = {"program": "", "args": [], "project_args": [], "project": "ask"}
# Never suggested: they would run a script instead of showing it, or are not editors at all
NOT_SUGGESTED = frozenset(("python", "pythonw", "py", "pyw", "cmd", "powershell", "pwsh", "wscript", "cscript", "mshta",
                           "node", "java", "javaw", "bash", "sh", "wsl", "regedit", "msiexec", "rundll32", "explorer",
                           "openwith", "ruby", "php", "perl", "lua", "rscript"))


class LaunchError(Exception):
    """Why an application could not be started, in words for the user."""


def routable(path, kind):
    """True if this entry may be given to a chosen application. PDFs have their own setting;
    programs and installers keep the guarded default route."""
    if kind in (filetypes.PDF, filetypes.PROJECT) or not Path(path).suffix:
        return False
    return kind == "code" or Path(path).suffix.lower() not in filetypes.RUNNABLE


def clean(route):
    """A valid copy of a saved route, or None."""
    if not isinstance(route, dict) or not isinstance(route.get("program"), str):
        return None
    found = {**SYSTEM, "program": route["program"].strip()}
    for key in ("args", "project_args"):
        values = route.get(key, [])
        if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
            return None
        found[key] = list(values)
    if route.get("project") in PROJECT_MODES:
        found["project"] = route["project"]
    return found


def expand(args, file, project_root, line=1):
    """The arguments with {file}, {project_root} and {line} replaced, each staying one argument.
    Values are inserted once: braces in a file name are left alone. In a URL argument such as
    obsidian://open?path={file} the values are percent-encoded."""
    values = {"file": str(file), "project_root": str(project_root), "line": str(max(1, int(line)))}
    result = []
    for arg in args:
        url = re.match(r"[A-Za-z][A-Za-z0-9+.-]+://", arg)

        def value(match):
            if match[1] not in values:
                raise LaunchError(tr("Variable inconnue : {0}. Variables possibles : ").format(match[0])
                                  + ", ".join(f"{{{name}}}" for name in PLACEHOLDERS) + ".")
            return quote(values[match[1]], safe="") if url else values[match[1]]
        result.append(re.sub(r"\{([A-Za-z_]+)\}", value, arg))
    return result


def check_arguments(args):
    """Raises LaunchError for a placeholder that does not exist."""
    expand(args, "", "", 1)


def find_project_root(file, library, home, sources=()):
    """The closest folder above the file holding a project marker, or None. The search stops at
    the library folder, else the home folder, else the scanned folder holding the file. The home
    folder and what is above it are never a project."""
    folder = Path(os.path.realpath(file)).parent
    home = os.path.normcase(os.path.realpath(home))

    def within(path, bound):
        return path == bound or path.startswith(os.path.join(bound, ""))

    start = os.path.normcase(str(folder))
    bounds = (os.path.normcase(os.path.realpath(x)) for x in (library, home, *sources) if x)
    bound = next((x for x in bounds if within(start, x)), None)
    if bound is None:
        return None
    for candidate in (folder, *folder.parents):
        current = os.path.normcase(str(candidate))
        if current == home or not within(current, bound):
            return None
        try:
            if filetypes.has_project_marker(os.listdir(candidate)):
                return candidate
        except OSError:
            return None


def resolve_program(program):
    """The full path of a configured program. Raises LaunchError."""
    program = os.path.expandvars(os.path.expanduser(program.strip().strip('"')))
    if sys.platform == "darwin" and program.endswith(".app") and os.path.isdir(program):
        return program
    found = program if os.path.isabs(program) else shutil.which(program)
    # a relative result would come from the current folder, which may hold anything
    if not found or not os.path.isabs(found) or not os.path.isfile(found):
        raise LaunchError(tr("Programme introuvable :\n{0}").format(program))
    if sys.platform == "win32" and Path(found).suffix.lower() in (".bat", ".cmd"):
        raise LaunchError(tr("Les scripts .bat et .cmd ne sont pas acceptés : un nom de fichier pourrait y être exécuté "
                "comme une commande. Choisis le programme .exe.\n{0}").format(found))
    return found


def command(program, args):
    """The argument list starting a resolved program."""
    if sys.platform == "darwin" and program.endswith(".app"):
        if len(args) == 1 and ("://" in args[0] or os.path.exists(args[0])):
            return ["open", "-a", program, args[0]]
        return ["open", "-n", "-a", program, "--args", *args]
    return [program, *args]


def launch(route, file, project_root, line=1, use_project=False):
    """Start the route's program and return its process. Raises LaunchError."""
    program = resolve_program(route["program"])
    template = (route["project_args"] if use_project else route["args"]) or ["{file}"]
    arguments = command(program, expand(template, file, project_root, line))
    # set when this app was started from VS Code: Electron programs would not open a window
    environment = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    try:
        return subprocess.Popen(arguments, env=environment, shell=False)
    except (OSError, ValueError) as error:
        raise LaunchError(tr("Impossible de lancer :\n{0}\n{1}").format(program, error)) from error


# ---------------------------------------------------------------- what is installed

FOLDER_ARGS = ["{project_root}", "--goto", "{file}:{line}"]
# (name, program names, Windows places, mac application, kinds or extensions, args, project args)
KNOWN = (
    ("Visual Studio Code", ("code",), (r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
     r"%ProgramFiles%\Microsoft VS Code\Code.exe"), "Visual Studio Code", "code", ["--goto", "{file}:{line}"], FOLDER_ARGS),
    ("Cursor", ("cursor",), (r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe",), "Cursor", "code",
     ["--goto", "{file}:{line}"], FOLDER_ARGS),
    ("Sublime Text", ("subl", "sublime_text"), (r"%ProgramFiles%\Sublime Text\sublime_text.exe",), "Sublime Text", "code",
     ["{file}:{line}"], ["{project_root}", "{file}:{line}"]),
    ("Notepad++", ("notepad++",), (r"%ProgramFiles%\Notepad++\notepad++.exe", r"%ProgramFiles(x86)%\Notepad++\notepad++.exe"),
     None, "code", ["-n{line}", "{file}"], []),
    ("Bloc-notes", ("notepad",), (r"%SystemRoot%\System32\notepad.exe",), None, "code", ["{file}"], []),
    ("Obsidian", ("obsidian",), (r"%LOCALAPPDATA%\Programs\Obsidian\Obsidian.exe", r"%LOCALAPPDATA%\Obsidian\Obsidian.exe"),
     "Obsidian", ".md .markdown", ["obsidian://open?path={file}"], []),
    ("Microsoft Word", ("winword",), (), "Microsoft Word", ".doc .docx .docm .rtf .odt", ["{file}"], []),
    ("Microsoft Excel", ("excel",), (), "Microsoft Excel", "spreadsheet", ["{file}"], []),
    ("Microsoft PowerPoint", ("powerpnt",), (), "Microsoft PowerPoint", "presentation", ["{file}"], []),
    ("LibreOffice", ("soffice", "libreoffice"), (r"%ProgramFiles%\LibreOffice\program\soffice.exe",), "LibreOffice",
     "document spreadsheet presentation", ["{file}"], []),
    ("Paint", ("mspaint",), (r"%SystemRoot%\System32\mspaint.exe",), None, ".png .jpg .jpeg .bmp .gif", ["{file}"], []),
    ("GIMP", ("gimp",), (), "GIMP", "image", ["{file}"], []),
    ("VLC", ("vlc",), (r"%ProgramFiles%\VideoLAN\VLC\vlc.exe", r"%ProgramFiles(x86)%\VideoLAN\VLC\vlc.exe"), "VLC",
     "video audio", ["{file}"], []),
    ("7-Zip", ("7zFM",), (r"%ProgramFiles%\7-Zip\7zFM.exe",), None, "archive", ["{file}"], []),
    ("gedit", ("gedit",), (), None, "code", ["+{line}", "{file}"], []),
    ("Kate", ("kate",), (), None, "code", ["--line", "{line}", "{file}"], []),
)


def _registry(hive, path, name=None):
    """(values, subkeys) of a registry key, or one value. Empty when missing."""
    import winreg
    try:
        with winreg.OpenKey(hive, path) as key:
            if name is not None:
                return winreg.QueryValueEx(key, name)[0]
            subkeys, values, _ = winreg.QueryInfoKey(key)
            return ({v[0]: v[1] for v in (winreg.EnumValue(key, n) for n in range(values))},
                    [winreg.EnumKey(key, n) for n in range(subkeys)])
    except OSError:
        return "" if name is not None else ({}, [])


def _app_path(name):
    """Where Windows says a program such as excel.exe is installed."""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        found = _registry(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}.exe", "")
        if isinstance(found, str) and found:
            return os.path.expandvars(found.strip('"'))


def command_program(line):
    """The program of a registry command line such as '"C:\\x\\app.exe" "%1"'."""
    found = re.match(r'\s*"([^"]+)"|\s*(.+?\.exe)(?=\s|$)', line or "", re.IGNORECASE)
    return os.path.expandvars(found[1] or found[2]) if found else None


def _registered(extension):
    """Programs Windows lists for this extension in "Open with"."""
    import winreg
    root, user = winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER
    chosen = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{extension}"
    progids = [*_registry(root, rf"{extension}\OpenWithProgids")[0], *_registry(user, rf"{chosen}\OpenWithProgids")[0]]
    lines = [_registry(root, rf"{progid}\shell\open\command", "") for progid in progids if progid]
    names = [value for key, value in _registry(user, rf"{chosen}\OpenWithList")[0].items() if key != "MRUList"]
    names += _registry(root, rf"{extension}\OpenWithList")[1]
    names += [name for name in _registry(root, "Applications")[1]
              if extension in (x.lower() for x in _registry(root, rf"Applications\{name}\SupportedTypes")[0])]
    lines += [_registry(root, rf"Applications\{name}\shell\open\command", "") for name in names if isinstance(name, str)]
    return [program for program in map(command_program, lines) if program]


def _association(extension, what, flags=0):
    """A string from the Windows file association service, or ""."""
    if sys.platform != "win32":
        return ""
    import ctypes
    size = ctypes.c_ulong(1024)
    buffer = ctypes.create_unicode_buffer(size.value)
    failed = ctypes.windll.shlwapi.AssocQueryStringW(flags, what, extension, None, buffer, ctypes.byref(size))
    return "" if failed else buffer.value


def system_default_name(extension):
    """The name of the application the computer uses now, "" if unknown."""
    return _association(extension, 4)  # ASSOCSTR_FRIENDLYAPPNAME


def detect_apps(extension):
    """[(name, route)] of the installed applications that can open this extension."""
    extension, windows = extension.lower(), sys.platform == "win32"
    kind = filetypes.EXTENSIONS.get(extension, "other")
    found, seen = [], set()

    def add(name, program, args, project_args):
        key = os.path.normcase(os.path.abspath(program))
        stem = re.sub(r"[\d.]+$", "", Path(program).stem.lower())  # python3.13 is python
        if key not in seen and stem not in NOT_SUGGESTED:
            seen.add(key)
            found.append((name, {**SYSTEM, "program": program, "args": args, "project_args": project_args}))

    for name, names, places, bundle, handles, args, project_args in KNOWN:
        if extension not in handles.split() and kind not in handles.split():
            continue
        if sys.platform == "darwin":
            candidates = [f"/Applications/{bundle}.app"] if bundle else []
            program = next((x for x in candidates if os.path.isdir(x)), None)
        else:
            candidates = [os.path.expandvars(x) for x in places] if windows else []
            candidates += [_app_path(x) for x in names] if windows else [shutil.which(x) for x in names]
            # which() may return code.cmd on Windows: only real programs are used there
            program = next((x for x in candidates if x and os.path.isfile(x) and
                            (not windows or x.lower().endswith(".exe"))), None)
        if program:
            add(name, program, args, project_args)
    if windows:
        for program in _registered(extension):
            if os.path.isabs(program) and program.lower().endswith(".exe") and os.path.isfile(program):
                name = _association(program, 4, 0x2) or Path(program).stem  # ASSOCF_OPEN_BYEXENAME
                add(name, program, ["{file}"], [])
    return found
