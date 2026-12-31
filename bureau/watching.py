"""Filesystem notifications for the scanned folders, and the reading of what they report.
No Qt, so it is easy to test."""
# Path from repository root: bureau/watching.py
import os
import sys
import threading
import time
import unicodedata

from . import filetypes
from .i18n import tr

try:  # without it every folder is read again from time to time, as before
    from watchdog import events
    from watchdog.observers import Observer
    if sys.platform == "win32":  # reading a file must not count as changing it
        from watchdog.observers.winapi import WATCHDOG_FILE_NOTIFY_FLAGS
        NOTIFY = {"notify_filter": WATCHDOG_FILE_NOTIFY_FLAGS & ~0x20}  # last access time
    else:
        NOTIFY = {}
except ImportError:
    Observer, events, NOTIFY = None, None, {}

SETTLE, LATEST = 0.5, 5.0  # seconds of quiet awaited, and the longest a change waits
LIMIT = 500  # changed paths kept; past that the folder is read again as a whole
POLL, SAFETY = 300, 1800  # full reading: unwatched folders, and watched ones in case of a silent loss
CHECK = 2.0  # how often the watched folders are checked to be there
EVERYTHING = ""  # the changed path that stands for the whole folder


def fold(path):
    """A path as compared with others."""
    return os.path.normcase(unicodedata.normalize("NFC", path)).replace("\\", "/")


def within(path, prefixes):
    """True if path is one of the folded prefixes or is below one. "" covers everything."""
    if EVERYTHING in prefixes:
        return True
    parts = fold(path).split("/")
    return any("/".join(parts[:n]) in prefixes for n in range(1, len(parts) + 1))


def merge(old, covered, new, kept=()):
    """old ({relative path: values}) with everything under the covered paths replaced by new.
    What is under a kept path could not be read, and stays."""
    covered, kept = {fold(x) for x in covered}, {fold(x) for x in kept}
    merged = {key: value for key, value in old.items() if not within(key, covered) or within(key, kept)}
    merged.update(new)
    return merged


def unwatchable(path):
    """Why notifications are not asked for in this folder, or None. A watched folder is held
    open, which would keep a removable drive from being ejected; network shares lose events."""
    path = os.path.abspath(path)
    if sys.platform == "win32":
        import ctypes
        drive = os.path.splitdrive(path)[0]
        kind = 4 if drive.startswith("\\\\") else ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")
        return {2: tr("disque amovible"), 4: tr("dossier réseau"), 5: tr("disque optique")}.get(kind)
    if sys.platform == "darwin" and path.startswith("/Volumes/"):
        return tr("volume externe ou réseau")
    return None


class Folder:
    """One folder to follow, and what was reported about it since it was last read."""
    def __init__(self, path, broad, skip, clock):
        self.path, self.broad, self.observer, self.reason = str(path), broad, None, None
        base = fold(os.path.abspath(self.path)).rstrip("/") + "/"
        # a skipped folder that contains this one does not apply to it
        self.skip = {s for s in (fold(os.path.abspath(x)).rstrip("/") for x in skip)
                     if not base.startswith(s + "/")}
        self.lock, self.clock = threading.Lock(), clock
        # macOS reports real paths
        self.heads = {fold(os.path.abspath(x)).rstrip("/") + "/" for x in (self.path, os.path.realpath(self.path))}
        self.pending, self.first, self.last = set(), 0, 0
        self.missing, self.read_at, self.lost_at = False, clock(), float("-inf")

    def relative(self, path):
        """The "/" separated path under the folder, or None if it is not of interest."""
        path = os.path.abspath(os.fsdecode(path))
        head = next((x for x in self.heads if fold(path).startswith(x)), None)
        if head is None:
            return None
        if self.skip and within(path, self.skip):
            return None
        parts = path.replace("\\", "/")[len(head):].split("/")
        for part in parts[:-1]:  # inside excluded folders nothing matters
            if filetypes.ignored_folder(part) or self.broad and part.casefold() in filetypes.BROAD_IGNORED_FOLDERS:
                return None
        return "/".join(parts)

    def add(self, relative):
        with self.lock:
            now = self.clock()
            if not self.pending:
                self.first = now
            self.last = now
            if EVERYTHING in self.pending:
                return
            self.pending.add(relative)
            if relative == EVERYTHING or len(self.pending) > LIMIT:
                self.pending = {EVERYTHING}

    def event(self, event):
        """Called on the watcher's thread."""
        kind = event.event_type
        if isinstance(event, events.EventsLostEvent):
            return self.add(EVERYTHING)
        # a folder is "modified" whenever something in it changes: that change is reported too
        if kind not in ("created", "deleted", "moved", "modified", "attrib") or \
                event.is_directory and kind in ("modified", "attrib"):
            return
        for path in (event.src_path, event.dest_path):
            relative = self.relative(path) if path else None
            if relative is None:
                continue
            parent, _, name = relative.rpartition("/")
            marker = name.casefold() in filetypes.PROJECT_MARKERS or name.casefold().endswith(".sln")
            if marker and parent and kind not in ("modified", "attrib"):
                relative = parent  # the folder becomes, or stops being, a project
            self.add(relative)

    def take(self, delay=0):
        """The changed paths once things are quiet, else an empty set. A reading of the whole
        folder waits until `delay` seconds after the last one."""
        with self.lock:
            now = self.clock()
            if not self.pending or now - self.last < SETTLE and now - self.first < LATEST:
                return set()
            if EVERYTHING in self.pending:
                if now - self.lost_at < delay:
                    return set()
                self.lost_at = self.read_at = now
            taken, self.pending = self.pending, set()
        folded = {fold(x) for x in taken}
        # a path under another changed one is read with it
        return {x for x in taken if "/" not in x or not within(x.rpartition("/")[0], folded)}

    def requeue(self, paths):
        for path in paths:
            self.add(path)


class Watcher:
    """Watches folders under names chosen by the caller. A folder that can't be watched, or
    stops being watchable, is reported as wholly changed from time to time instead."""
    def __init__(self, clock=time.monotonic):
        self.folders, self.clock, self.checked = {}, clock, float("-inf")

    def set(self, wanted):
        """wanted: {name: (path, broad, skipped folders)}. Keeps the watches already there."""
        for name in [n for n in self.folders if n not in wanted]:
            self.release(self.folders.pop(name))
        for name, (path, broad, skip) in wanted.items():
            new, old = Folder(path, broad, skip, self.clock), self.folders.get(name)
            if old and (old.path, old.broad, old.skip) == (new.path, new.broad, new.skip):
                continue
            if old:
                self.release(old)
            self.folders[name] = new
            self.start(new)

    def start(self, folder):
        """Ask for notifications. False, with the reason kept, if there will be none."""
        reason = unwatchable(folder.path)  # a network share is not even asked whether it is there
        folder.missing = reason != tr("dossier réseau") and not os.path.isdir(folder.path)
        folder.reason = (tr("dossier inaccessible") if folder.missing else
                         reason or (tr("module « watchdog » absent") if Observer is None else None))
        if folder.reason:
            return False
        observer = None
        try:
            observer = Observer(timeout=0.1, **NOTIFY)  # the timeout is how long stopping takes
            handler = events.FileSystemEventHandler()
            handler.dispatch = folder.event
            observer.schedule(handler, folder.path, recursive=True)
            observer.start()
        except Exception as error:  # too many watches, no rights, a system that can't
            folder.reason = tr("surveillance impossible ({0})").format(error)
            self.stop_observer(observer)
            return False
        folder.observer = observer
        return True

    def stop_observer(self, observer):
        if observer:
            try:
                observer.stop()
                if observer.is_alive():
                    observer.join(2)
            except Exception:  # already broken
                pass

    def release(self, folder):
        observer, folder.observer = folder.observer, None
        self.stop_observer(observer)

    def check(self):
        """Notice folders that went away or came back, and plan the periodic readings.
        True if what is watched changed."""
        now = self.clock()
        if now - self.checked < CHECK:
            return False
        self.checked, changed = now, False
        for folder in self.folders.values():
            # asking about an absent network share can block for long: it is only polled
            there = True if folder.reason == tr("dossier réseau") else os.path.isdir(folder.path)
            if folder.observer:
                alive = folder.observer.is_alive() and all(x.is_alive() for x in folder.observer.emitters)
                if not there or not alive:
                    self.release(folder)
                    folder.missing, changed = not there, True
                    folder.reason = tr("surveillance interrompue") if there else tr("dossier inaccessible")
                    if there and not self.start(folder):
                        continue
                    if there:  # what happened in between was not reported
                        folder.add(EVERYTHING)
                elif now - folder.read_at >= SAFETY:
                    folder.read_at = now
                    folder.add(EVERYTHING)
            elif folder.missing and there:  # reconnected: watch again and catch up
                self.start(folder)
                changed = True
                folder.add(EVERYTHING)
            elif not there:
                changed |= not folder.missing
                folder.missing, folder.reason = True, tr("dossier inaccessible")
            elif now - folder.read_at >= POLL:
                folder.read_at = now
                folder.add(EVERYTHING)
        return changed

    def watching(self, name):
        folder = self.folders.get(name)
        return bool(folder and folder.observer)

    def unwatched(self):
        """[(path, reason)] of the folders without notifications."""
        return [(f.path, f.reason) for f in self.folders.values() if not f.observer]

    def stop(self):
        self.set({})


class Patch:
    """What reading the changed paths of one folder found. Paths are relative to it."""
    def __init__(self, name, path, paths):
        self.name, self.path, self.paths = name, str(path), paths
        self.found, self.folders, self.offline, self.covered = {}, set(), set(), set()
        self.inside, self.inside_covered = {}, set()  # files within projects (whole user folder)
        self.errors, self.unreadable = [], set()
        self.failed = False  # the folder itself could not be read: nothing is known


class Refresh:
    """Reads the changed paths on a thread. Read `patches` once `running` is False.
    jobs: [(name, folder, changed paths, options of filetypes.scan)]. The option "projects",
    a dict of options, also lists the files within the projects found."""
    def __init__(self, jobs):
        self.jobs = jobs
        self.patches = [Patch(name, path, paths) for name, path, paths, _ in jobs]
        self.cancelled = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    @property
    def running(self):
        return self.thread.is_alive()

    def cancel(self):
        self.cancelled.set()

    def run(self):
        for patch, (*_, options) in zip(self.patches, self.jobs):
            options = dict(options)
            projects = options.pop("projects", None)
            try:
                for path in sorted(patch.paths):
                    if self.cancelled.is_set():
                        return
                    self.read(patch, path, options, projects)
                os.scandir(patch.path).close()  # gone meanwhile: what looked deleted is not
            except Exception as error:
                patch.failed = True
                patch.errors.append((patch.path, str(error)))

    def read(self, patch, path, options, projects):
        def error(where, problem):
            patch.errors.append((str(where), str(problem)))
            parent, name = os.path.split(str(where))
            real = os.path.join(os.path.realpath(parent), name)
            patch.unreadable.add(os.path.relpath(real, os.path.realpath(patch.path)).replace("\\", "/"))

        covered, offline = [], set()
        found = filetypes.scan(patch.path, error, under=path, covered=covered, folders=patch.folders,
                               offline=offline, cancelled=self.cancelled.is_set, **options)
        patch.found.update(found)
        patch.offline.update(offline)
        patch.covered.update(covered)
        if projects is None:
            return
        for top in covered:
            entries = [k for k, v in found.items() if v[3] == filetypes.PROJECT and within(k, {fold(top)})]
            for project in entries:
                # a change inside a project: only that part of its files is read again
                rest = path[len(project) + 1:] if fold(path).startswith(fold(project) + "/") else ""
                inside_covered, offline = [], set()
                try:
                    inside = filetypes.scan(os.path.join(patch.path, project), error, under=rest, covered=inside_covered,
                                            offline=offline, cancelled=self.cancelled.is_set, **projects)
                except OSError as problem:
                    error(os.path.join(patch.path, project), problem)
                    continue
                patch.inside.update((f"{project}/{key}", value) for key, value in inside.items())
                patch.offline.update(f"{project}/{key}" for key in offline)
                patch.inside_covered.update(f"{project}/{x}".rstrip("/") for x in inside_covered)
            if not entries:
                patch.inside_covered.add(top)
