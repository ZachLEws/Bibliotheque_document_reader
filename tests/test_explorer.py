# Path from repository root: tests/test_explorer.py
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from bureau import app, explorer, fileops, navigation, route_dialogs, transfer, workspaces
from bureau.fileops import COPY, MOVE
from dispose import dispose


def touch(path, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def answer(choice):
    return lambda source, target, allowed: choice


class NavigationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(os.path.realpath(temp.name)) / "Été 日本"
        self.folder.mkdir()

    def test_back_forward_and_up(self):
        history = navigation.History(self.folder / "a")
        self.assertTrue(history.go(self.folder / "b"))
        self.assertFalse(history.go(self.folder / "b"))
        self.assertTrue(history.back())
        self.assertEqual(history.path, str(self.folder / "a"))
        self.assertTrue(history.forward())
        history.back()
        history.go(self.folder / "c")  # what was ahead is dropped
        self.assertFalse(history.forward())
        self.assertTrue(history.up())
        self.assertEqual(history.path, str(self.folder))
        self.assertEqual(navigation.History.restore(history.state()).state(), history.state())

    def test_the_top_of_a_drive_has_no_parent(self):
        top = Path(self.folder.anchor)
        self.assertIsNone(navigation.parent(top))
        self.assertFalse(navigation.History(top).up())
        self.assertEqual(navigation.crumbs(top), [(str(top), str(top))])
        self.assertEqual(navigation.crumbs(self.folder)[-1], ("Été 日本", str(self.folder)))

    def test_typed_paths(self):
        touch(self.folder / "é.txt")
        folder, select, problem = navigation.validate(f'  "{self.folder}" ')
        self.assertEqual((folder, select, problem), (str(self.folder), None, None))
        self.assertEqual(navigation.validate(str(self.folder / "é.txt"))[:2], (str(self.folder), "é.txt"))
        for text in ("", "relative/path", str(self.folder / "none"), "a\0b"):
            self.assertIsNotNone(navigation.validate(text)[2], text)
        with mock.patch.object(navigation.os, "scandir", side_effect=PermissionError(13, "denied")):
            self.assertIn("denied", navigation.validate(str(self.folder))[2])

    def test_nearest_available_folder(self):
        self.assertEqual(navigation.nearest(str(self.folder / "gone" / "deeper")), str(self.folder))


class Base(unittest.TestCase):
    """The real window, with settings and cache in a temporary place."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        folder = Path(os.path.realpath(temp.name))
        self.root, self.outside = folder / "root", folder / "dehors"
        self.lib = self.root / "bibliothèque"
        self.lib.mkdir(parents=True)
        self.outside.mkdir()
        (self.root / "index.json").write_text(json.dumps(
            {"x": {"fichiers": ["lesson.txt"], "niveaux": ["primaire_1"], "matieres": ["français"]}}), encoding="utf-8")
        (self.root / "modifications.json").write_text(json.dumps({"lesson.txt": {"tags": ["keep"]}}), encoding="utf-8")
        (self.root / "suivi.json").write_text(json.dumps({"lesson.txt": {"note": "n"}}), encoding="utf-8")
        touch(self.lib / "lesson.txt", "lesson")
        touch(self.lib / "other.txt", "other")

        def store(name):
            return QSettings(str(folder / f"{name}.ini"), QSettings.IniFormat)
        self.trashed, self.warnings = [], []

        def trash(library, path):
            self.trashed.append((path.name, path.read_text(encoding="utf-8")))
            path.unlink()
        for target, name, value in (
                (workspaces, "store_for", lambda *_: store("bureau")), (workspaces, "registry", lambda: store("spaces")),
                (app, "cache_path", lambda root: folder / "cache"), (route_dialogs, "store", lambda: store("apps")),
                (transfer, "trash", trash), (transfer, "confirm", lambda parent, plan: True),
                (transfer, "report", lambda parent, result, mode: None),
                (QMessageBox, "warning", lambda *args: self.warnings.append(args[2])),
                (QMessageBox, "information", lambda *args: None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.open()

    def open(self):
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        return self.window

    def transfer(self, sources, folder, mode, choice=None):
        return transfer.transfer(self.window, sources, folder, mode, decide=answer(choice))

    def saved(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def remember(self, key):
        window = self.window
        window.favs, window.recent = {key}, [key]
        window.lists = {"ma liste": [key]}
        window.planner = {"2026-W53": {"Lundi": [key]}}
        window.save_state()

    def assert_known_as(self, key):
        window = self.window
        self.assertEqual(window.favs, {key})
        self.assertEqual(window.lists, {"ma liste": [key]})
        self.assertEqual(window.planner["2026-W53"]["Lundi"], [key])
        self.assertEqual(list(self.saved("modifications.json")), [key])
        self.assertEqual(list(self.saved("suivi.json")), [key])
        self.assertEqual(self.saved("index.json")["x"]["fichiers"], [key])
        self.assertFalse((self.root / transfer.JOURNAL).exists())


class MetadataTests(Base):
    def test_move_within_the_library(self):
        self.remember("lesson.txt")
        (self.lib / "groupe").mkdir()
        self.window.db.execute("INSERT INTO files(name, mtime) VALUES ('lesson.txt', 1)")
        self.transfer([self.lib / "lesson.txt"], self.lib / "groupe", MOVE)
        self.assert_known_as("groupe/lesson.txt")
        self.assertIn("groupe/lesson.txt", self.window.number)
        self.assertEqual(self.window.docs[self.window.number["groupe/lesson.txt"]]["tags"], ["keep"])
        names = [r[0] for r in self.window.db.execute("SELECT name FROM files")]
        self.assertNotIn("lesson.txt", names)

    def test_move_out_of_the_library_and_back(self):
        self.remember("lesson.txt")
        self.transfer([self.lib / "lesson.txt"], self.outside, MOVE)
        self.assert_known_as((self.outside / "lesson.txt").as_posix())
        self.assertNotIn("lesson.txt", self.window.number)
        self.transfer([self.outside / "lesson.txt"], self.lib, MOVE)
        self.assert_known_as("lesson.txt")

    def test_moving_a_folder_takes_its_files_information(self):
        self.remember("lesson.txt")
        (self.lib / "a").mkdir()
        self.transfer([self.lib / "lesson.txt"], self.lib / "a", MOVE)
        (self.lib / "b").mkdir()
        self.transfer([self.lib / "a"], self.lib / "b", MOVE)
        self.assert_known_as("b/a/lesson.txt")

    def test_copy_changes_no_information(self):
        self.remember("lesson.txt")
        self.transfer([self.lib / "lesson.txt"], self.outside, COPY)
        self.assert_known_as("lesson.txt")
        self.assertTrue((self.lib / "lesson.txt").is_file())

    def test_replacing_by_a_move_brings_the_information_of_the_file_moved(self):
        self.remember("lesson.txt")
        data = self.saved("modifications.json")
        data["sub/lesson.txt"] = {"tags": ["replaced"]}
        (self.root / "modifications.json").write_text(json.dumps(data), encoding="utf-8")
        touch(self.lib / "sub" / "lesson.txt", "older")
        self.window.scan()
        self.transfer([self.lib / "lesson.txt"], self.lib / "sub", MOVE, fileops.REPLACE)
        self.assertEqual(self.trashed, [("lesson.txt", "older")])
        self.assertEqual(self.saved("modifications.json"), {"sub/lesson.txt": {"tags": ["keep"]}})
        self.assertTrue(list(self.root.glob("modifications.backup-*.json")))
        self.assertEqual(self.window.lists, {"ma liste": ["sub/lesson.txt"]})

    def test_refusals(self):
        touch(self.outside / "program.exe")
        self.transfer([self.outside / "program.exe"], self.lib, COPY)
        self.assertFalse((self.lib / "program.exe").exists())
        for source in (self.root / "index.json", self.lib):
            self.assertEqual(self.transfer([source], self.outside, MOVE).moved, [])
        self.assertIsNone(self.transfer([self.lib / "other.txt"], self.root, COPY))
        other = self.outside / "autre espace"
        touch(other / "theirs.txt")
        with mock.patch.object(workspaces, "other_roots", return_value=[str(other)]):
            result = self.transfer([other / "theirs.txt"], self.lib, MOVE)
            self.assertIn("autre espace", result.skipped[0][1])
            self.transfer([other / "theirs.txt"], self.lib, COPY)
        self.assertTrue((other / "theirs.txt").is_file() and (self.lib / "theirs.txt").is_file())

    def test_nothing_moves_when_the_information_cannot_be_read(self):
        (self.root / "suivi.json").write_text("{broken", encoding="utf-8")
        self.assertIsNone(self.transfer([self.lib / "lesson.txt"], self.outside, MOVE))
        self.assertTrue((self.lib / "lesson.txt").is_file())

    def test_an_interrupted_move_is_finished_at_the_next_start(self):
        self.remember("lesson.txt")
        self.window.close()
        journal = fileops.Journal(self.root / transfer.JOURNAL)
        journal.moving(self.lib / "lesson.txt", self.outside / "lesson.txt", False)
        journal.moving(self.lib / "other.txt", self.outside / "other.txt", False)  # never happened
        temp = self.outside / f".abc{fileops.PARTIAL}"
        journal.writing(temp)
        touch(temp)
        shutil.move(self.lib / "lesson.txt", self.outside / "lesson.txt")
        self.open()
        self.qt.processEvents()
        self.assert_known_as((self.outside / "lesson.txt").as_posix())
        self.assertFalse(temp.exists())

    def test_a_cancelled_question_starts_nothing(self):
        touch(self.outside / "other.txt", "theirs")
        self.assertIsNone(self.transfer([self.outside / "other.txt"], self.lib, MOVE, None))
        self.assertEqual((self.lib / "other.txt").read_text(encoding="utf-8"), "other")


class DialogTests(Base):
    """The questions themselves, answered by clicking their buttons."""
    def click(self, text, every=False):
        def run(box):
            if every:
                box.checkBox().setChecked(True)
            next(b for b in box.buttons() if b.text().replace("&", "") == text).click()
            return 0
        return mock.patch.object(QMessageBox, "exec", run)

    def test_the_conflict_question(self):
        allowed = fileops.REPLACE, fileops.RENAME, fileops.SKIP
        paths = self.lib / "other.txt", self.lib / "lesson.txt"
        for text, choice in (("Remplacer", fileops.REPLACE), ("Garder les deux", fileops.RENAME),
                             ("Ignorer", fileops.SKIP), ("Annuler", None)):
            with self.click(text):
                self.assertEqual(transfer.Conflicts(self.window)(*paths, allowed), choice)

    def test_an_answer_kept_for_the_next_conflicts(self):
        ask = transfer.Conflicts(self.window)
        paths = self.lib / "other.txt", self.lib / "lesson.txt"
        with self.click("Remplacer", every=True):
            ask(*paths, (fileops.REPLACE, fileops.RENAME, fileops.SKIP))
        with mock.patch.object(QMessageBox, "exec", side_effect=AssertionError("asked again")):
            self.assertEqual(ask(*paths, (fileops.REPLACE, fileops.RENAME, fileops.SKIP)), fileops.REPLACE)
        with self.click("Ignorer"):  # it does not answer a question where it is not offered
            self.assertEqual(ask(*paths, (fileops.RENAME, fileops.SKIP)), fileops.SKIP)


class ProgressTests(Base):
    def test_cancel_keeps_what_moved_and_its_information(self):
        self.remember("lesson.txt")
        real = fileops.execute

        def cancelling(plan, discard, progress, journal):
            calls = []
            return real(plan, discard, lambda *x: calls.append(x) or len(calls) > 1, journal)
        with mock.patch.object(fileops, "execute", cancelling):
            result = self.transfer([self.lib / "lesson.txt", self.lib / "other.txt"], self.outside, MOVE)
        self.assertTrue(result.cancelled)
        self.assertTrue((self.lib / "other.txt").is_file())
        self.assert_known_as((self.outside / "lesson.txt").as_posix())
        self.assertFalse(self.window.transferring)

    def test_one_transfer_at_a_time_and_no_closing_during_it(self):
        self.window.show()
        self.window.transferring = True
        self.assertIsNone(self.transfer([self.lib / "other.txt"], self.outside, COPY))
        self.assertFalse(self.window.close())
        self.window.transferring = False


class ClipboardTests(Base):
    def test_copy_and_cut_are_understood_both_ways(self):
        for cut in (False, True):
            transfer.to_clipboard([self.lib / "lesson.txt"], cut)
            self.assertEqual(transfer.from_clipboard(), ([self.lib / "lesson.txt"], cut))

    def test_files_from_another_application(self):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.lib / "lesson.txt"))])
        self.assertFalse(transfer.was_cut(data))
        data.setData(transfer.GNOME, b"cut\nfile:///x")
        self.assertTrue(transfer.was_cut(data))

    def test_cut_then_paste_moves_and_empties_the_clipboard(self):
        transfer.to_clipboard([self.lib / "other.txt"], cut=True)
        transfer.paste(self.window, self.outside)
        self.assertTrue((self.outside / "other.txt").is_file())
        self.assertFalse((self.lib / "other.txt").exists())
        self.assertEqual(transfer.from_clipboard()[0], [])

    def test_the_grid_copies_its_selection_and_pastes_into_a_group(self):
        self.window.copy_files([self.window.number["other.txt"]])
        self.assertEqual(transfer.from_clipboard(), ([self.lib / "other.txt"], False))
        (self.lib / "groupe").mkdir()
        self.window.scan()
        level = next(level for level, folder in self.window.level_folders.items() if folder == "groupe")
        self.window.paste_files(level)
        self.assertTrue((self.lib / "groupe" / "other.txt").is_file())
        self.assertTrue((self.lib / "other.txt").is_file())


class CutAndGroupDropTests(Base):
    def test_cut_is_shown_until_escape_copy_or_paste(self):
        place = transfer.place(self.lib / "other.txt")
        for give_up in (self.window.escape, lambda: transfer.to_clipboard([self.lib / "lesson.txt"]),
                        lambda: transfer.paste(self.window, self.outside)):
            transfer.to_clipboard([self.lib / "other.txt"], cut=True)
            self.assertEqual(self.window.cut, {place})
            give_up()
            self.assertEqual(self.window.cut, set())

    def test_a_cancelled_paste_gives_up_the_cut(self):
        transfer.to_clipboard([self.lib / "other.txt"], cut=True)
        with mock.patch.object(transfer, "confirm", lambda parent, plan: False):
            transfer.paste(self.window, self.outside)
        self.assertEqual(self.window.cut, set())
        self.assertTrue((self.lib / "other.txt").is_file())

    def test_escape_clears_the_search_when_nothing_is_cut(self):
        QApplication.clipboard().clear()
        self.window.search.setText("abc")
        self.window.escape()
        self.assertEqual(self.window.search.text(), "")

    def test_dropping_grid_files_on_a_group(self):
        (self.lib / "groupe").mkdir()
        self.window.scan()
        level = next(level for level, folder in self.window.level_folders.items() if folder == "groupe")
        with mock.patch.object(transfer, "ask_mode", return_value=None):
            self.window.drop_on_group([self.lib / "other.txt"], level, Qt.NoModifier, QPoint())
        self.assertTrue((self.lib / "other.txt").is_file())
        with mock.patch.object(transfer, "ask_mode", return_value=MOVE):
            self.window.drop_on_group([self.lib / "other.txt"], level, Qt.NoModifier, QPoint())
        self.assertTrue((self.lib / "groupe" / "other.txt").is_file())
        self.assertFalse((self.lib / "other.txt").exists())


class ExplorerTests(Base):
    def setUp(self):
        super().setUp()
        touch(self.outside / "sous dossier é" / "deep.txt")
        touch(self.outside / "note.txt", "note")
        self.explorer = self.window.browse(self.outside)
        self.pane = self.explorer.active

    def names(self, pane=None):
        files = (pane or self.pane).files
        return [files.topLevelItem(n).text(0) for n in range(files.topLevelItemCount())
                if not files.topLevelItem(n).isHidden()]

    def drop(self, pane, paths, point, modifiers=Qt.ControlModifier):
        data = transfer.mime_for(paths)
        event = QDropEvent(QPointF(point), Qt.CopyAction | Qt.MoveAction, data, Qt.LeftButton, modifiers)
        pane.files.dropEvent(event)
        self.qt.processEvents()
        return event

    def test_listing_and_browsing_do_not_index(self):
        self.assertEqual(self.names(), ["sous dossier é", "note.txt"])
        self.assertNotIn(str(self.outside), self.window.roots)
        self.assertIn("ni ajouté", self.pane.scope.text())
        self.assertFalse(self.pane.add_scope.isHidden())
        self.assertFalse(any("note" in key for key in self.window.number))

    def test_adding_to_the_analysis_is_asked(self):
        with mock.patch.object(explorer.ScopeDialog, "exec", return_value=QDialog.Rejected):
            self.explorer.add_to_scope(str(self.outside))
        self.assertNotEqual(app.CFG["scope"], "custom")
        with mock.patch.object(explorer.ScopeDialog, "exec", return_value=QDialog.Accepted), \
                mock.patch.dict(app.CFG, {"scope": "library", "folders": []}):
            self.explorer.add_to_scope(str(self.outside))
            self.assertEqual((app.CFG["scope"], app.CFG["folders"]), ("custom", [str(self.outside)]))
            self.assertIn(str(self.outside), self.window.roots)

    def test_each_tab_keeps_its_path_selection_and_history(self):
        self.pane.select(["note.txt"])
        first = self.pane.tab
        self.pane.new_tab(str(self.lib))
        self.assertEqual(self.pane.path, str(self.lib))
        self.pane.step_tab(-1)
        self.assertIs(self.pane.tab, first)
        self.assertEqual(self.pane.files.paths(), [str(self.outside / "note.txt")])
        self.pane.navigate(str(self.outside / "sous dossier é"))
        self.pane.back()
        self.assertEqual(self.pane.path, str(self.outside))
        self.pane.forward()
        self.assertEqual(self.names(), ["deep.txt"])
        self.pane.up()
        self.assertEqual(self.pane.files.paths(), [str(self.outside / "sous dossier é")])

    def test_closing_and_reopening_a_tab(self):
        self.pane.new_tab(str(self.lib))
        self.pane.navigate(str(self.outside))
        state = self.pane.tab.state()
        self.pane.close_tab(self.pane.bar.currentIndex())
        self.assertEqual(self.pane.bar.count(), 1)
        self.pane.close_tab(0)  # the last one stays
        self.assertEqual(self.pane.bar.count(), 1)
        self.pane.reopen_tab()
        self.assertEqual(self.pane.tab.state(), state)

    def test_state_is_kept_when_the_window_is_reopened(self):
        self.pane.new_tab(str(self.lib))
        self.explorer.two.setChecked(True)
        self.explorer.panes[1].navigate(str(self.outside / "sous dossier é"))
        self.explorer.toggle_pin(str(self.outside))
        self.explorer.save()
        again = explorer.Explorer(self.window)
        self.addCleanup(again.deleteLater)
        self.assertTrue(again.two.isChecked())
        self.assertEqual([t.history.path for t in again.panes[0].tabs], [str(self.outside), str(self.lib)])
        self.assertEqual(again.panes[0].bar.currentIndex(), 1)
        self.assertEqual(again.panes[1].path, str(self.outside / "sous dossier é"))
        self.assertEqual(again.pins, [str(self.outside)])

    def test_a_folder_that_disappears_stays_until_you_leave(self):
        gone = self.outside / "sous dossier é"
        self.pane.navigate(str(gone))
        shutil.rmtree(gone)
        self.explorer.check()
        self.assertTrue(self.pane.broken)
        self.assertEqual(self.pane.path, str(gone))
        self.assertEqual(self.pane.body.currentIndex(), 1)
        self.pane.go_nearest()
        self.assertEqual(self.pane.path, str(self.outside))
        self.pane.back()
        self.assertTrue(self.pane.broken)
        gone.mkdir()
        self.explorer.check()
        self.assertFalse(self.pane.broken)

    def test_an_inaccessible_folder_is_said_so(self):
        with mock.patch.object(explorer, "read_folder", side_effect=PermissionError(13, "Accès refusé")):
            self.pane.reload()
        self.assertTrue(self.pane.broken)
        self.assertIn("Accès refusé", self.pane.problem_text.text())

    def test_filter_and_hidden_files(self):
        touch(self.outside / ".secret")
        self.pane.reload()
        self.assertNotIn(".secret", self.names())
        self.explorer.hidden.setChecked(True)
        self.assertIn(".secret", self.names())
        self.pane.filter.setText("NOTE")
        self.assertEqual(self.names(), ["note.txt"])

    def test_copy_and_move_between_panes_with_a_conflict(self):
        other = self.explorer.other(self.pane)
        other.navigate(str(self.lib))
        touch(self.lib / "note.txt", "already")
        self.pane.select(["note.txt"])
        with mock.patch.object(transfer, "Conflicts", lambda parent: answer(fileops.RENAME)):
            self.explorer.to_other(self.pane, COPY)
            self.assertEqual((self.lib / "note (2).txt").read_text(encoding="utf-8"), "note")
            self.pane.select(["note.txt"])
            self.explorer.to_other(self.pane, MOVE)
        self.assertEqual((self.lib / "note.txt").read_text(encoding="utf-8"), "already")
        self.assertFalse((self.outside / "note.txt").exists())
        self.assertNotIn("note.txt", self.names())
        self.assertIn("note (3).txt", self.names(other))

    def test_dropping_from_another_application(self):
        external = self.outside.parent / "externe"
        touch(external / "drop.txt", "dropped")
        event = self.drop(self.pane, [external / "drop.txt"], QPoint(5, 500))
        self.assertEqual(event.dropAction(), Qt.CopyAction)  # the other application deletes nothing
        self.assertTrue((external / "drop.txt").is_file() and (self.outside / "drop.txt").is_file())
        with mock.patch.object(transfer, "ask_mode", return_value=None):  # « Annuler »
            touch(external / "no.txt")
            self.drop(self.pane, [external / "no.txt"], QPoint(5, 500), Qt.NoModifier)
        self.assertFalse((self.outside / "no.txt").exists())
        with mock.patch.object(transfer, "ask_mode", return_value=MOVE):
            self.drop(self.pane, [external / "no.txt"], QPoint(5, 500), Qt.NoModifier)
        self.assertTrue((self.outside / "no.txt").is_file())
        self.assertFalse((external / "no.txt").exists())

    def test_dropping_onto_a_folder_row(self):
        item = self.pane.files.topLevelItem(0)
        self.explorer.resize(1100, 700)
        self.qt.processEvents()
        point = self.pane.files.visualItemRect(item).center()
        self.drop(self.pane, [self.outside / "note.txt"], point, Qt.ShiftModifier)
        self.assertTrue((self.outside / "sous dossier é" / "note.txt").is_file())
        self.assertFalse((self.outside / "note.txt").exists())

    def test_preview_of_a_file_outside_the_library(self):
        window = self.explorer.preview(str(self.outside / "note.txt"))
        self.assertIn("note.txt", window.windowTitle())
        window.close()

    def test_a_program_is_shown_not_started(self):
        touch(self.outside / "setup.exe")
        with mock.patch.object(explorer.reveal, "show") as shown, mock.patch.object(app.Library, "open_with_system") as run:
            self.explorer.open_file(str(self.outside / "setup.exe"))
        self.assertTrue(shown.called)
        self.assertFalse(run.called)

    def test_dropping_on_the_path_bar_and_a_pinned_folder(self):
        self.explorer.toggle_pin(str(self.lib))
        self.qt.processEvents()
        crumb = next(b for b in self.pane.findChildren(explorer.Crumb) if b.path == str(self.outside.parent))
        places = self.explorer.places
        pinned = places.item(places.count() - 1)
        for widget, point, name, folder in (
                (crumb, QPoint(3, 3), "note.txt", self.outside.parent),
                (places, places.visualItemRect(pinned).center(), "sous dossier é", self.lib)):
            data = transfer.mime_for([self.outside / name])  # the event does not keep it alive
            event = QDropEvent(QPointF(point), Qt.CopyAction, data, Qt.LeftButton, Qt.ControlModifier)
            widget.dropEvent(event)
            self.qt.processEvents()
            self.assertTrue((folder / name).exists(), name)

    def test_show_in_library(self):
        self.explorer.show_in_library(str(self.lib / "other.txt"))
        index = self.window.view.currentIndex()
        self.assertEqual(self.window.pair(index)[1], "other.txt")

    def test_closing_the_library_closes_the_explorer(self):
        shown = self.explorer
        self.window.close()
        self.assertFalse(shown.isVisible())


if __name__ == "__main__":
    unittest.main()
