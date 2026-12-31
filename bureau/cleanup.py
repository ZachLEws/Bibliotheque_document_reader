"""Downloads cleanup: which files are worth a look, why, and where they could go. Only reads,
except apply(), which does exactly the actions the user confirmed. No Qt."""
# Path from repository root: bureau/cleanup.py
import os
from datetime import date
from pathlib import Path

from . import duplicates, filetypes
from .paths import nfc, norm
from .i18n import tr

OLD_DAYS = 30
INSTALLERS = frozenset(".exe .msi .msix .msixbundle .appx .appxbundle .msu .dmg .pkg .deb .rpm .apk .appimage .iso".split())
PARTIAL = frozenset(".crdownload .part .partial .download .tmp".split())  # still being downloaded
AGES = ((365, tr("1 an ou plus")), (90, tr("3 mois à 1 an")), (OLD_DAYS, tr("1 à 3 mois")), (0, tr("moins de 30 jours")))
SIZES = ((100_000_000, tr("100 Mo ou plus")), (10_000_000, tr("10 à 100 Mo")), (0, tr("moins de 10 Mo")))
IN_LIBRARY, IN_FOLDER, UNIQUE = tr("Copie déjà dans la bibliothèque"), tr("Copie dans le dossier examiné"), tr("Aucune copie identique")
GROUPINGS = {"age": "Âge", "type": "Type", "size": tr("Taille"), "duplicate": tr("Doublons")}
TRASH, MOVE = "trash", "move"


def band(value, bands):
    return next(text for low, text in bands if value >= low)


def age_days(stamp, today):
    """Calendar days between a time stamp and today, never negative."""
    return max(0, (today - date.fromtimestamp(stamp)).days)


def type_of(path):
    if path.suffix.lower() in INSTALLERS:
        return tr("Installateur ou programme")
    kind = filetypes.kind_of(path.name)
    return filetypes.KINDS[kind][0] if kind else tr("Autre fichier")


def collect(folder, *, deep=False, skip=(), today=None, step=None):
    """(files, excluded) of a folder. files: dicts with path, size, mtime_ns and days;
    excluded: [(path, reason)]. Links are not followed and nothing is opened.
    deep also reads the subfolders, except projects. skip: folders never entered.
    Raises OSError if the folder itself can't be listed, duplicates.Cancelled if step says so."""
    today = today or date.today()
    files, excluded = [], []
    skip = {os.path.normcase(os.path.realpath(x)) for x in skip}
    waiting = [os.path.realpath(folder)]
    top = waiting[0]
    while waiting:
        current = waiting.pop()
        try:
            with os.scandir(current) as listing:
                entries = sorted(listing, key=lambda x: x.name.casefold())
        except OSError as error:
            if current == top:
                raise
            excluded.append((current, error.strerror or str(error)))
            continue
        for entry in entries:
            duplicates.check(step, 0, 1)
            path, name = Path(entry.path), entry.name
            try:
                info = entry.stat(follow_symlinks=False)
                attributes = getattr(info, "st_file_attributes", 0)
                if entry.is_symlink() or os.path.normcase(os.path.realpath(entry.path)) != os.path.normcase(entry.path):
                    excluded.append((str(path), tr("lien ou raccourci de dossier")))
                elif name.startswith((".", "~$")) or name.lower() in filetypes.IGNORED_FILES or filetypes.is_hidden(info):
                    excluded.append((str(path), tr("fichier caché ou système")))
                elif entry.is_dir():
                    if os.path.normcase(entry.path) in skip:
                        excluded.append((str(path), tr("bibliothèque ou données de l’application")))
                    elif not deep:
                        excluded.append((str(path), tr("sous-dossier non examiné")))
                    elif filetypes.ignored_folder(name) or name.casefold() in filetypes.BROAD_IGNORED_FOLDERS:
                        excluded.append((str(path), tr("dossier technique")))
                    elif filetypes.has_project_marker(os.listdir(entry.path)):
                        excluded.append((str(path), tr("projet, laissé entier")))
                    else:
                        waiting.append(entry.path)
                elif path.suffix.lower() in PARTIAL:
                    excluded.append((str(path), tr("téléchargement incomplet")))
                elif attributes & filetypes.ONLINE_ONLY:
                    excluded.append((str(path), tr("en ligne seulement")))
                elif entry.is_file():
                    # the later of the two: a download can keep the server's older modification date
                    arrived = max(info.st_mtime, getattr(info, "st_birthtime", info.st_ctime))
                    files.append({"path": path, "size": info.st_size, "mtime_ns": info.st_mtime_ns,
                                  "days": age_days(arrived, today)})
            except (OSError, OverflowError, ValueError) as error:
                excluded.append((str(path), getattr(error, "strerror", None) or str(error)))
    return files, excluded


def key_of(path, library):
    """The key under which the app keeps a file's information."""
    path, library = Path(path), Path(library)
    return nfc(path.relative_to(library).as_posix() if library in path.parents else path.as_posix())


def compare_list(files, known, library):
    """[(key, path)] to give duplicates.exact: the examined files, and the library's files
    of the same size. known: [(key, path)] of the library. A file in both is listed once."""
    found = {os.path.normcase(str(x["path"])): (key_of(x["path"], library), x["path"]) for x in files}
    sizes = {x["size"] for x in files if x["size"]}
    for key, path in known:
        place = os.path.normcase(str(path))
        if place in found:
            continue
        seen = duplicates.look(path)
        if not isinstance(seen, str) and seen[1] in sizes:
            found[place] = key, path
    return list(found.values())


def matches(stem, name):
    """How many words of a group or project name a file name holds; 0 unless it holds them all."""
    words = set(norm(name).split())
    if not words or not any(len(w) > 2 and not w.isdigit() for w in words):
        return 0
    return len(words) if words <= set(norm(stem).split()) else 0


def review(files, groups, library, destinations):
    """The candidates among the files: old ones, installers and copies. Each gets its
    categories, the reasons it is listed and a suggested destination.
    groups: those of duplicates.exact over compare_list().
    destinations: [{"kind": "group" or "project", "name", "match": names to look for, "folder", "level"}]."""
    library = Path(library)
    examined = {key_of(x["path"], library): x for x in files}
    copies = {key: [other for other in group["keys"] if other != key] for group in groups for key in group["keys"]}
    result = []
    for key, file in examined.items():
        path, days = file["path"], file["days"]
        installer = path.suffix.lower() in INSTALLERS
        others = copies.get(key, [])
        if days < OLD_DAYS and not installer and not others:
            continue
        outside = [x for x in others if x not in examined]
        status = IN_LIBRARY if outside else IN_FOLDER if others else UNIQUE
        reasons, suggestion = [], None
        if days >= OLD_DAYS:
            reasons.append(tr("Arrivé ou modifié il y a {0} jours (seuil : {1})").format(days, OLD_DAYS))
        if installer:
            reasons.append(tr("Installateur ou programme ({0})").format(path.suffix.lower()))
        if others:
            reasons.append(tr("Contenu identique à : {0}").format(', '.join(outside or others)))
            advice = tr("Comparer avec « Examiner les doublons » avant de retirer une copie")
        elif installer:
            advice = tr("Corbeille, si le programme est déjà installé ou peut être téléchargé de nouveau")
            suggestion = {"action": TRASH} if days >= OLD_DAYS else None
        else:
            scored = [(max(matches(path.stem, name) for name in x["match"]), x) for x in destinations]
            score, best = max(scored, key=lambda x: x[0], default=(0, None))
            if score:
                what = tr("du projet") if best["kind"] == "project" else tr("du groupe")
                advice = tr("Ranger : le nom du fichier contient le nom {0} « {1} »").format(what, best['name'])
                suggestion = {"action": MOVE, "destination": best}
            else:
                advice = tr("Aucune destination reconnue : à décider")
        result.append({**file, "key": key, "age": band(days, AGES), "type": type_of(path),
                       "size_band": band(file["size"], SIZES), "duplicate": status, "copies": others,
                       "reasons": reasons, "advice": advice, "suggestion": suggestion})
    result.sort(key=lambda x: (-x["days"], x["key"].casefold()))
    return result


def grouped(items, by):
    """[(title, items)] in a stable order: oldest and biggest first."""
    field = {"age": "age", "type": "type", "size": "size_band", "duplicate": "duplicate"}[by]
    order = {"age": [x for _, x in AGES], "size": [x for _, x in SIZES],
             "duplicate": [IN_LIBRARY, IN_FOLDER, UNIQUE]}.get(by) or sorted({x[field] for x in items})
    return [(title, found) for title in order if (found := [x for x in items if x[field] == title])]


def target_of(item, action):
    return Path(action["destination"]["folder"]) / item["path"].name


def plan(items, actions):
    """[(item, action, target or None, problem or None)] for the items given an action.
    actions: {key: action}. Nothing is changed."""
    result, taken = [], set()
    for item in items:
        action = actions.get(item["key"])
        if not action:
            continue
        target = problem = None
        if action["action"] == MOVE:
            target = target_of(item, action)
            place = os.path.normcase(str(target))
            if place == os.path.normcase(str(item["path"])):
                problem = tr("Déjà à cet endroit.")
            elif os.path.lexists(target):
                problem = tr("Un fichier de ce nom existe déjà à destination.")
            elif place in taken:
                problem = tr("Un autre fichier de cette liste prend déjà ce nom.")
            taken.add(place)
        elif item["copies"]:
            problem = tr("Ce fichier a des copies : passe par « Examiner les doublons ».")
        result.append((item, action, target, problem))
    return result


def changed(item):
    """Why the file is no longer the one that was reviewed, or None."""
    try:
        info = os.stat(item["path"], follow_symlinks=False)
    except OSError:
        return tr("n’est plus là.")
    if (info.st_size, info.st_mtime_ns) != (item["size"], item["mtime_ns"]):
        return tr("a changé depuis l’analyse.")
