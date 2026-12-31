# Path from repository root: tests/test_health.py
import json
import os
import shutil
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from bureau import app, health, health_dialog, sources
from dispose import dispose


def denied(*folders):
    """Listing or reading anything in these folders fails, as without the rights to them."""
    real_scandir, real_stat = os.scandir, os.stat

    def blocked(path):
        return isinstance(path, (str, os.PathLike)) and any(sources.inside(os.path.abspath(path), str(f)) for f in folders)

    def scandir(path="."):
        if blocked(path):
            raise PermissionError(13, "Accès refusé", str(path))
        return real_scandir(path)

    def stat(path, *args, **kwargs):
        if blocked(path):
            raise PermissionError(13, "Accès refusé", str(path))
        return real_stat(path, *args, **kwargs)
    return mock.patch.multiple(os, scandir=scandir, stat=stat)


class StateTests(Settings):
    def test_only_a_readable_folder_without_the_file_means_missing(self):
        touch(self.base / "lib/sub/a.txt")
        bases = [self.base / "lib"]
        state = lambda name, b=bases: sources.state(self.base / name, b)[0]
        self.assertEqual(state("lib/sub/a.txt"), sources.OK)
        self.assertEqual(state("lib/sub/gone.txt"), sources.MISSING)
        self.assertEqual(state("lib/renamed_folder/a.txt"), sources.MISSING)
        self.assertEqual(state("usb/a.txt", [self.base / "usb"]), sources.UNAVAILABLE)  # the whole root is gone
        self.assertEqual(state("elsewhere/a.txt"), sources.UNAVAILABLE)  # outside every root, folder gone
        with denied(self.base / "lib/sub"):
            self.assertEqual(state("lib/sub/a.txt"), sources.UNREADABLE)
            self.assertEqual(state("lib/sub/gone.txt"), sources.UNREADABLE)


class HealthTests(Settings):
    def setUp(self):
        super().setUp()
        self.root = self.base / "root"
        self.lib = self.root / "bibliothèque"
        touch(self.lib / "math/notes.txt", "cucumber")
        touch(self.lib / "math/other.txt", "tomato")
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "zucchini")
            (self.lib / "lesson.pdf").write_bytes(pdf.tobytes())
        touch(self.root / "index.json", "{}")
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        self.window.programmer = True  # also index text files
        self.window.scan()
        self.index()

    def index(self):
        for _ in range(3):
            for _, job, *_ in list(self.window.jobs.values()):
                job.result(timeout=60)
            self.window.collect()

    def rescan(self):
        self.window.scan()
        self.index()

    def found(self, word):
        return sorted(r[0] for r in self.window.db.execute("SELECT name FROM pages WHERE pages MATCH ?", (word,)))

    def report(self):
        return health_dialog.collect_report(self.window)

    def keys(self, entries):
        return [e["key"] for e in entries]

    def use(self, key):
        """Give a file everything that can be kept about it."""
        w = self.window
        w.favs.add(key)
        w.lists["semaine"] = [key]
        w.opens[key] = 3
        w.save_state()
        (self.root / "modifications.json").write_text(json.dumps({key: {"notes": "à revoir", "tags": ["dys"]}}),
                                                      encoding="utf-8")
        w.scan()

    def test_a_healthy_library_reports_nothing(self):
        self.assertFalse(any(self.report().values()))

    def test_a_deleted_file_known_only_from_the_history_is_not_reported(self):
        self.window.opens["math/notes.txt"] = 1
        (self.lib / "math/notes.txt").unlink()
        self.rescan()
        self.assertEqual(self.report()["missing"], [])
        self.assertEqual(self.found("cucumber"), [])  # confirmed gone: its text is dropped

    def test_a_permission_error_keeps_everything_and_recovers(self):
        self.use("math/notes.txt")
        with denied(self.lib / "math"):
            self.window.scan()
            report = self.report()
            self.assertNotIn("math/notes.txt", self.window.number)
            self.assertEqual(report["missing"], [])
            self.assertEqual(self.keys(report["unavailable"]), ["math/notes.txt", "math/other.txt"])
            self.assertTrue(report["unreadable"])
            self.assertEqual(self.found("cucumber"), ["math/notes.txt"])
            self.assertIn("math/notes.txt", self.window.favs)
        self.rescan()
        self.assertFalse(any(self.report().values()))
        self.assertIn("math/notes.txt", self.window.number)

    def test_an_unplugged_library_keeps_the_index(self):
        with denied(self.lib):
            self.window.purge_index()
            self.window.docs, self.window.number = [], {}
            self.window.purge_index()
        self.assertEqual(self.found("cucumber"), ["math/notes.txt"])

    def test_a_moved_and_renamed_file_is_found_and_relinked_with_its_information(self):
        self.use("math/notes.txt")
        (self.lib / "archive").mkdir()
        os.rename(self.lib / "math/notes.txt", self.lib / "archive/renamed.txt")
        self.rescan()
        report = self.report()
        entry, = report["missing"]
        self.assertEqual(entry["key"], "math/notes.txt")
        self.assertEqual(entry["candidates"], [("archive/renamed.txt", health.IDENTICAL)])
        self.assertIn("favoris", entry["uses"])
        before = (self.root / "modifications.json").read_bytes()
        self.assertEqual((self.root / "modifications.json").read_bytes(), before)  # the report only reads

        self.assertIsNone(health_dialog.relink(self.window, "math/notes.txt", "archive/renamed.txt"))
        self.rescan()
        w = self.window
        self.assertEqual(w.favs, {"archive/renamed.txt"})
        self.assertEqual(w.lists["semaine"], ["archive/renamed.txt"])
        self.assertEqual(w.opens, {"archive/renamed.txt": 3})
        self.assertEqual(w.docs[w.number["archive/renamed.txt"]]["notes"], "à revoir")
        self.assertEqual(self.found("cucumber"), ["archive/renamed.txt"])
        saved, = (self.root / health_dialog.BACKUPS).rglob("modifications.json")
        self.assertEqual(saved.read_bytes(), before)
        self.assertFalse(any(self.report().values()))

    def test_relinking_never_overwrites_information_or_a_returned_file(self):
        self.use("math/notes.txt")
        shutil.copy2(self.lib / "math/notes.txt", self.base / "kept.txt")
        os.rename(self.lib / "math/notes.txt", self.lib / "notes.txt")
        self.assertIn("plus confirmé manquant",
                      health_dialog.relink(self.window, "math/other.txt", "notes.txt"))
        path = self.root / "modifications.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["notes.txt"] = {"notes": "les miennes"}
        path.write_text(json.dumps(data), encoding="utf-8")
        self.rescan()
        entry, = self.report()["missing"]
        self.assertTrue(entry["conflicts"]["notes.txt"])
        before = path.read_bytes()
        self.assertIn("déjà", health_dialog.relink(self.window, "math/notes.txt", "notes.txt"))
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("math/notes.txt", self.window.favs)
        shutil.copy2(self.base / "kept.txt", self.lib / "math/notes.txt")  # it came back
        self.assertIn("plus confirmé manquant",
                      health_dialog.relink(self.window, "math/notes.txt", "notes.txt"))

    def test_a_different_file_with_the_same_name_is_flagged_as_unverified(self):
        self.use("math/notes.txt")
        (self.lib / "math/notes.txt").unlink()
        touch(self.lib / "new/notes.txt", "something else entirely")
        self.rescan()
        entry, = self.report()["missing"]
        self.assertEqual(entry["candidates"], [("new/notes.txt", health.SAME_NAME)])

    def test_a_damaged_file_keeps_its_earlier_text_and_can_be_read_again(self):
        path = self.lib / "lesson.pdf"
        good = path.read_bytes()
        path.write_bytes(good[:20])
        self.rescan()
        self.assertEqual(self.report()["failed"], ["lesson.pdf"])
        self.assertEqual(self.found("zucchini"), ["lesson.pdf"])
        path.write_bytes(good)
        self.assertEqual(health_dialog.reindex(self.window, ["lesson.pdf"]), 1)
        self.assertEqual(self.found("zucchini"), ["lesson.pdf"])  # still searchable meanwhile
        self.rescan()
        self.assertEqual(self.report()["failed"], [])

    def test_a_locked_file_is_unreadable_not_missing(self):
        real = health.open_error
        with mock.patch.object(health, "open_error",
                               lambda p: "verrouillé" if p.name == "lesson.pdf" else real(p)):
            report = self.report()
        self.assertEqual(report["unreadable"], [("lesson.pdf", "verrouillé")])
        self.assertEqual(report["missing"], [])

    def test_rebuilding_the_index_keeps_the_text_of_unavailable_files(self):
        with denied(self.lib / "math"):
            self.window.scan()
            self.window.reindex()
            self.index()
        self.assertEqual(self.found("cucumber"), ["math/notes.txt"])
        self.assertEqual(self.found("zucchini"), ["lesson.pdf"])

    def test_the_report_asks_before_relinking_and_does_nothing_if_refused(self):
        self.use("math/notes.txt")
        os.rename(self.lib / "math/notes.txt", self.lib / "notes.txt")
        self.rescan()
        dialog = health_dialog.Report(self.window, self.report(), self.window)
        self.addCleanup(dialog.deleteLater)
        (item, old, new, _), = dialog.links
        self.assertEqual(item.checkState(0), Qt.Unchecked)
        item.setCheckState(0, Qt.Checked)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as asked:
            dialog.relink_checked()
        self.assertIn(f"{old}  →  {new}", asked.call_args.args[2])
        self.assertIn("math/notes.txt", self.window.favs)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog.relink_checked()
        self.assertEqual(self.window.favs, {"notes.txt"})


if __name__ == "__main__":
    unittest.main()
