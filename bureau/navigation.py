"""Where a tab of the explorer is and has been. No Qt.

A location stays in the history even when its folder disappears: going back or forward never
silently lands somewhere else."""
# Path from repository root: bureau/navigation.py
import os
from pathlib import Path
from .i18n import tr

LIMIT = 100  # places remembered each way


class History:
    def __init__(self, path, back=(), forward=()):
        self.path = str(path)
        self.back_stack = [str(x) for x in back][-LIMIT:]
        self.forward_stack = [str(x) for x in forward][-LIMIT:]

    def go(self, path):
        """True if the location changed. Going somewhere new drops what was ahead."""
        path = str(path)
        if os.path.normcase(path) == os.path.normcase(self.path):
            return False
        self.back_stack = [*self.back_stack, self.path][-LIMIT:]
        self.forward_stack.clear()
        self.path = path
        return True

    def back(self):
        if not self.back_stack:
            return False
        self.forward_stack.append(self.path)
        self.path = self.back_stack.pop()
        return True

    def forward(self):
        if not self.forward_stack:
            return False
        self.back_stack.append(self.path)
        self.path = self.forward_stack.pop()
        return True

    def up(self):
        above = parent(self.path)
        return above is not None and self.go(above)

    def state(self):
        return {"path": self.path, "back": self.back_stack, "forward": self.forward_stack}

    @classmethod
    def restore(cls, data):
        return cls(data["path"], data.get("back", ()), data.get("forward", ()))


def parent(path):
    """The folder above, None at the top of a drive or share."""
    path = Path(path)
    return None if path.parent == path else str(path.parent)


def crumbs(path):
    """[(name, full path)] from the drive or share down to path."""
    path = Path(path)
    steps = [*reversed(path.parents), path]
    return [(step.name or str(step), str(step)) for step in steps]


def nearest(path):
    """The closest folder at or above path that can be listed, or None."""
    while path:
        try:
            with os.scandir(path):
                return path
        except (OSError, ValueError):
            path = parent(path)
    return None


def validate(text):
    """Check a path typed by the user: (folder, name to select, problem). Nothing is listed
    beyond checking that the folder can be opened."""
    text = text.strip().strip('"').strip()
    if not text:
        return None, None, tr("Entre un chemin.")
    path = os.path.expanduser(text)
    try:
        if not os.path.exists(path):  # a name holding % or $ is taken as typed first
            path = os.path.expandvars(path)
        if len(path) == 2 and path[1] == ":":  # "D:" alone means its current folder
            path += os.sep
        if not os.path.isabs(path):
            return None, None, tr("Entre un chemin complet, à partir d’un disque ou d’un partage.")
        path = os.path.normpath(path)
        if not os.path.exists(path):
            return None, None, tr("Ce chemin n’existe pas ou n’est pas accessible :\n{0}").format(path)
        select = None
        if not os.path.isdir(path):
            path, select = os.path.split(path)
        with os.scandir(path):
            pass
    except (OSError, ValueError) as error:
        return None, None, tr("Impossible d’ouvrir ce dossier :\n{0}").format(getattr(error, 'strerror', None) or error)
    return path, select, None
