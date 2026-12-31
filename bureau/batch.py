"""Changing the groups, subjects, tags and notes of several entries at once, and undoing it.
Only modifications.json and the undo history are written: never a file, a name or a path. No Qt."""
# Path from repository root: bureau/batch.py
import json
from datetime import datetime

from .groups import write
from .paths import nfc
from .i18n import tr

HISTORY_FILE, KEPT = "modifications_annulation.json", 20
FIELDS = ("niveaux", "matieres", "tags", "notes")
# what to do with the notes
APPEND, REMOVE, REPLACE = "append", "remove", "replace"


class Changed(Exception):
    """The saved information is no longer what was shown."""


def same(a, b):
    return nfc(a).casefold() == nfc(b).casefold()


def merged(current, add, remove):
    kept = [x for x in current if not any(same(x, r) for r in remove)]
    for value in add:
        if not any(same(value, x) for x in kept):
            kept.append(value)
    return kept


def new_note(current, mode, text):
    text = text.strip()
    if mode == REPLACE:
        return text
    if not text:
        return current
    lines, wanted = current.split("\n"), text.split("\n")
    size = len(wanted)
    present = [n for n in range(len(lines) - size + 1) if lines[n:n + size] == wanted]  # whole lines only
    if mode == APPEND:
        return current if present else f"{current}\n{text}" if current else text
    for n in reversed(present):
        del lines[n:n + size]
    return "\n".join(lines).strip()


def plan(entries, edits, operations):
    """entries: [{"key", "levels", "subjects", "folder": the group its folder gives, or None}].
    operations: {"niveaux" | "matieres" | "tags": (to add, to remove), "notes": (mode, text)};
    a missing field is left alone. Returns (changes, kept):
    changes {key: {field: (value shown now, value after)}}, only what differs;
    kept: keys whose folder group was to be removed and stays."""
    changes, kept = {}, []
    for entry in entries:
        key = entry["key"]
        mine = edits.get(key, {})
        current = {"niveaux": list(entry["levels"]), "matieres": list(entry["subjects"]),
                   "tags": [str(t) for t in mine.get("tags", [])], "notes": str(mine.get("notes", ""))}
        for field, operation in operations.items():
            before = current[field]
            if field == "notes":
                after = new_note(before, *operation)
            else:
                add, remove = operation
                if field == "niveaux" and entry["folder"] in remove:
                    remove = [x for x in remove if x != entry["folder"]]
                    kept.append(key)
                after = merged(before, add, remove)
                if field != "tags":  # "autres" means none
                    after = [x for x in after if x != "autres"] or ["autres"]
            if after != before:
                changes.setdefault(key, {})[field] = before, after
    return changes, kept


def read(path, kind):
    """The content of a JSON file, empty if there is none. Raises OSError or ValueError."""
    if not path.exists():
        return kind()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, kind):
        raise ValueError(tr("{0} : format inattendu").format(path.name))
    return data


def history(root):
    """[{"when", "changes": {key: {field: {"before": saved or None, "after": saved}}}}], oldest first."""
    return read(root / HISTORY_FILE, list)


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def save_both(root, edits, past):
    """Write the history and then the information. If the second fails, the first is put back."""
    path = root / HISTORY_FILE
    before = path.read_text(encoding="utf-8") if path.exists() else "[]"
    write(path, dump(past))
    try:
        write(root / "modifications.json", dump(edits))
    except OSError:
        write(path, before)
        raise


def apply(root, changes, shown_edits):
    """Save the changes of plan(). shown_edits: the information plan() was given. Every other
    field of an entry stays as it is. Raises Changed, OSError or ValueError; then nothing changed."""
    edits, past = read(root / "modifications.json", dict), history(root)
    record = {}
    for key, fields in changes.items():
        entry = dict(edits.get(key, {}))
        for field, (_, after) in fields.items():
            if entry.get(field) != shown_edits.get(key, {}).get(field):
                raise Changed
            record.setdefault(key, {})[field] = {"before": entry.get(field), "after": after}
            entry[field] = after
        edits[key] = entry
    if record:
        step = {"when": datetime.now().isoformat(" ", "minutes"), "changes": record}
        save_both(root, edits, (past + [step])[-KEPT:])


def reversal(edits, step):
    """What undoing a step would do: ({key: {field: (now, restored)}}, [(key, field)] changed
    since the step, which are left as they are). restored is None if the field was not saved."""
    changes, later = {}, []
    for key, fields in step["changes"].items():
        for field, values in fields.items():
            now = edits.get(key, {}).get(field)
            if now == values["after"]:
                changes.setdefault(key, {})[field] = now, values["before"]
            else:
                later.append((key, field))
    return changes, later


def undo(root, step):
    """Undo the last step, which must still be `step`. Raises Changed, OSError or ValueError."""
    edits, past = read(root / "modifications.json", dict), history(root)
    if not past or past[-1] != step:
        raise Changed
    for key, fields in reversal(edits, step)[0].items():
        entry = dict(edits[key])
        for field, (_, restored) in fields.items():
            if restored is None:
                del entry[field]
            else:
                entry[field] = restored
        if entry:
            edits[key] = entry
        else:
            del edits[key]
    save_both(root, edits, past[:-1])
