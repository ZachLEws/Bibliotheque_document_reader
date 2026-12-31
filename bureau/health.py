"""Library health check: what is missing, unavailable, unreadable or badly indexed, and where a
missing file may have gone. Only reads; never changes anything. No Qt."""
# Path from repository root: bureau/health.py
import json
import os
from pathlib import Path

from . import sources
from .duplicates import check
from .filetypes import ONLINE_ONLY, PROJECT
from .indexing import damaged, file_digest, project_text, text_digest
from .paths import nfc
from .i18n import tr

IDENTICAL, SAME_NAME = "identical", "name"
HISTORY = tr("historique d’ouverture")
# the library's files that keep information under a file's key
KEYED = {"modifications.json": tr("titre, étiquettes ou notes"), "suivi.json": "suivi", "signets.json": "signets"}


def references(root, saved):
    """({key: [where it is used]}, [(file, why it can't be read)]).
    saved: the current user's {"favs", "recent", "opens", "lists", "copies", "planner", "agenda"}."""
    used, errors = {}, []

    def add(key, where):
        places = used.setdefault(nfc(key), [])
        if where not in places:
            places.append(where)

    for key in saved["favs"]:
        add(key, "favoris")
    for key in [*saved["recent"], *saved["opens"]]:
        add(key, HISTORY)
    for name, keys in saved["lists"].items():
        for key in keys:
            add(key, tr("liste « {0} »").format(name))
    for week in saved["planner"].values():
        for keys in week.values():
            for key in keys:
                add(key, "planificateur")
    for week in saved["agenda"].values():
        for slots in week.get("times", {}).values():
            for key in slots:
                add(key, "planificateur")
    for name, where in [*KEYED.items(), ("archives.json", "archives")]:
        path = root / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list if name == "archives.json" else dict):
                raise ValueError(tr("format inattendu"))
            for key in data:
                if name == "archives.json" or data[key]:
                    add(str(key), where)
        except (OSError, ValueError) as error:
            errors.append((str(path), str(error)))
    return used, errors


def conflicts(root, old, new):
    """What both keys have of their own: linking them would overwrite one with the other.
    Raises OSError or ValueError if a file can't be read."""
    found = []
    for name, what in KEYED.items():
        path = root / name
        if path.exists():
            data = {nfc(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
            if data.get(old) and data.get(new):
                found.append(what)
    return found


def open_error(path):
    """Why this file or folder can't be read now, or None. Online-only files are not downloaded."""
    try:
        if getattr(os.stat(path), "st_file_attributes", 0) & ONLINE_ONLY:
            return None
        if os.path.isdir(path):
            sources.listing(path)
        else:
            with open(path, "rb") as file:
                file.read(1)
    except OSError as error:
        return error.strerror or str(error)


def fingerprint(path):
    """The same value the index keeps for this file or project. None if it can't be read."""
    try:
        if os.path.isdir(path):
            sources.listing(path)
            return text_digest(project_text(path))
        if getattr(os.stat(path), "st_file_attributes", 0) & ONLINE_ONLY:
            return None  # reading it would download it
        return file_digest(path)
    except OSError:
        return None


def candidates(key, record, docs, cache, step=None):
    """Where a missing file may be now: [(new key, IDENTICAL or SAME_NAME)], surest first.
    record: (mtime, hash) kept by the index, or None. A moved file keeps its date, which finds
    it even under a new name; only the content proves it is the same."""
    old, found = Path(key), []
    for d in docs:
        check(step)
        path = d["path"]
        same_name = nfc(path.name).casefold() == old.name.casefold()
        if path.suffix.lower() != old.suffix.lower() or not (same_name or record and record[0] == d["mtime"]):
            continue
        if record and record[1]:
            if d["key"] not in cache:
                cache[d["key"]] = fingerprint(path)
            if cache[d["key"]] == record[1]:
                found.append((d["key"], IDENTICAL))
                continue
        if same_name:
            found.append((d["key"], SAME_NAME))
    return sorted(found, key=lambda x: (x[1] != IDENTICAL, x[0]))


def diagnose(root, library, docs, used, records, bases, step=None):
    """docs: the listed entries, {"key", "path", "mtime", "kind", "offline", "indexable"}.
    used: from references(). records: {key: (mtime, hash, failed, in the index now)}.
    bases: the scanned folders besides the library.
    Returns {"missing", "unavailable", "unlisted", "unreadable", "stale", "failed", "pending"}."""
    report = {name: [] for name in ("missing", "unavailable", "unlisted", "unreadable", "stale", "failed", "pending")}
    listed = {d["key"] for d in docs}
    # only information the user or the index holds is worth reporting
    # (a file only in the open history is not reported: it may well have been deleted on purpose)
    kept = {k for k, places in used.items() if places != [HISTORY]}
    orphans = sorted((kept | {k for k, r in records.items() if r[3]}) - listed)
    total = len(docs) + len(orphans)
    for n, d in enumerate(docs):
        check(step, n, total)
        key, path, record = d["key"], d["path"], records.get(d["key"])
        if d["offline"]:
            continue
        error = open_error(path)
        if error:
            report["unreadable"].append((key, error))
        elif not d["indexable"]:
            continue
        elif not record or not record[3]:
            report["pending"].append(key)
        elif record[0] != d["mtime"]:
            report["stale"].append(key)
        elif record[2] or d["kind"] != PROJECT and is_damaged(path):
            report["failed"].append(key)
    cache = {}
    for n, key in enumerate(orphans):
        check(step, len(docs) + n, total)
        record = records.get(key)
        entry = {"key": key, "uses": used.get(key, []), "indexed": bool(record and record[3])}
        state, why = sources.state(library / key, bases if os.path.isabs(key) else [library])
        if state == sources.OK:
            report["unlisted"].append(entry)
        elif state == sources.MISSING:
            entry["candidates"] = candidates(key, record and record[:2], docs, cache, step)
            entry["conflicts"] = {new: conflicts_or_reason(root, key, new) for new, _ in entry["candidates"]}
            report["missing"].append(entry)
        else:
            entry["reason"] = why
            report["unavailable"].append(entry)
    return report


def is_damaged(path):
    try:
        return damaged(path)
    except OSError:
        return False


def conflicts_or_reason(root, old, new):
    try:
        return conflicts(root, old, new)
    except (OSError, ValueError, AttributeError):
        return [tr("un fichier d’informations illisible")]
