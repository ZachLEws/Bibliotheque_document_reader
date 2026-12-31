"""Groups are folders: "cours du mardi › lecture" is cours_du_mardi/lecture/ in the library."""
# Path from repository root: bureau/groups.py
import errno
import json
import os
import re
import shutil
import time

from .config import FOLDERS, SEP
from .filetypes import ignored_folder
from .paths import nfc
from .i18n import tr


BAD_CHARACTERS = r'[<>:"/\\|?*\x00-\x1f]'


def valid_name(name):
    """True if a file or folder can be given this name and still be listed."""
    reserved = re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name)
    return bool(name) and name == name.strip() and not name.endswith(".") and not name.startswith(".") \
        and not re.search(BAD_CHARACTERS, name) and not reserved


def folder_for(level):
    """The folder of a group, relative to the library. "" for "autres" (the library itself).
    Raises ValueError for a name whose folder would be skipped by the scan."""
    if level == "autres":
        return ""
    if FOLDERS["literal"]:
        return "/".join(level.split(SEP))
    parts = []
    for name in level.split(SEP):
        part = re.sub(BAD_CHARACTERS, "-", "_".join(name.split())).rstrip(". ")
        if not part or ignored_folder(part):
            raise ValueError(tr("« {0} » ne peut pas servir de nom de dossier.").format(name))
        parts.append(part)
    return "/".join(parts)


def level_for(folder, known):
    """The group of a folder ("a/b"): a known group with that folder, else one named after it."""
    if FOLDERS["literal"]:
        return nfc(folder).replace("/", SEP)
    by_folder = {}
    for level in known:
        try:
            by_folder.setdefault(nfc(folder_for(level)).casefold(), level)
        except ValueError:
            pass
    level, walked = "", []
    for part in nfc(folder).split("/"):
        walked.append(part)
        match = by_folder.get("/".join(walked).casefold())
        name = " ".join(part.replace("_", " ").lstrip("* ").split()) or part
        level = match or (level + SEP + name if level else name)
    return level


def under(old, new, separator="/"):
    """A function renaming `old` and everything below it to `new`."""
    def renamed(value):
        if value == old:
            return new
        return new + value[len(old):] if value.startswith(old + separator) else value
    return renamed


def rekey(root, key, level=None):
    """The library's JSON files with every file key k replaced by key(k), and every saved
    group by level(group): [(path, before, after)]. Nothing is written. Raises OSError or
    ValueError if one of them can't be read, so that a file is never moved when its
    information could not follow it."""
    def renamed(value):
        if isinstance(value, str):
            new = key(nfc(value))
            return value if new == nfc(value) else new
        if isinstance(value, list):
            return [renamed(x) for x in value]
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if k == "niveaux" and level and isinstance(v, list):
                    out[k] = [level(x) if isinstance(x, str) else x for x in v]
                else:  # what the user wrote is never touched
                    out[renamed(k)] = v if k in ("title", "tags", "notes", "matieres") else renamed(v)
            return out
        return value

    changes = []
    for name in ("index.json", "modifications.json", "suivi.json", "signets.json", "archives.json",
                 "modifications_annulation.json"):  # so that a batch can still be undone
        path = root / name
        if not path.exists():
            continue
        before = path.read_text(encoding="utf-8")
        data = json.loads(before)
        if name in ("modifications.json", "suivi.json", "signets.json") and isinstance(data, dict):
            moved = [(k, v, (key(nfc(k)))) for k, v in data.items()]
            filled = [new for _, v, new in moved if v]
            twice = next((new for new in filled if filled.count(new) > 1), None)
            if twice:
                raise ValueError(tr("Des informations sont déjà enregistrées pour « {0} » ({1}).").format(twice, name))
            # an empty entry must not replace the one that holds something
            kept = {k: v for k, v, new in moved if v or new not in filled}
        else:
            kept = data
        if name == "index.json":  # its keys are not file names
            after = {k: renamed(v) if isinstance(v, dict) else v for k, v in data.items()}
        else:
            after = renamed(kept)
        if after != data:
            changes.append((path, before, json.dumps(after, ensure_ascii=False, indent=2)))
    return changes


def write(path, text):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def relocate(source, target):
    """Rename, or copy then remove when the target is on another drive. A file only: a folder
    can't change drive. Never overwrites a file on the other drive, and leaves no partial copy."""
    try:
        return os.rename(source, target)
    except OSError as error:
        if error.errno != errno.EXDEV or os.path.isdir(source):
            raise
    with open(source, "rb") as read, open(target, "xb") as written:  # "x": fails if it exists
        try:
            shutil.copyfileobj(read, written)
        except OSError:
            written.close()
            os.remove(target)
            raise
    try:
        shutil.copystat(source, target)
        os.remove(source)
    except OSError:
        os.remove(target)  # our own copy: the original stays where it was
        raise


def move(root, library, old, new, key=None, level=None):
    """Rename the file or folder `old` to `new` (paths relative to the library, or full paths)
    with its information. key renames the saved keys, by default `old` only; level renames
    saved groups. Never overwrites. On failure everything is put back and the error is raised."""
    source, target = library / old, library / new
    # a change of capitals only is the same file on Windows and macOS
    if target.exists() and not (str(source).casefold() == str(target).casefold() and os.path.samefile(source, target)):
        raise FileExistsError(tr("{0} existe déjà.").format(new))
    changes = rekey(root, key or (lambda k: nfc(new) if k == nfc(old) else k), level)
    target.parent.mkdir(parents=True, exist_ok=True)
    relocate(source, target)
    done = []
    try:
        for path, before, after in changes:
            if path.name == "index.json":
                shutil.copy2(path, root / f"index.backup-{time.time_ns()}.json")
            write(path, after)
            done.append((path, before))
    except OSError:
        for path, before in done:
            write(path, before)
        relocate(target, source)
        raise
