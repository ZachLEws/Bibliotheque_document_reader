# Path from repository root: tests/test_watching.py
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtWidgets import QApplication

from bureau import app, filetypes, sources, watching, workspaces
from bureau.config import CFG, FOLDERS
from dispose import dispose

WATCHDOG = watching.Observer is not None


def until(condition, step=lambda: None, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        step()
        if condition():
            return True
        time.sleep(0.02)
    return False


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Folders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(sources.canonical(temp.name))


class PartTests(Folders):
    """Reading one path gives what reading the whole folder gives for it."""
    def setUp(self):
        super().setUp()
        for name in ("a.txt", "sub/b.txt", "sub/deep/c.txt", "code/package.json", "code/src/d.py",
                     "sub/node_modules/e.txt", ".hidden/f.txt", "cache/g.txt", "games/h.txt"):
            touch(self.base / name)

    def test_every_path_matches_the_whole_scan(self):
        options = {"broad": True, "closed": ("games",)}
        whole = filetypes.scan(self.base, **options)
        for path in (p.relative_to(self.base).as_posix() for p in self.base.rglob("*")):
            covered = []
            part = filetypes.scan(self.base, under=path, covered=covered, **options)
            self.assertEqual(part, {k: v for k, v in whole.items() if watching.within(k, {watching.fold(covered[0])})},
                             path)

    def test_covered_is_where_the_reading_stopped(self):
        for path, expected in (("code/src/d.py", "code"), ("gone/x.txt", "gone"), ("sub/gone.txt", "sub/gone.txt"),
                               ("sub/node_modules/e.txt", "sub/node_modules")):
            covered = []
            filetypes.scan(self.base, under=path, covered=covered)
            self.assertEqual(covered, [expected])

    def test_merge_replaces_what_was_covered_and_keeps_what_was_unreadable(self):
        old = {"a": 1, "sub/b": 2, "sub/locked/c": 3, "subway": 4}
        self.assertEqual(watching.merge(old, ["sub"], {"sub/d": 5}, ["sub/locked"]),
                         {"a": 1, "sub/d": 5, "sub/locked/c": 3, "subway": 4})
        self.assertEqual(watching.merge(old, [""], {}), {})


class QueueTests(Folders):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.folder = watching.Folder(self.base, True, [self.base / "data"], self.clock)

    def test_bursts_wait_for_quiet_and_duplicates_are_one(self):
        for _ in range(20):
            self.folder.add("a.txt")
            self.clock.now += 0.1
            self.assertEqual(self.folder.take(), set())
        self.clock.now += watching.SETTLE
        self.assertEqual(self.folder.take(), {"a.txt"})
        self.assertEqual(self.folder.take(), set())

    def test_a_change_that_never_stops_is_still_read(self):
        taken = set()
        for _ in range(100):
            self.folder.add("log.txt")
            self.clock.now += 0.1
            taken |= self.folder.take()
        self.assertEqual(taken, {"log.txt"})

    def test_paths_under_another_changed_path_are_read_with_it(self):
        for path in ("new", "new/a.txt", "new/sub/b.txt", "newer.txt", "top.txt"):
            self.folder.add(path)
        self.clock.now += 1
        self.assertEqual(self.folder.take(), {"new", "newer.txt", "top.txt"})

    def test_a_storm_becomes_one_reading_of_the_folder_and_not_too_often(self):
        def storm():
            for n in range(watching.LIMIT + 50):
                self.folder.add(f"{n}.txt")
            self.clock.now += 1
        storm()
        self.assertEqual(self.folder.take(30), {watching.EVERYTHING})
        storm()
        self.assertEqual(self.folder.take(30), set())
        self.clock.now += 30
        self.assertEqual(self.folder.take(30), {watching.EVERYTHING})

    @unittest.skipUnless(WATCHDOG, "watchdog")
    def test_events_exclusions_markers_and_lost_events(self):
        events = watching.events

        def paths(*sent):
            for event in sent:
                self.folder.event(event)
            self.clock.now += 1
            return self.folder.take()
        at = lambda name: str(self.base / name)
        self.assertEqual(paths(events.FileModifiedEvent(at("node_modules/a.js")),
                               events.FileCreatedEvent(at(".git/objects/x")),
                               events.FileCreatedEvent(at("cache/a.txt")),
                               events.FileCreatedEvent(at("data/index.sqlite")),
                               events.DirModifiedEvent(at("sub"))), set())
        self.assertEqual(paths(events.FileMovedEvent(at("old.txt"), at("new.txt"))), {"old.txt", "new.txt"})
        self.assertEqual(paths(events.FileCreatedEvent(at("proj/package.json"))), {"proj"})
        self.assertEqual(paths(events.FileModifiedEvent(at("proj/package.json"))), {"proj/package.json"})
        self.assertEqual(paths(events.DirCreatedEvent(at("other/.git"))), {"other"})
        self.assertEqual(paths(events.EventsLostEvent(str(self.base), is_directory=True)), {watching.EVERYTHING})


class RefreshTests(Folders):
    def read(self, paths, **options):
        refresh = watching.Refresh([("x", self.base, set(paths), options)]).start()
        refresh.thread.join(10)
        return refresh.patches[0]

    def test_only_the_changed_paths_are_read(self):
        touch(self.base / "new.txt")
        touch(self.base / "other/untouched.txt")
        patch = self.read(["new.txt", "gone.txt"])
        self.assertEqual((sorted(patch.found), sorted(patch.covered), patch.failed),
                         (["new.txt"], ["gone.txt", "new.txt"], False))

    def test_a_folder_that_went_away_tells_nothing(self):
        self.base = self.base / "unplugged"
        self.assertTrue(self.read(["a.txt"]).failed)

    def test_an_unreadable_folder_keeps_what_was_known(self):
        touch(self.base / "locked/a.txt")
        real = os.scandir

        def scandir(path="."):
            if Path(path).name == "locked":
                raise PermissionError("denied")
            return real(path)
        with mock.patch("os.scandir", scandir):
            patch = self.read(["locked"])
        self.assertEqual(watching.merge({"locked/a.txt": 1}, patch.covered, patch.found, patch.unreadable),
                         {"locked/a.txt": 1})

    def test_cancelled(self):
        touch(self.base / "a.txt")
        refresh = watching.Refresh([("x", self.base, {""}, {})])
        refresh.cancel()
        refresh.start().thread.join(10)
        self.assertEqual(refresh.patches[0].found, {})


class WatcherTests(Folders):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.watcher = watching.Watcher(self.clock)
        self.addCleanup(self.watcher.stop)
        self.root = self.base / "root"
        self.root.mkdir()

    def start(self):
        self.watcher.set({"x": (self.root, True, [])})
        return self.watcher.folders["x"]

    def check(self, seconds=watching.CHECK):
        self.clock.now += seconds
        return self.watcher.check()

    def take(self, folder):
        self.clock.now += 1
        return folder.take()

    def test_a_watch_that_fails_falls_back_to_polling(self):
        broken = mock.Mock(side_effect=OSError("too many watches"))
        with mock.patch.object(watching, "Observer", broken), mock.patch.object(watching, "unwatchable", lambda _: None):
            folder = self.start()
        self.assertFalse(self.watcher.watching("x"))
        self.assertIn("too many watches", self.watcher.unwatched()[0][1])
        self.check()
        self.assertEqual(self.take(folder), set())
        self.check(watching.POLL)
        self.assertEqual(self.take(folder), {watching.EVERYTHING})

    def test_network_and_removable_folders_are_only_polled(self):
        with mock.patch.object(watching, "unwatchable", lambda _: "disque amovible"):
            folder = self.start()
        self.assertEqual(self.watcher.unwatched(), [(str(self.root), "disque amovible")])
        self.check(watching.POLL)
        self.assertEqual(self.take(folder), {watching.EVERYTHING})

    @unittest.skipUnless(WATCHDOG, "watchdog")
    def test_disconnect_and_reconnect(self):
        folder = self.start()
        self.assertTrue(self.watcher.watching("x"))
        away = self.base / "away"
        os.rename(self.root, away)
        self.assertTrue(self.check())
        self.assertFalse(self.watcher.watching("x"))
        self.assertEqual(self.watcher.unwatched()[0][1], "dossier inaccessible")
        self.take(folder)
        os.rename(away, self.root)
        self.assertTrue(self.check())
        self.assertTrue(self.watcher.watching("x"))
        self.assertEqual(self.take(folder), {watching.EVERYTHING})  # to catch up

    @unittest.skipUnless(WATCHDOG, "watchdog")
    def test_watched_folders_are_still_read_now_and_then(self):
        folder = self.start()
        self.check(watching.SAFETY)
        self.assertEqual(self.take(folder), {watching.EVERYTHING})


@unittest.skipUnless(WATCHDOG, "watchdog")
class WindowTests(Settings):
    """The real notifications, from the file to the text index."""
    def setUp(self):
        super().setUp()
        self.base = Path(sources.canonical(self.base))
        self.root, self.extra = self.base / "root", self.base / "extra"
        self.lib = self.root / "bibliothèque"
        touch(self.lib / "first.txt", "cucumber")
        touch(self.extra / "outside.txt", "tomato")
        touch(self.root / "index.json", "{}")
        saved = dict(CFG), FOLDERS["literal"]
        self.addCleanup(lambda: (CFG.clear(), CFG.update(saved[0]), FOLDERS.__setitem__("literal", saved[1])))
        for target, name, value in ((watching, "SETTLE", 0.1), (watching, "unwatchable", lambda _: None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        self.window.programmer = True  # also index text files
        self.window.set_setting("folders", [str(self.extra)])
        self.window.set_setting("scope", "custom")
        self.window.scan()
        self.settle()

    def step(self):
        QApplication.processEvents()
        if self.window.source_scan and not self.window.source_scan.running:
            self.window.poll_sources()
        self.window.pump_watch()
        self.window.collect()

    def outside(self, name):
        return (self.extra / name).as_posix()

    def rows(self):
        return sorted(r[0] for r in self.window.db.execute("SELECT name FROM files"))

    def listed(self, *keys):
        expected = sorted(keys)
        self.assertTrue(until(lambda: sorted(self.window.number) == expected and self.rows() == expected
                              and not self.window.jobs, self.step), (sorted(self.window.number), self.rows()))

    def settle(self):
        self.listed("first.txt", self.outside("outside.txt"))

    def found(self, word):
        return sorted(r[0] for r in self.window.db.execute("SELECT name FROM pages WHERE pages MATCH ?", (word,)))

    def test_create_change_rename_and_delete_in_both_kinds_of_folder(self):
        self.assertTrue(self.window.notifications.watching("library"))
        walked = []
        real = filetypes.scan

        def scan(folder, *args, **kwargs):
            walked.append(kwargs.get("under", ""))
            return real(folder, *args, **kwargs)
        with mock.patch.object(filetypes, "scan", scan):
            for where, key in ((self.lib, lambda n: n), (self.extra, self.outside)):
                others = ["first.txt", self.outside("outside.txt")]
                touch(where / "sub/new.txt", "zucchini")
                self.listed(*others, key("sub/new.txt"))
                touch(where / "sub/new.txt", "eggplant")
                self.assertTrue(until(lambda: self.found("eggplant") == [key("sub/new.txt")], self.step))
                (where / "sub/new.txt").rename(where / "sub/renamed.txt")
                self.listed(*others, key("sub/renamed.txt"))
                (where / "sub").rename(where / "moved")
                self.listed(*others, key("moved/renamed.txt"))
                shutil.rmtree(where / "moved")
                self.listed(*others)
        self.assertNotIn("", walked)  # no folder was read as a whole

    def test_a_burst_of_files(self):
        names = [f"many/{n}.txt" for n in range(60)]
        for name in names:
            touch(self.lib / name, "radish")
        self.listed("first.txt", self.outside("outside.txt"), *names)

    def test_excluded_folders_stay_out(self):
        touch(self.extra / "node_modules/a.txt")
        touch(self.lib / ".git/b.txt")
        touch(self.extra / "marker.txt")
        self.listed("first.txt", self.outside("outside.txt"), self.outside("marker.txt"))

    def test_a_disconnected_folder_keeps_its_files_and_catches_up(self):
        away = self.base / "away"
        os.rename(self.extra, away)
        self.assertTrue(until(lambda: not self.window.watch_label.isHidden(), self.step))
        until(lambda: False, self.step, 1)
        self.assertEqual(self.rows(), sorted(["first.txt", self.outside("outside.txt")]))
        self.assertIn(self.outside("outside.txt"), self.window.number)
        touch(away / "while_away.txt")
        os.rename(away, self.extra)
        self.listed("first.txt", self.outside("outside.txt"), self.outside("while_away.txt"))
        self.assertTrue(self.window.watch_label.isHidden())

    def test_cancelling_holds_the_changes_until_asked_again(self):
        self.window.auto_sources = False
        touch(self.extra / "later.txt")
        until(lambda: False, self.step, 1)
        self.assertNotIn(self.outside("later.txt"), self.window.number)
        self.window.auto_sources = True
        self.listed("first.txt", self.outside("outside.txt"), self.outside("later.txt"))


@unittest.skipUnless(WATCHDOG, "watchdog")
class UserFolderTests(Settings):
    """The whole user folder, and the projects found in it."""
    def setUp(self):
        super().setUp()
        self.addCleanup(FOLDERS.__setitem__, "literal", False)
        self.base = Path(sources.canonical(self.base))
        self.home = self.base / "home"
        touch(self.home / "notes.txt")
        touch(self.home / "code" / "game" / "package.json", "{}")
        for target, name, value in ((watching, "SETTLE", 0.1), (watching, "unwatchable", lambda _: None),
                                    (app.sources, "user_folder", lambda: self.home),
                                    (app.Path, "home", lambda: self.home)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self, space):
        data = self.home / "Documents" / "data"
        (data / "bibliothèque").mkdir(parents=True)
        (data / "index.json").write_text("{}", encoding="utf-8")
        workspaces.save_spaces([space], {})
        patcher = mock.patch.object(app.Library, "ask_indexing", lambda _: None)  # a modal question
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = app.Library(data)
        self.addCleanup(dispose, self.window)

    def step(self):
        QApplication.processEvents()
        for scan, poll in (("home_scan", "poll_home"), ("project_scan", "poll_projects")):
            if getattr(self.window, scan) and not getattr(self.window, scan).running:
                getattr(self.window, poll)()
        self.window.pump_watch()

    def keys(self):
        return sorted(d["key"] for d in self.window.docs)

    def becomes(self, condition):
        self.assertTrue(until(condition, self.step), (self.keys(), getattr(self.window, "home_within", None)))

    def test_user_folder_and_the_files_inside_its_projects(self):
        self.open("utilisateur")
        window = self.window
        self.becomes(lambda: {"notes.txt", "code/game"} <= set(self.keys()))
        touch(self.home / "code" / "game" / "src" / "main.py")
        self.becomes(lambda: "code/game/src/main.py" in window.home_within)
        (self.home / "code" / "game" / "src" / "main.py").unlink()
        self.becomes(lambda: "code/game/src/main.py" not in window.home_within)
        touch(self.home / "later" / "a.txt")
        self.becomes(lambda: "later/a.txt" in self.keys())
        (self.home / "later").rename(self.home / "sooner")
        self.becomes(lambda: "sooner/a.txt" in self.keys() and "later/a.txt" not in self.keys())
        (self.home / "code" / "game" / "package.json").unlink()  # no longer a project
        self.becomes(lambda: "code/game" not in self.keys() and not window.home_within)

    def test_projects_appear_and_disappear(self):
        self.open("programmeur")
        game, tool = (self.home / "code" / "game").as_posix(), (self.home / "tool").as_posix()
        self.becomes(lambda: list(self.window.discovered) == [game])
        touch(self.home / "tool" / "go.mod")
        self.becomes(lambda: sorted(self.window.discovered) == sorted([game, tool]) and tool in self.keys())
        shutil.rmtree(self.home / "tool")
        self.becomes(lambda: list(self.window.discovered) == [game] and tool not in self.keys())


if __name__ == "__main__":
    unittest.main()
