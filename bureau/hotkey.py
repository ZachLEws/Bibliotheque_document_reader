"""One Windows-wide keyboard shortcut, through RegisterHotKey: Windows only tells us when that
exact combination is pressed. No keyboard hook, so no other key is ever seen. No Qt."""
# Path from repository root: bureau/hotkey.py
import re
import sys
from .i18n import tr

DEFAULT = "Ctrl+Shift+Space"
MODIFIERS = {"Alt": 0x1, "Ctrl": 0x2, "Shift": 0x4}  # MOD_ALT, MOD_CONTROL, MOD_SHIFT
NO_REPEAT, WM_HOTKEY, ALREADY_TAKEN = 0x4000, 0x0312, 1409
FIRST_ID = 0x4B1B  # any number from 0 to 0xBFFF


def supported():
    return sys.platform == "win32"


def parse(text):
    """(modifiers, virtual key) of a shortcut in Qt's portable form, such as "Ctrl+Shift+Space"."""
    *mods, key = text.split("+")
    if not set(mods) <= set(MODIFIERS) or len(mods) != len(set(mods)):
        raise ValueError(tr("Utilise Ctrl, Alt et Maj (la touche Windows est réservée au système)."))
    if len(mods) < 2 or not {"Ctrl", "Alt"} & set(mods):
        raise ValueError(tr("Ce raccourci vaut pour tous les programmes : utilise au moins deux touches parmi "
                         "Ctrl, Alt et Maj, dont Ctrl ou Alt."))
    if key == "Space":
        code = 0x20
    elif re.fullmatch(r"[A-Z0-9]", key):
        if {"Ctrl", "Alt"} <= set(mods):
            raise ValueError(tr("Ctrl+Alt avec une lettre ou un chiffre sert à taper des caractères (AltGr)."))
        code = ord(key)
    elif re.fullmatch(r"F([1-9]|1[01])", key):  # F12 is kept by Windows for debuggers
        code = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(tr("Termine par une lettre, un chiffre, Espace ou une touche de F1 à F11."))
    return sum(MODIFIERS[m] for m in mods), code


class Windows:
    """The two calls of the Windows API. Both must come from the thread that reads the messages."""
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self.user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

    def register(self, number, mods, code):
        """0, or the Windows error."""
        if self.user32.RegisterHotKey(None, number, mods, code):
            return 0
        return self.ctypes.get_last_error() or -1

    def unregister(self, number):
        self.user32.UnregisterHotKey(None, number)


class Hotkey:
    def __init__(self, api=None):
        self.api = api
        self.text, self.number = None, None  # what is registered now

    def register(self, text):
        """Replace the current shortcut. On failure the current one is kept, and OSError or
        ValueError says why."""
        mods, code = parse(text)
        if text == self.text:
            return
        if self.api is None:
            if not supported():
                raise OSError(tr("Le raccourci global n’existe que sous Windows."))
            self.api = Windows()
        number = FIRST_ID + 1 if self.number == FIRST_ID else FIRST_ID
        error = self.api.register(number, mods | NO_REPEAT, code)
        if error == ALREADY_TAKEN:
            raise OSError(tr("{0} est déjà pris par Windows, une autre application ou une autre fenêtre de "
                    "Bibliothèque. Choisis un autre raccourci.").format(text))
        if error:
            raise OSError(tr("Windows a refusé le raccourci {0} (erreur {1}).").format(text, error))
        self.unregister()
        self.text, self.number = text, number

    def unregister(self):
        if self.number is not None:
            self.api.unregister(self.number)
        self.text, self.number = None, None
