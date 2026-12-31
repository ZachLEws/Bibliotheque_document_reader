"""The opt-in entries in the Windows Explorer right-click menu. No Qt, so it is easy to test.

Only two verbs are added, for the current user, under HKCU\\Software\\Classes. No file type is
associated with the app and no default action changes. Nothing is registered unless asked."""
# Path from repository root: bureau/shell_integration.py
import sys
from pathlib import Path
from .i18n import tr

CLASSES = r"Software\Classes"
# (key under CLASSES, menu text). installer/Bibliotheque.iss removes the same keys on uninstall.
VERBS = ((r"*\shell\Bibliotheque.Preview", tr("Aperçu avec Bibliothèque")),
         (r"Directory\shell\Bibliotheque.Search", tr("Rechercher avec Bibliothèque")))


def supported():
    return sys.platform == "win32"


def program(windowless=False):
    """The command that starts this application again."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    python = Path(sys.executable)
    if windowless and python.with_name("pythonw.exe").is_file():  # no console window from Explorer
        python = python.with_name("pythonw.exe")
    return [str(python), str(Path(__file__).resolve().parent.parent / "main.py")]


def command():
    """What Explorer runs. It replaces %1 with the selected path, without a shell."""
    parts = program(windowless=True)
    if any('"' in part or "%" in part for part in parts):
        raise OSError(tr("Le chemin de l’application contient % ou \" : Windows ne peut pas l’enregistrer."))
    return " ".join([*(f'"{part}"' for part in parts), "--shell", '"%1"'])


def icon():
    if getattr(sys, "frozen", False):
        return sys.executable
    return str(Path(__file__).resolve().parent.parent / "assets" / "images" / "biblio.ico")


def _winreg():
    if not supported():
        raise OSError(tr("L’intégration à l’explorateur de fichiers n’existe que sous Windows."))
    import winreg
    return winreg


def status(classes=CLASSES):
    """"installed", "absent", or "outdated": only partly there, or for another copy of the app."""
    winreg, found = _winreg(), []
    for key, _ in VERBS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{classes}\{key}\command") as handle:
                found.append(winreg.QueryValueEx(handle, "")[0])
        except FileNotFoundError:
            found.append(None)
    if not any(found):
        return "absent"
    return "installed" if all(value == command() for value in found) else "outdated"


def install(classes=CLASSES):
    """Add both entries. On failure, what was written is removed and the error is raised."""
    winreg, run, picture = _winreg(), command(), icon()
    try:
        for key, text in VERBS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{classes}\{key}") as handle:
                for name, value in (("", text), ("Icon", picture), ("NeverDefault", "")):
                    winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, value)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{classes}\{key}\command") as handle:
                winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, run)
    except OSError:
        uninstall(classes)
        raise


def uninstall(classes=CLASSES):
    """Remove our two entries and nothing else. Fine if they are not there."""
    winreg = _winreg()
    for key, _ in VERBS:
        for path in (rf"{classes}\{key}\command", rf"{classes}\{key}"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except FileNotFoundError:
                pass
