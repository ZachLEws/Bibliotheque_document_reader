"""Copying and moving files and folders. No Qt.

Everything is decided first (plan), then done (execute). Nothing is ever overwritten: a file is
only replaced when that was chosen, and the old one is handed to discard() (the trash) rather
than destroyed. A copy is written under a temporary name and takes its real name once complete.
A move to another drive removes the original only after the copy was read back."""
# Path from repository root: bureau/fileops.py
import errno
import hashlib
import json
import os
import shutil
import stat
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .sources import inside
from .i18n import tr

COPY, MOVE = "copy", "move"
SKIP, RENAME, REPLACE, MERGE = "skip", "rename", "replace", "merge"
PARTIAL = ".partiel"  # a file still being written
CHUNK = 1024 * 1024
MOUNT_POINT = 0xA0000003  # the reparse tag of a Windows junction


class Cancelled(Exception):
    pass


class LeftBehind(OSError):
    """The copy is complete but the original could not be removed: both exist."""


@dataclass
class Op:
    source: Path
    target: Path
    is_dir: bool = False
    replace: bool = False


@dataclass
class Plan:
    mode: str
    ops: list = field(default_factory=list)
    cleanup: list = field(default_factory=list)  # merged source folders, removed if left empty
    skipped: list = field(default_factory=list)  # (path, why)


@dataclass
class Result:
    moved: list = field(default_factory=list)  # (source, target, is a folder)
    copied: list = field(default_factory=list)  # targets
    replaced: list = field(default_factory=list)  # targets whose old file was discarded
    failed: list = field(default_factory=list)  # (path, why)
    skipped: list = field(default_factory=list)  # (path, why)
    cancelled: bool = False


def is_link(path):
    """A symbolic link or a junction: it is never followed."""
    if os.path.islink(path):
        return True
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == MOUNT_POINT
    except OSError:
        return False


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def folded(path):
    """Two names that differ only by capitals are one name on Windows and macOS."""
    return os.path.normpath(str(path)).casefold()


def free_name(target, claimed=(), is_dir=False):
    """target, or "name (2).ext", "name (3).ext"… the first that nothing holds."""
    stem, suffix = (target.name, "") if is_dir else (target.stem, target.suffix)
    candidate, n = target, 2
    while os.path.lexists(candidate) or folded(candidate) in claimed:
        candidate, n = target.with_name(f"{stem} ({n}){suffix}"), n + 1
    return candidate


def choices(source, target):
    """What can be done about a name already taken."""
    if not is_link(target):
        if os.path.isdir(source) and os.path.isdir(target):
            return MERGE, RENAME, SKIP
        if os.path.isfile(source) and os.path.isfile(target):
            return REPLACE, RENAME, SKIP
    return RENAME, SKIP


def plan(sources, folder, mode, decide, refuse=lambda source: None):
    """What would be done to put sources into folder. decide(source, target, allowed) answers
    each conflict with one of allowed, or None to give up (Cancelled). refuse(source) gives the
    reason why something must be left alone. Only reads."""
    folder = Path(os.path.abspath(folder))
    result, claimed = Plan(mode), set()
    chosen = list(dict.fromkeys(Path(os.path.abspath(x)) for x in sources))
    # something inside a chosen folder already goes with it
    chosen = [x for x in chosen if not any(y != x and inside(str(x), str(y)) for y in chosen)]

    def add(source, into):
        skip = lambda why: result.skipped.append((source, why))
        if not os.path.lexists(source):
            return skip("introuvable")
        if is_link(source):
            return skip(tr("lien ou raccourci de dossier : non suivi"))
        if not source.name:
            return skip(tr("un disque entier ne peut pas être copié ni déplacé"))
        if why := refuse(source):
            return skip(why)
        is_dir = os.path.isdir(source)
        if is_dir and inside(os.path.realpath(into), os.path.realpath(source)):
            return skip(tr("un dossier ne peut pas être placé dans lui-même"))
        target, replace = into / source.name, False
        if os.path.lexists(target) and same_file(source, target):
            if mode == MOVE:
                return skip(tr("déjà dans ce dossier"))
            target = free_name(target, claimed, is_dir)
        elif folded(target) in claimed:  # two of the chosen items have this name
            target = free_name(target, claimed, is_dir)
        elif os.path.lexists(target):
            allowed = choices(source, target)
            choice = decide(source, target, allowed)
            if choice is None:
                raise Cancelled()
            if choice not in allowed or choice == SKIP:
                return skip(tr("ignoré : le nom est déjà pris"))
            if choice == MERGE:
                try:
                    names = sorted(os.listdir(source))
                except OSError as error:
                    return skip(error.strerror or str(error))
                for name in names:
                    add(source / name, target)
                if mode == MOVE:
                    result.cleanup.append(source)  # after what is inside: deepest first
                return
            if choice == REPLACE:
                replace = True
            else:
                target = free_name(target, claimed, is_dir)
        claimed.add(folded(target))
        result.ops.append(Op(source, target, is_dir, replace))

    for source in chosen:
        add(source, folder)
    return result


def walk(folder, problems):
    """(folders, files) below folder, parents first. Links are reported and left out."""
    folders, files, stack = [], [], [Path(folder)]
    while stack:
        current = stack.pop()
        try:
            names = sorted(os.listdir(current))
        except OSError as error:
            problems.append((current, error.strerror or str(error)))
            continue
        for name in names:
            path = current / name
            if is_link(path):
                problems.append((path, tr("lien ou raccourci de dossier : non suivi")))
            elif os.path.isdir(path):
                folders.append(path)
                stack.append(path)
            else:
                files.append(path)
    return folders, files


def size_of(path):
    try:
        if not os.path.isdir(path):
            return os.path.getsize(path)
        return sum(size_of(x) for x in walk(path, [])[1])
    except OSError:
        return 0


def digest(path, step):
    found = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(CHUNK):
            found.update(block)
            step(0)
    return found.digest()


def keep_origin(source, target):
    """Windows' « downloaded from the Internet » mark follows the copy."""
    if sys.platform != "win32":
        return
    try:
        with open(f"{source}:Zone.Identifier", "rb") as mark:
            data = mark.read(4096)
        with open(f"{target}:Zone.Identifier", "wb") as mark:
            mark.write(data)
    except OSError:  # no mark, or a drive that can't hold one
        pass


class Journal:
    """What is about to be moved, written before it is, so that an interrupted operation can be
    finished at the next start. One JSON value per line."""
    def __init__(self, path):
        self.path = Path(path)

    def write(self, value):
        with open(self.path, "a", encoding="utf-8") as file:
            file.write(json.dumps(value, ensure_ascii=False) + "\n")
            file.flush()

    def moving(self, source, target, is_dir):
        self.write({"move": [str(source), str(target), is_dir]})

    def writing(self, temp):
        self.write({"temp": str(temp)})

    def read(self):
        """([(source, target, is_dir)], [temporary files]). A line cut short is ignored."""
        moves, temps = [], []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
                if "move" in value:
                    source, target, is_dir = value["move"]
                    moves.append((Path(source), Path(target), bool(is_dir)))
                else:
                    temps.append(Path(value["temp"]))
            except (ValueError, KeyError, TypeError):
                continue
        return moves, temps

    def clear(self):
        self.path.unlink(missing_ok=True)


class Runner:
    def __init__(self, plan_, discard, progress, journal):
        self.plan, self.discard, self.progress, self.journal = plan_, discard, progress, journal
        self.result = Result(skipped=list(plan_.skipped))
        self.done, self.total, self.name = 0, sum(size_of(op.source) for op in plan_.ops), ""

    def step(self, size):
        """progress(done, total, name) returns True to stop."""
        self.done += size
        if self.progress(self.done, self.total, self.name):
            raise Cancelled()

    def run(self):
        try:
            for op in self.plan.ops:
                self.name = op.source.name
                self.step(0)
                try:
                    if op.is_dir:
                        self.folder(op)
                    else:
                        self.file(op.source, op.target, op.replace)
                        self.record(op.source, op.target, False)
                except LeftBehind as error:
                    self.result.copied.append(op.target)
                    self.result.failed.append((op.source, str(error)))
                except OSError as error:
                    self.result.failed.append((op.source, error.strerror or str(error)))
            if self.plan.mode == MOVE:
                for folder in self.plan.cleanup:
                    try:
                        os.rmdir(folder)
                    except OSError:  # something stayed in it
                        pass
        except Cancelled:
            self.result.cancelled = True
        return self.result

    def record(self, source, target, is_dir):
        if self.plan.mode == MOVE:
            self.result.moved.append((source, target, is_dir))
        else:
            self.result.copied.append(target)

    def remove_old(self, target):
        """Make room for a replacement that was chosen. Raises OSError if the old file can't be
        put aside: it is then left alone."""
        if os.path.lexists(target):
            if os.path.isdir(target) or self.discard is None:
                raise OSError(tr("l’ancien fichier ne peut pas être mis de côté"))
            self.discard(target)
            self.result.replaced.append(target)

    def file(self, source, target, replace):
        """Copy or move one file. Raises OSError, LeftBehind or Cancelled."""
        size = os.path.getsize(source)
        if not replace and os.path.lexists(target):
            raise OSError(tr("un fichier de ce nom est apparu entre-temps : rien n’est écrasé"))
        if self.plan.mode == MOVE:
            if self.journal:
                self.journal.moving(source, target, False)
            if os.stat(source).st_dev == os.stat(target.parent).st_dev:
                if replace:
                    self.remove_old(target)
                if os.path.lexists(target):  # os.rename replaces a file on macOS and Linux
                    raise OSError(tr("un fichier de ce nom est apparu entre-temps : rien n’est écrasé"))
                try:
                    os.rename(source, target)
                    self.done += size  # no cancel here: what has moved must be recorded
                    return
                except OSError as error:
                    if error.errno != errno.EXDEV:
                        raise
        self.copy(source, target, replace, verify=self.plan.mode == MOVE)
        if self.plan.mode == MOVE:
            try:
                os.remove(source)
            except OSError as error:
                raise LeftBehind(tr("copié, mais l’original n’a pas pu être supprimé ({0}) : les deux existent").format(error.strerror or error)) from error

    def copy(self, source, target, replace, verify):
        temp = target.parent / f".{uuid.uuid4().hex[:12]}{PARTIAL}"
        if self.journal:
            self.journal.writing(temp)
        try:
            written = hashlib.sha256()
            with open(source, "rb") as read, open(temp, "xb") as out:
                while block := read.read(CHUNK):
                    out.write(block)
                    written.update(block)
                    self.step(len(block))
                if verify:
                    out.flush()
                    os.fsync(out.fileno())
            if verify and digest(temp, self.step) != written.digest():
                raise OSError(tr("la copie ne correspond pas à l’original : celui-ci est conservé"))
            keep_origin(source, temp)
            try:
                shutil.copystat(source, temp)
            except OSError:  # a drive that can't keep dates or permissions
                pass
            if replace:
                self.remove_old(target)
            if os.path.lexists(target):
                raise OSError(tr("un fichier de ce nom est apparu entre-temps : rien n’est écrasé"))
            os.rename(temp, target)
        finally:
            if os.path.lexists(temp):
                try:
                    os.chmod(temp, stat.S_IWRITE | stat.S_IREAD)  # a read-only original
                    os.remove(temp)
                except OSError:
                    pass

    def folder(self, op):
        source, target = op.source, op.target
        if os.path.lexists(target):
            raise OSError(tr("un élément de ce nom est apparu entre-temps : rien n’est écrasé"))
        if self.plan.mode == MOVE:
            if self.journal:
                self.journal.moving(source, target, True)
            size = size_of(source)
            try:
                os.rename(source, target)
                self.done += size
                return self.record(source, target, True)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
        problems = []
        folders, files = walk(source, problems)
        done = []
        try:
            os.mkdir(target)
            for folder in folders:
                os.mkdir(target / folder.relative_to(source))
            for file in files:
                self.name = file.name
                destination = target / file.relative_to(source)
                try:
                    self.file(file, destination, False)
                    done.append((file, destination))
                except LeftBehind as error:
                    self.result.copied.append(destination)
                    problems.append((file, str(error)))
                except OSError as error:
                    problems.append((file, error.strerror or str(error)))
        except Cancelled:
            self.result.failed.append((source, tr("interrompu : {0} est incomplet").format(target)))
            self.partly(done)
            raise
        except OSError:
            self.partly(done)
            raise
        if self.plan.mode == MOVE:
            for folder in [*reversed(folders), source]:
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
        self.result.failed.extend(problems)
        if problems or os.path.lexists(source) and self.plan.mode == MOVE:
            self.partly(done)
        else:
            self.record(source, target, True)

    def partly(self, done):
        """A folder that did not go whole: each file that did is recorded on its own."""
        for source, target in done:
            self.record(source, target, False)


def execute(plan_, discard=None, progress=lambda done, total, name: False, journal=None):
    """Do what was planned. One failure does not stop the others. discard(path) puts aside a
    file that is being replaced, and raises OSError if it can't."""
    return Runner(plan_, discard, progress, journal).run()
