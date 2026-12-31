# Path from repository root: tests/test_cleanup.py
import errno
import json
import os
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton, QTreeWidget

from bureau import app, cleanup, cleanup_dialog, duplicates, groups
from dispose import dispose

TODAY = date.today()


def later(days):
    """A "today" seen `days` after the files of the test were made."""
    return TODAY + timedelta(days=days)


class LogicTests(Settings):
    def downloads(self, *names, content=None):
        folder = self.base / "Downloads"
        folder.mkdir(exist_ok=True)
        for name in names:
            touch(folder / name, content or name)
        return folder

    def review(self, folder, days, known=(), destinations=(), **options):
        files, excluded = cleanup.collect(folder, today=later(days), **options)
        library = self.base / "lib"
        found, _ = duplicates.exact(cleanup.compare_list(files, known, library))
        return cleanup.review(files, found, library, list(destinations)), excluded

    def test_age_and_size_boundaries(self):
        noon = datetime(2026, 3, 1, 12).timestamp()
        for day, expected in ((date(2026, 3, 1), 0), (date(2026, 3, 31), 30), (date(2026, 2, 1), 0),
                              (date(2027, 3, 1), 365)):
            self.assertEqual(cleanup.age_days(noon, day), expected)
        self.assertEqual([cleanup.band(n, cleanup.AGES) for n in (0, 29, 30, 89, 90, 364, 365)],
                         ["moins de 30 jours"] * 2 + ["1 à 3 mois"] * 2 + ["3 mois à 1 an"] * 2 + ["1 an ou plus"])
        self.assertEqual([cleanup.band(n, cleanup.SIZES) for n in (9_999_999, 10_000_000, 100_000_000)],
                         ["moins de 10 Mo", "10 à 100 Mo", "100 Mo ou plus"])

    def test_only_old_files_installers_and_copies_are_candidates(self):
        folder = self.downloads("notes.txt", "setup.exe")
        self.assertEqual([x["key"].rpartition("/")[2] for x in self.review(folder, 29)[0]], ["setup.exe"])
        self.assertIsNone(self.review(folder, 29)[0][0]["suggestion"])  # a recent installer is kept
        items = self.review(folder, 30)[0]
        self.assertEqual(len(items), 2)
        setup = next(x for x in items if x["path"].name == "setup.exe")
        self.assertEqual((setup["suggestion"], setup["type"]), ({"action": "trash"}, "Installateur ou programme"))
        self.assertIn("30 jours", setup["reasons"][0])

    def test_copies_in_the_library_and_in_the_folder_are_told_apart(self):
        folder = self.downloads("a.txt", "b.txt", content="twice")
        self.downloads("c.txt", content="in the library")
        touch(self.base / "lib" / "kept.txt", "in the library")
        touch(self.base / "lib" / "other.txt", "not compared: different size!!")
        known = [("kept.txt", self.base / "lib" / "kept.txt"), ("other.txt", self.base / "lib" / "other.txt")]
        items = {x["path"].name: x for x in self.review(folder, 0, known)[0]}
        self.assertEqual({k: v["duplicate"] for k, v in items.items()},
                         {"a.txt": cleanup.IN_FOLDER, "b.txt": cleanup.IN_FOLDER, "c.txt": cleanup.IN_LIBRARY})
        self.assertEqual(items["c.txt"]["copies"], ["kept.txt"])
        self.assertIsNone(items["c.txt"]["suggestion"])
        self.assertIn("kept.txt", " ".join(items["c.txt"]["reasons"]))

    def test_destinations_come_from_names_and_are_explained(self):
        folder = self.downloads("Fractions équivalentes.pdf", "robot-final.py", "IMG_1234.jpg")
        places = [{"kind": kind, "name": name, "match": (name,), "folder": self.base / name, "level": None}
                  for kind, name in (("group", "fractions"), ("project", "Robot"), ("group", "3"))]
        items = {x["path"].name: x for x in self.review(folder, 40, destinations=places)[0]}
        self.assertEqual(items["Fractions équivalentes.pdf"]["suggestion"]["destination"]["name"], "fractions")
        self.assertIn("du projet « Robot »", items["robot-final.py"]["advice"])
        self.assertIsNone(items["IMG_1234.jpg"]["suggestion"])

    def test_excluded_files_are_reported_and_subfolders_are_opt_in(self):
        folder = self.downloads("ok.txt", "film.mp4.crdownload", ".secret", "~$open.docx", "sub/deep.txt",
                                "code/package.json", "node_modules/x.js", "library/mine.txt")
        for deep, listed in ((False, ["ok.txt"]), (True, ["deep.txt", "ok.txt"])):
            files, excluded = cleanup.collect(folder, deep=deep, skip=[folder / "library"])
            self.assertEqual(sorted(x["path"].name for x in files), listed)
            reasons = {Path(path).name: why for path, why in excluded}
            self.assertEqual(reasons["film.mp4.crdownload"], "téléchargement incomplet")
            self.assertEqual(reasons[".secret"], "fichier caché ou système")
            self.assertIn("bibliothèque", reasons["library"])
        self.assertEqual(reasons["code"], "projet, laissé entier")
        self.assertEqual(reasons["node_modules"], "dossier technique")

    def test_cancelling_the_listing(self):
        folder = self.downloads("a.txt", "b.txt")
        with self.assertRaises(duplicates.Cancelled):
            cleanup.collect(folder, step=lambda *_: False)

    def test_the_plan_refuses_overwrites_name_clashes_and_trashing_copies(self):
        folder = self.downloads("a.txt", "sub/a.txt", "taken.txt", "copy1.bin", "copy2.bin")
        touch(folder / "copy2.bin", "copy1.bin")
        touch(self.base / "dest" / "taken.txt")
        items, _ = self.review(folder, 40, deep=True)
        move = {"action": "move", "destination": {"folder": self.base / "dest"}}
        actions = {x["key"]: move for x in items if x["path"].suffix == ".txt"}
        actions.update({x["key"]: {"action": "trash"} for x in items if x["path"].suffix == ".bin"})
        problems = sorted(str(x[3]) for x in cleanup.plan(items, actions))
        self.assertEqual(len([x for x in problems if "copies" in x]), 2)
        self.assertEqual(len([x for x in problems if "existe déjà" in x]), 1)
        self.assertEqual(len([x for x in problems if "prend déjà" in x]), 1)
        self.assertEqual(problems.count("None"), 1)

    def test_moving_to_another_drive_copies_then_removes_and_never_overwrites(self):
        source, target = self.base / "from.txt", self.base / "to.txt"
        touch(source, "content")
        other_drive = OSError(errno.EXDEV, "other drive")
        with mock.patch.object(groups.os, "rename", side_effect=other_drive):
            touch(target, "mine")
            with self.assertRaises(FileExistsError):
                groups.relocate(source, target)
            self.assertEqual((source.read_text(), target.read_text()), ("content", "mine"))
            target.unlink()
            with mock.patch.object(groups.os, "remove", side_effect=[PermissionError("locked"), None]) as remove:
                with self.assertRaises(PermissionError):
                    groups.relocate(source, target)
            self.assertEqual(remove.call_args_list[-1].args, (target,))  # the copy, not the original
            target.unlink()
            groups.relocate(source, target)
        self.assertFalse(source.exists())
        self.assertEqual(target.read_text(), "content")


class DialogTests(Settings):
    def setUp(self):
        super().setUp()
        self.folder = self.base / "Downloads"  # outside the configured library
        touch(self.folder / "primaire 3 lecture.txt", "story")
        touch(self.folder / "setup.exe", "installer")
        touch(self.folder / "again.txt", "same content")
        root = self.base / "root"
        self.lib = root / "bibliothèque"
        touch(self.lib / "kept.txt", "same content")
        touch(root / "index.json", "{}")
        self.old = (self.folder / "primaire 3 lecture.txt").as_posix()
        touch(root / "modifications.json", json.dumps({self.old: {"notes": "keep me"}}))
        self.window = app.Library(root)
        self.addCleanup(dispose, self.window)
        self.window.favs = {self.old}
        for name in ("information", "warning"):
            patcher = mock.patch.object(cleanup_dialog.QMessageBox, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        real = cleanup.collect
        patcher = mock.patch.object(cleanup, "collect", lambda *a, **k: real(*a, today=later(40), **k))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dialog = cleanup_dialog.Review(self.window, str(self.folder), self.window)
        self.addCleanup(self.dialog.deleteLater)
        self.assertTrue(self.dialog.load(str(self.folder)))

    def snapshot(self):
        return {p.relative_to(self.base).as_posix(): p.read_bytes()
                for top in (self.folder, self.lib) for p in top.rglob("*") if p.is_file()}

    def press(self, name):
        self.dialog.findChild(QPushButton, name).click()

    def test_nothing_is_preselected_and_cancelling_the_preview_changes_nothing(self):
        before = self.snapshot()
        self.assertEqual(self.dialog.actions, {})
        self.assertFalse(self.dialog.apply_button.isEnabled())
        self.dialog.tree.selectAll()
        self.press("suggest")
        self.assertEqual(len(self.dialog.actions), 2)  # not the file with a copy
        shown = []

        def cancel(dialog):
            tree = dialog.findChild(QTreeWidget, "preview")
            shown.extend(tree.topLevelItem(n).text(0) for n in range(tree.topLevelItemCount()))
            return QDialog.Rejected
        with mock.patch.object(QDialog, "exec", cancel), mock.patch.object(self.window, "trash") as trash:
            self.press("preview_actions")
        self.assertEqual(len(shown), 2)
        trash.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_a_confirmed_batch_moves_and_trashes_and_information_follows(self):
        self.dialog.tree.selectAll()
        self.press("suggest")
        with mock.patch.object(cleanup_dialog, "confirm", return_value=True), \
                mock.patch.object(self.window, "trash") as trash:
            self.press("preview_actions")
        trash.assert_called_once_with([self.folder / "setup.exe"], self.dialog, ask=False)
        moved = list(self.lib.rglob("primaire 3 lecture.txt"))
        self.assertEqual(len(moved), 1)
        key = moved[0].relative_to(self.lib).as_posix()
        self.assertIn(key, self.window.favs)
        edits = json.loads((self.window.root / "modifications.json").read_text(encoding="utf-8"))
        self.assertEqual(edits[key]["notes"], "keep me")
        self.assertTrue((self.folder / "again.txt").exists())

    def test_a_file_changed_after_the_analysis_is_left_alone(self):
        self.dialog.tree.selectAll()
        self.press("suggest")
        touch(self.folder / "setup.exe", "a newer installer")
        planned = cleanup.plan(self.dialog.items, self.dialog.actions)
        with mock.patch.object(self.window, "trash") as trash:
            count, failed = cleanup_dialog.execute(self.window, planned, self.dialog)
        trash.assert_not_called()
        self.assertEqual(count, 1)
        self.assertIn("a changé", failed[0])

    def test_cancelling_the_moves_stops_everything(self):
        self.dialog.tree.selectAll()
        self.press("suggest")
        before = self.snapshot()
        planned = cleanup.plan(self.dialog.items, self.dialog.actions)
        with mock.patch.object(self.window, "with_progress", return_value=None), \
                mock.patch.object(self.window, "trash") as trash:
            count, failed = cleanup_dialog.execute(self.window, planned, self.dialog)
        trash.assert_not_called()
        self.assertEqual((count, self.snapshot()), (0, before))
        self.assertIn("Annulé", failed[0])

    def test_copies_go_through_the_duplicate_review(self):
        seen = []

        def look(dialog):
            tree = dialog.findChildren(QTreeWidget)[0]
            head = tree.topLevelItem(0)
            seen.append(sorted(Path(head.child(n).text(0)).name for n in range(head.childCount())))
            self.assertTrue(dialog.findChild(QPushButton, "near").isHidden())
        self.dialog.tree.selectAll()
        self.press("suggest")
        with mock.patch.object(QDialog, "exec", look):
            self.press("duplicates")
        self.assertEqual(len(self.dialog.actions), 2)  # still chosen afterwards
        self.assertEqual(seen, [["again.txt", "kept.txt"]])

    def test_cancelling_the_analysis_and_refusing_the_library(self):
        items = list(self.dialog.items)
        with mock.patch.object(duplicates, "exact", side_effect=duplicates.Cancelled):
            self.assertFalse(self.dialog.load(str(self.folder)))
        self.assertEqual(self.dialog.items, items)
        for folder in (self.lib, self.window.root, self.base / "nowhere"):
            self.assertFalse(self.dialog.load(str(folder)), folder)

    def test_the_current_file_shows_why_in_full(self):
        head = self.dialog.tree.topLevelItem(0)
        row = next(head.child(n) for n in range(head.childCount()) if head.child(n).text(0) == "again.txt")
        self.dialog.tree.setCurrentItem(row)
        text = self.dialog.findChild(app.QLabel, "detail").text()
        self.assertIn("kept.txt", text)
        self.assertIn("40 jours", text)

    def test_regrouping_keeps_the_chosen_actions(self):
        self.dialog.tree.selectAll()
        self.press("suggest")
        for index in range(self.dialog.by.count()):
            self.dialog.by.setCurrentIndex(index)
        self.assertEqual(len(self.dialog.actions), 2)


if __name__ == "__main__":
    unittest.main()
