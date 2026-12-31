"""Renaming several files on disk from a pattern, with their information, and undoing it. No Qt.
A name in use is never taken over, not even one that another file of the batch is leaving: so
nothing can be overwritten, and undoing is the same renaming backwards."""
# Path from repository root: bureau/rename.py
import json
import os
import re
import shutil
import time
from datetime import date, datetime
from pathlib import Path

from . import filetypes, groups, health
from .paths import nfc
from .i18n import tr

HISTORY_FILE, KEPT = "renommages_annulation.json", 20
JOURNAL = "renommage_en_cours.json"  # there from the first renaming until the window has saved
TOKENS = {"nom": tr("nom actuel"), "titre": tr("titre du document"), "date": tr("date de modification (AAAA-MM-JJ)"),
          "projet": tr("nom du projet"), "dossier": tr("nom du dossier"), "n": tr("numéro (01, 02…)")}


class Failed(Exception):
    """A renaming failed and was rolled back. stuck: {old key: new key} of the files that
    could not be put back; their information followed them."""
    def __init__(self, error, stuck):
        super().__init__(str(error))
        self.stuck = stuck


def pattern_problem(pattern):
    """Why no name can be made from this pattern, or None."""
    unknown = [x for x in re.findall(r"\{([^{}]*)\}", pattern) if x not in TOKENS]
    if unknown:
        return tr("« {{{0}}} » n’existe pas.").format(unknown[0])
    if not pattern.strip():
        return tr("Le modèle est vide.")


def expand(pattern, item, number, width):
    """(stem, problem). Values are inserted once: braces in a file name are left alone."""
    missing = []

    def value(match):
        token = match[1]
        if token == "n":
            return str(number).zfill(width)
        if token == "nom":
            return item["path"].stem
        if token == "date":
            try:
                return date.fromtimestamp(item["path"].stat().st_mtime).isoformat()
            except (OSError, OverflowError, ValueError):
                missing.append(tr("date illisible"))
                return ""
        found = {"titre": item["title"], "projet": item["project"], "dossier": item["path"].parent.name}[token]
        if not found:
            missing.append(tr("aucun projet") if token == "projet" else tr("aucun {0}").format(token))
            return ""
        return re.sub(groups.BAD_CHARACTERS, "-", found).strip(". ")

    stem = re.sub(r"\{(%s)\}" % "|".join(TOKENS), value, pattern).strip()
    return stem, missing[0] if missing else None


def proposals(items, pattern, lowercase=False):
    """items: [{"key", "path", "title", "project", "blocked": why it must keep its name, or None}].
    Returns [(item, new file name, problem)]. The extension is kept, in small letters if asked."""
    width = max(2, len(str(len(items))))
    out = []
    for number, item in enumerate(items, 1):
        stem, problem = expand(pattern, item, number, width)
        suffix = item["path"].suffix
        name = stem + (suffix.lower() if lowercase else suffix)
        if not stem and not problem:
            problem = tr("nom vide")
        out.append((item, name, problem))
    return out


def plan(proposed, used):
    """proposed: [(item, new name, problem)]. used: {key: where information is saved under it}.
    Returns rows {"key", "new_key", "path", "target", "name", "problem", "same"}."""
    rows, wanted, listings = [], {}, {}
    for item, name, problem in proposed:
        path, key = item["path"], item["key"]
        folder = key.rpartition("/")[0]
        new_key = nfc(f"{folder}/{name}" if "/" in key else name)
        row = {"key": key, "new_key": new_key, "path": path, "target": path.parent / name, "name": name,
               "problem": item["blocked"], "same": not item["blocked"] and not problem and new_key == key}
        rows.append(row)
        if row["problem"] or row["same"]:
            continue
        if problem:
            row["problem"] = problem
        elif not groups.valid_name(name) or len(name.encode("utf-8", "replace")) > 255 \
                or filetypes.kind_of(name) != filetypes.kind_of(path.name):
            row["problem"] = tr("nom invalide")
        else:
            wanted.setdefault((os.path.normcase(path.parent), name.casefold()), []).append(row)
    for (_, folded), same in wanted.items():
        for row in same:
            parent = row["path"].parent
            if parent not in listings:
                try:
                    listings[parent] = [nfc(x).casefold() for x in os.listdir(parent)]
                except OSError:
                    listings[parent] = None
            own = nfc(row["path"].name).casefold()
            if len(same) > 1:
                row["problem"] = tr("même nom proposé pour plusieurs fichiers")
            elif not row["path"].is_file():
                row["problem"] = tr("fichier introuvable")
            elif listings[parent] is None:
                row["problem"] = tr("dossier illisible")
            # a change of capitals only finds the file itself
            elif listings[parent].count(nfc(folded).casefold()) > (nfc(folded).casefold() == own):
                row["problem"] = tr("ce nom est déjà pris")
            elif used.get(row["new_key"]):
                row["problem"] = tr("des informations sont déjà enregistrées sous ce nom (%s)") % \
                    ", ".join(used[row["new_key"]])
    return rows


def ready(rows):
    return [r for r in rows if not r["problem"] and not r["same"]]


def used_keys(root, saved):
    """Every key that has information. Raises ValueError if a file of the library can't be read."""
    used, errors = health.references(root, saved)
    if errors:
        raise ValueError(tr("{0} est illisible : {1}").format(Path(errors[0][0]).name, errors[0][1]))
    return used


def history(root):
    """[{"when", "files": [{"old", "new", "size", "mtime", "inode"}]}], oldest first."""
    path = root / HISTORY_FILE
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(tr("{0} : format inattendu").format(path.name))
    return data


def _save_history(root, past):
    groups.write(root / HISTORY_FILE, json.dumps(past[-KEPT:], ensure_ascii=False, indent=2))


class Interrupted(OSError):
    """Putting things back failed too: the journal stays, for recover()."""


def pending(root):
    return (root / JOURNAL).exists()


def _begin(root, rows, past):
    if pending(root):
        raise ValueError(tr("un renommage interrompu doit d’abord être rétabli."))
    groups.write(root / JOURNAL, json.dumps({"pairs": [[r["key"], r["new_key"]] for r in rows], "history": past},
                                            ensure_ascii=False))


def finish(root):
    """The renaming, the information and the settings agree: the journal is no longer needed."""
    (root / JOURNAL).unlink(missing_ok=True)


def recover(root, library):
    """Put back what an interrupted renaming had done. Returns ({new key: old key} for the
    references to restore, the keys of the files that could not be put back). Safe to run again."""
    journal = json.loads((root / JOURNAL).read_text(encoding="utf-8"))
    back, left = {}, []
    for old, new in reversed(journal["pairs"]):
        source, target = library / new, library / old
        try:
            if source.exists() and (not target.exists() or os.path.samefile(source, target)):
                _move(source, target)
            elif source.exists() or not target.exists():
                left.append(new)
                continue
        except OSError:
            left.append(new)
            continue
        back[new] = old
    for path, _, after in _rekey(root, back):
        groups.write(path, after)
    if not left:
        _save_history(root, journal["history"])
    return back, left


def _move(source, target):
    # os.rename replaces an existing file on macOS and Linux
    if os.path.lexists(target) and not (str(source).casefold() == str(target).casefold()
                                        and os.path.samefile(source, target)):
        raise FileExistsError(tr("{0} existe déjà.").format(target.name))
    os.rename(source, target)


def _rekey(root, mapping):
    return groups.rekey(root, lambda k: mapping.get(k, k))


def _rename(root, rows):
    """Rename every file of rows and the saved keys, or nothing. Raises OSError, ValueError or
    Failed. Returns {old key: new key}."""
    mapping = {r["key"]: r["new_key"] for r in rows}
    changes = _rekey(root, mapping)  # read first: no file moves if its information could not follow
    for path, *_ in changes:
        if path.name == "index.json":
            shutil.copy2(path, root / f"index.backup-{time.time_ns()}.json")
    moved, written = [], []
    try:
        for row in rows:
            _move(row["path"], row["target"])
            moved.append(row)
        for path, before, after in changes:
            groups.write(path, after)
            written.append((path, before))
    except OSError as error:
        try:
            for path, before in written:
                groups.write(path, before)
        except OSError as again:
            raise Interrupted(str(again)) from error
        stuck = {}
        for row in reversed(moved):
            try:
                _move(row["target"], row["path"])
            except OSError:
                stuck[row["key"]] = row["new_key"]
        if stuck:
            for path, _, after in _rekey(root, stuck):
                groups.write(path, after)
        raise Failed(error, stuck) from error
    return mapping


def apply(root, rows):
    """Rename the ready rows, remembering how to undo it. Returns {old key: new key}."""
    rows = ready(rows)
    if not rows:
        return {}
    past, files = history(root), []
    for row in rows:
        info = row["path"].stat()
        files.append({"old": row["key"], "new": row["new_key"], "size": info.st_size,
                      "mtime": info.st_mtime_ns, "inode": info.st_ino})
    step = {"when": datetime.now().isoformat(" ", "seconds"), "files": files}
    _begin(root, rows, past)
    _save_history(root, past + [step])
    try:
        return _rename(root, rows)
    except Failed as failed:
        left = [f for f in files if f["old"] in failed.stuck]
        _save_history(root, past + ([{**step, "files": left}] if left else []))
        raise
    except Interrupted:
        raise
    except (OSError, ValueError):
        _save_history(root, past)
        raise


def reversal(step, library, blocked):
    """What undoing a step would propose, for plan(). blocked(key, path): why a file must keep
    its name, or None."""
    out = []
    for entry in step["files"]:
        key, path = entry["new"], library / entry["new"]
        item = {"key": key, "path": path, "title": "", "project": None, "blocked": blocked(key, path)}
        try:
            info = path.stat()
            # another file may have taken the name since: same file, or same content as far as known
            if info.st_ino != entry["inode"] and (info.st_size, info.st_mtime_ns) != (entry["size"], entry["mtime"]):
                item["blocked"] = item["blocked"] or tr("ce n’est plus le fichier renommé")
        except OSError:
            item["blocked"] = item["blocked"] or tr("fichier introuvable (renommé ou déplacé depuis ?)")
        out.append((item, entry["old"].rpartition("/")[2], None))
    return out


def undo(root, step, rows):
    """Put back the ready rows of the last step. What could not be put back stays in the history.
    Returns {new key: old key}."""
    past = history(root)
    if not past or past[-1] != step:
        raise ValueError(tr("l’historique a changé : recommence."))
    rows = ready(rows)
    if not rows:
        return {}

    def forget(done):
        left = [f for f in step["files"] if f["new"] not in done]
        _save_history(root, past[:-1] + ([{**step, "files": left}] if left else []))

    _begin(root, rows, past)
    try:
        mapping = _rename(root, rows)
    except Failed as failed:
        forget(failed.stuck)
        raise
    forget(mapping)
    return mapping
