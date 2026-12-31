"""The "Programmeur" workspace: its Smart Views, when a project last changed and the language of
entries. Nothing here is saved, and nothing applies to other workspaces."""
# Path from repository root: bureau/programmer.py
import os
import time

from . import cards, filetypes, workspaces
from .filetypes import PROJECT
from .i18n import tr

PRESET = "programmeur"
MARKS = ["Actif", "En pause", "Terminé"]
# id: label
SMART_VIEWS = {"active": tr("Projets actifs"), "recent": tr("Projets modifiés récemment"), "loose": tr("Code et config isolés")}
ACTIVE_DAYS, RECENT_DAYS = 60, 14
PROSE = frozenset((".txt", ".md", ".markdown", ".rst", ".tex", ".log"))
CHECK_EVERY, CHECK_LIMIT = 60, 2000  # seconds between two looks inside a project, files looked at


def active():
    return workspaces.all_spaces().get(workspaces.current(), {}).get("preset") == PRESET


def smart_views():
    return SMART_VIEWS if active() else {}


def stamp(folder, mtime):
    """mtime_ns of a project: its folder, README or manifests, whichever changed last. Editing
    one of them does not touch the folder, which would leave the search index and card stale."""
    for path in filetypes.key_files(folder):
        try:
            mtime = max(mtime, os.stat(path).st_mtime_ns)
        except OSError:
            pass
    return mtime


def last_change(folder):
    """Seconds: the newest library file anywhere in the project, dependency folders excluded.
    Only the first CHECK_LIMIT files of a very large project are looked at."""
    seen = [0]

    def count():
        seen[0] += 1
    try:
        newest = os.stat(folder).st_mtime_ns
        found = filetypes.scan(folder, detect=False, progress=count, cancelled=lambda: seen[0] >= CHECK_LIMIT)
    except OSError:
        return 0
    return max([newest, *(values[0] for values in found.values())]) / 1e9


def changed(cache, doc):
    """last_change of a project, remembered for a minute: the filters are applied at each key."""
    checked, value = cache.get(doc["path"], (None, 0))
    now = time.monotonic()
    if checked is None or now - checked > CHECK_EVERY:
        value = last_change(doc["path"])
        cache[doc["path"]] = now, value
    return value


def in_view(view, doc, marked, cache):
    """True if the entry belongs to a Smart View. marked: its marks."""
    if view == "loose":
        suffix = doc["path"].suffix.lower()
        return (doc["kind"] == "code" and not doc["inner"] and suffix not in PROSE
                and (suffix in cards.LANGUAGES or suffix in cards.FORMATS))
    if doc["kind"] != PROJECT:
        return False
    if view == "active":
        if "Actif" in marked:
            return True
        if "En pause" in marked or "Terminé" in marked:
            return False
    days = ACTIVE_DAYS if view == "active" else RECENT_DAYS
    return time.time() - changed(cache, doc) <= days * 86400


def language(cache, path, kind, mtime):
    """(language, framework) of a project or code file, "" for what is not known."""
    if kind == "code":
        suffix = path.suffix.lower()
        return cards.LANGUAGES.get(suffix) or cards.FORMATS.get(suffix, ""), ""
    if kind != PROJECT:
        return "", ""
    if cache.get(path, (None,))[0] != mtime:
        info = cards.project_info(str(path))
        cache[path] = mtime, (info["language"], info["framework"])
    return cache[path][1]
