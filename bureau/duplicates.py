"""Identical and nearly identical files. Only reads; never changes anything. No Qt."""
# Path from repository root: bureau/duplicates.py
import hashlib
import os
from collections import Counter
from pathlib import Path

from .filetypes import ONLINE_ONLY
from .paths import norm
from .i18n import tr

CHUNK = 1024 ** 2
PASSAGE = 5      # words in a compared passage
ALIKE = 0.8      # share of passages two texts must have in common
SHORTEST = 20    # passages; shorter texts look alike by chance
COMMON = 50      # a passage found in more documents than this is boilerplate
# their indexed text leaves the numbers out: two different budgets would look the same
NOT_COMPARED = frozenset((".xlsx", ".xlsm"))


class Cancelled(Exception):
    pass


def check(step, done=0, total=0):
    if step and not step(done, total):
        raise Cancelled


def look(path):
    """(identity on disk, size), or a French reason why the file is left out."""
    try:
        info = os.stat(path)
        if getattr(info, "st_file_attributes", 0) & ONLINE_ONLY:
            return tr("en ligne seulement")  # reading it would download it
        if not os.path.isfile(path):
            return tr("pas un fichier")
    except OSError as error:
        return error.strerror or str(error)
    # two names of one file (link, overlapping folders) are not two copies
    identity = (info.st_dev, info.st_ino) if info.st_ino else os.path.normcase(os.path.realpath(path))
    return identity, info.st_size


def digest(path, step=None, done=0, total=0):
    found = hashlib.sha256()
    with open(path, "rb") as file:
        while True:
            check(step, done, total)
            data = file.read(CHUNK)
            if not data:
                return found.hexdigest()
            found.update(data)
            done += len(data)


def exact(files, step=None):
    """files: [(key, path)]. Returns (groups, skipped): groups are {"size", "digest", "keys"} with
    two keys or more, biggest saving first; skipped is [(key, reason)].
    step(bytes read, bytes to read) returns False to cancel, which raises Cancelled."""
    sizes, skipped, seen = {}, [], set()
    # a link sorts after the file it points to, so the file itself is the one listed
    for key, path in sorted(files, key=lambda x: (os.path.islink(x[1]), x[0])):
        check(step)
        found = look(path)
        if isinstance(found, str):
            skipped.append((key, found))
            continue
        identity, size = found
        if size and identity not in seen:  # empty files hold nothing to save
            seen.add(identity)
            sizes.setdefault(size, []).append((key, path))
    # only files of the same size can be identical: the others are not even opened
    candidates = [(size, same) for size, same in sizes.items() if len(same) > 1]
    total = sum(size * len(same) for size, same in candidates)
    groups, done = {}, 0
    for size, same in candidates:
        for key, path in same:
            try:
                groups.setdefault((size, digest(path, step, done, total)), []).append(key)
            except OSError as error:
                skipped.append((key, error.strerror or str(error)))
            done += size
    result = [{"size": size, "digest": value, "keys": sorted(keys)}
              for (size, value), keys in groups.items() if len(keys) > 1]
    result.sort(key=lambda g: (-saving(g), g["keys"]))
    return result, skipped


def saving(group):
    """Bytes freed if a single copy of the group were kept."""
    return group["size"] * (len(group["keys"]) - 1)


def unsafe(groups, picked, paths, step=None):
    """Read the files again just before removing the picked keys. Returns why it must not be done,
    or None. A copy that is not picked, still identical, has to remain in every group touched.
    paths: {key: path}."""
    for group in groups:
        chosen = [k for k in group["keys"] if k in picked]
        if not chosen:
            continue
        removed = set()
        for key in chosen:
            found = look(paths[key])
            try:
                if isinstance(found, str) or digest(paths[key], step) != group["digest"]:
                    return tr("« {0} » a changé depuis l’analyse.").format(key)
            except OSError:
                return tr("« {0} » ne peut plus être lu.").format(key)
            removed.add(found[0])
        for key in group["keys"]:
            if key in picked:
                continue
            found = look(paths[key])
            try:
                if not isinstance(found, str) and found[0] not in removed \
                        and digest(paths[key], step) == group["digest"]:
                    break
            except OSError:
                pass
        else:
            return tr("Aucune copie identique ne resterait pour le groupe de « ") + chosen[0] + " »."


def comparable(path):
    return Path(path).suffix.lower() not in NOT_COMPARED


def passages(words):
    return {hash(tuple(words[n:n + PASSAGE])) for n in range(len(words) - PASSAGE + 1)}


def near(texts, step=None, limit=200):
    """texts: {key: text}. Pairs of keys sharing most of their passages, closest first:
    {"keys": (a, b), "score": 0 to 1, "only": (words only in a, words only in b)}.
    step(documents done, documents) returns False to cancel."""
    words, found, holders = {}, {}, {}
    for n, key in enumerate(sorted(texts)):
        check(step, n, len(texts))
        split = norm(texts[key]).split()
        mine = passages(split)
        if len(mine) >= SHORTEST:
            words[key], found[key] = split, mine
            for passage in mine:
                holders.setdefault(passage, []).append(key)
    result = []
    for n, key in enumerate(found):
        check(step, n, len(found))
        candidates = Counter(other for passage in found[key] if len(holders[passage]) <= COMMON
                             for other in holders[passage] if other > key)
        for other in candidates:
            a, b = found[key], found[other]
            if min(len(a), len(b)) < ALIKE * max(len(a), len(b)):
                continue
            shared = len(a & b)
            score = shared / (len(a) + len(b) - shared)
            if score >= ALIKE:
                first, second = set(words[key]), set(words[other])
                only = tuple(list(dict.fromkeys(w for w in words[k] if w not in theirs))[:6]
                             for k, theirs in ((key, second), (other, first)))
                result.append({"keys": (key, other), "score": score, "only": only})
    result.sort(key=lambda x: (-x["score"], x["keys"]))
    return result[:limit]
