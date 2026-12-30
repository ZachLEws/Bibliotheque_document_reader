# Path from repository root: tests/test_home.py
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from bureau import app, indexing, sources, workspaces
from dispose import dispose
from bureau.config import FOLDERS, label
from bureau.constants import HEADER, LEVELS


class HomeTests(Settings):
    """The "Utilisateur" workspace over a temporary home folder."""
    def setUp(self):
        super().setUp()
        self.addCleanup(FOLDERS.__setitem__, "literal", False)
        self.home = self.base / "home"
        self.data = self.home / "Documents" / "Bibliotheque-utilisateur"
        (self.data / "bibliothèque").mkdir(parents=True)
        (self.data / "index.json").write_text("{}", encoding="utf-8")
        touch(self.home / "My Games" / "chess_club" / "notes.txt")
        touch(self.home / "My Games" / "slot1.sav")
        (self.home / "Saved Games" / "empty").mkdir(parents=True)
        touch(self.home / "Epic Games" / "engine" / "huge.txt")
        touch(self.home / "AppData" / "secret.txt")
        patcher = mock.patch.object(app.Path, "home", lambda: self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        workspaces.save_spaces(["utilisateur"], {})
        workspaces.store_for().setValue("index_consent", "always")
        self.window = app.Library(self.data)
        self.addCleanup(dispose, self.window)
        self.wait()

    def wait(self):
        until = time.monotonic() + 10
        while self.window.home_scan and time.monotonic() < until:
            self.window.home_scan.thread.join(0.1)
            self.window.poll_home()

    def keys(self):
        return sorted(d["key"] for d in self.window.docs)

    def answer(self, value=QMessageBox.Yes):
        for name in ("question", "warning"):
            patcher = mock.patch.object(app.QMessageBox, name, return_value=value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_every_folder_is_a_group_under_its_real_name(self):
        self.assertEqual(self.keys(), ["My Games/chess_club/notes.txt", "My Games/slot1.sav"])
        for level in ("My Games", "My Games › chess_club", "Saved Games › empty", "Epic Games"):
            self.assertIn(level, LEVELS)
        self.assertNotIn("Epic Games › engine", LEVELS)
        self.assertEqual(label("My Games › chess_club"), "My Games › chess_club")
        model = self.window.view.model()
        shown = [model.index(r, 0).data(HEADER) for r in range(model.rowCount())]
        self.assertIn("Saved Games", shown)  # although nothing is in it
        self.assertNotIn("AppData", shown)

    def test_renaming_a_file_and_a_group_renames_them_on_disk(self):
        self.answer()
        window = self.window
        key = "My Games/chess_club/notes.txt"
        window.favs, window.lists = {key}, {"mine": [key]}
        (self.data / "modifications.json").write_text(json.dumps(
            {key: {"title": "old title", "tags": ["My Games/tag"], "niveaux": ["My Games › chess_club"]}}), encoding="utf-8")
        new = window.rename_entry(key, "rules")
        self.assertEqual(new, "My Games/chess_club/rules.txt")
        self.assertTrue((self.home / new).is_file())
        self.assertEqual((window.favs, window.lists), ({new}, {"mine": [new]}))

        window.opened = {"My Games"}
        self.assertTrue(window.rename_group("My Games", "Jeux de société"))
        moved = "Jeux de société/chess_club/rules.txt"
        self.assertTrue((self.home / moved).is_file())
        self.assertFalse((self.home / "My Games").exists())
        self.assertEqual((window.favs, window.lists), ({moved}, {"mine": [moved]}))
        self.assertIn("Jeux de société › chess_club", LEVELS)
        self.assertIn("Jeux de société", window.opened)
        self.assertEqual(window.docs[window.number[moved]]["title"], "rules")
        saved = json.loads((self.data / "modifications.json").read_text(encoding="utf-8"))
        self.assertEqual(saved[moved], {"tags": ["My Games/tag"], "niveaux": ["Jeux de société › chess_club"]})
        window.start_home_scan()
        self.wait()
        self.assertIn(moved, self.keys())

    def test_text_files_are_searchable_and_hovering_shows_the_whole_path(self):
        until = time.monotonic() + 30
        while self.window.jobs and time.monotonic() < until:
            time.sleep(0.05)
            self.window.collect()
        self.window.search.setText("page:x")  # words in the text of files only
        self.window.refresh()
        self.assertEqual([self.window.docs[i]["key"] for i in self.window.shown_ids], ["My Games/chess_club/notes.txt"])
        self.window.search.setText("")
        self.window.opened = {"My Games"}
        self.window.refresh()
        model = self.window.view.model()
        tips = [model.index(r, 0).data(Qt.ToolTipRole) or "" for r in range(model.rowCount())]
        self.assertTrue(any(str(self.home / "My Games" / "slot1.sav") in tip for tip in tips))

    def test_the_user_folder_is_only_indexed_after_agreeing(self):
        window = self.window
        window.settings.setValue("index_consent", "")
        dispose(window)
        window = self.window = app.Library(self.data)
        self.addCleanup(dispose, window)
        with mock.patch.object(window, "ask_indexing"):
            self.wait()
        rows = lambda: window.db.execute("SELECT count(*) FROM files").fetchone()[0]
        window.stop_indexing()
        window.db.execute("DELETE FROM files")
        window.db.commit()
        window.scan()
        self.assertEqual((window.jobs, rows()), ({}, 0))
        self.assertEqual(window.index_estimate()[0], 1)

        def press(text):
            def run(box):
                box.pressed = next(b for b in box.buttons() if b.text() == text)
            return mock.patch.multiple(app.QMessageBox, exec=run, clickedButton=lambda box: box.pressed)
        with press("Pas maintenant"):
            window.ask_indexing()
        self.assertFalse(window.jobs)
        with press("Indexer"):
            window.ask_indexing()
        self.assertEqual(list(window.jobs), ["My Games/chess_club/notes.txt"])

        self.answer()
        with mock.patch.object(app.QMessageBox, "information"):
            window.delete_index()
        window.scan()
        self.assertEqual((window.jobs, rows(), window.indexing), ({}, 0, False))
        window.build_index()
        self.assertEqual(list(window.jobs), ["My Games/chess_club/notes.txt"])

    def test_searching_finds_files_inside_projects(self):
        project = self.home / "code" / "app"
        touch(project / "pyproject.toml")
        touch(project / "futur_prompt.md", "idea")
        touch(project / "vendor" / "lib_prompt.md")
        self.window.start_home_scan()
        self.wait()
        key, window = "code/app/futur_prompt.md", self.window
        self.assertIn(key, self.keys())
        self.assertNotIn("code/app/vendor/lib_prompt.md", self.keys())

        def shown():
            window.refresh()
            return [window.docs[i]["key"] for i in window.shown_ids]
        window.opened = set(LEVELS) | {"code › app"}
        self.assertNotIn(key, shown())  # only the project itself until you search
        window.search.setText("futur_prompt")
        self.assertEqual(shown(), [key])
        window.search.setText("")
        window.favs = {key}
        self.assertIn(key, shown())
        self.answer()
        self.assertTrue(window.rename_entry("code/app", "app2"))
        self.assertEqual(window.favs, {"code/app2/futur_prompt.md"})

    def test_windows_folders_and_our_own_data_keep_their_names(self):
        self.answer()
        for level in ("Saved Games", "Documents", "Documents › Bibliotheque-utilisateur"):
            if level in LEVELS:  # our data folder is not listed at all
                self.assertFalse(self.window.rename_group(level, "autre"), level)
        self.assertTrue((self.home / "Saved Games").is_dir())
        self.assertTrue(self.data.is_dir())
        self.assertNotIn("Documents › Bibliotheque-utilisateur", LEVELS)

    def test_nothing_is_renamed_without_confirmation_or_over_another_file(self):
        self.answer(QMessageBox.No)
        self.assertFalse(self.window.rename_group("My Games", "Other"))
        self.assertIsNone(self.window.rename_entry("My Games/slot1.sav", "a:b"))
        self.assertTrue((self.home / "My Games" / "slot1.sav").is_file())
        touch(self.home / "My Games" / "slot2.sav", "keep")
        self.assertIsNone(self.window.rename_entry("My Games/slot1.sav", "slot2"))
        self.assertEqual((self.home / "My Games" / "slot2.sav").read_text(encoding="utf-8"), "keep")


class TextTests(unittest.TestCase):
    def test_text_of_plain_and_office_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "old.txt").write_bytes("été".encode("cp1252"))
            (base / "data.json").write_bytes(b"\0\1\2")
            with zipfile.ZipFile(base / "a.docx", "w") as archive:
                archive.writestr("word/document.xml", "<w:p><w:t>frac</w:t><w:t>tions</w:t></w:p><w:p>R&amp;D</w:p>")
                archive.writestr("word/styles.xml", "<w:t>ignored</w:t>")
            self.assertEqual(indexing.file_text(base / "old.txt"), "été")
            self.assertEqual(indexing.file_text(base / "data.json"), "")
            self.assertEqual(indexing.file_text(base / "a.docx").split(), ["fractions", "R&D"])
            digest, pages, _ = indexing.text_job(base / "old.txt", None, False)
            self.assertEqual(pages, ["été"])
            self.assertEqual(indexing.text_job(base / "old.txt", digest, False)[1], "same")
        self.assertFalse(indexing.has_text("photo.png"))


class LibraryRenameTests(Settings):
    def test_renaming_a_group_renames_its_folder_in_the_other_workspaces_too(self):
        root = self.base / "library"
        touch(root / "bibliothèque" / "cours_du_mardi" / "notes.txt")
        (root / "index.json").write_text("{}", encoding="utf-8")
        workspaces.save_spaces(["enseignant"], {})
        window = app.Library(root)
        self.addCleanup(dispose, window)
        with mock.patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertTrue(window.rename_group("cours du mardi", "cours du jeudi"))
        self.assertTrue((root / "bibliothèque" / "cours_du_jeudi" / "notes.txt").is_file())
        self.assertIn("cours du jeudi", LEVELS)
        self.assertNotIn("cours du mardi", LEVELS)
        self.assertEqual(window.docs[0]["levels"], ["cours du jeudi"])


class ProjectTests(Settings):
    def test_a_project_window_is_temporary_and_leaves_the_real_settings_alone(self):
        self.addCleanup(FOLDERS.__setitem__, "literal", False)
        self.addCleanup(setattr, workspaces, "PROJECT", None)
        workspaces.save_spaces(["enseignant", "personnel"], {})
        workspaces.store_for().setValue("favs", "mine")
        library = self.base / "library"
        workspaces.store_for("personnel").setValue("root", str(library))
        project, data = self.base / "code", self.base / "temp"
        touch(project / "package.json", "{}")
        touch(project / "src" / "main.js")
        touch(project / "node_modules" / "dep.js")
        (data / "bibliothèque").mkdir(parents=True)
        (data / "index.json").write_text("{}", encoding="utf-8")
        workspaces.enter_project(project, data)
        window = app.open_window(data)
        self.addCleanup(window.db.close)
        self.addCleanup(dispose, window)
        window.home_scan.thread.join(10)
        window.poll_home()
        self.assertEqual(sorted(d["key"] for d in window.docs), ["package.json", "src/main.js"])
        self.assertIn("src", LEVELS)
        self.assertEqual(window.cache, data / "cache")
        self.assertIn(str(library), workspaces.other_roots())
        window.favs = {"src/main.js"}
        window.save_state()
        workspaces.PROJECT = None
        self.assertEqual(workspaces.store_for().value("favs"), "mine")
        self.assertEqual(list(workspaces.all_spaces()), ["enseignant", "personnel"])

    def test_opening_a_project_starts_one_window(self):
        folder = self.base / "code"
        folder.mkdir()
        window = mock.Mock(project_windows={})
        with mock.patch.object(app.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            app.Library.open_project(window, folder)
            app.Library.open_project(window, folder)  # the second half of a double click
        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0][-2:], ["--project", str(folder)])


class VsCodeTests(unittest.TestCase):
    def test_the_script_is_never_run_on_windows(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(sources.sys, "platform", "win32"), \
                mock.patch.dict(sources.os.environ, {"LOCALAPPDATA": folder, "ProgramFiles": "", "ProgramFiles(x86)": ""}), \
                mock.patch.object(sources.shutil, "which", return_value=None):
            self.assertIsNone(sources.vscode_command("x & calc"))
            program = Path(folder) / "Programs" / "Microsoft VS Code" / "Code.exe"
            touch(program)
            self.assertEqual(sources.vscode_command("x & calc"), [str(program), "x & calc"])


class SpaceTests(Settings):
    def test_the_user_workspace_is_added_once_to_an_existing_installation(self):
        workspaces.save_spaces(["enseignant"], {})
        workspaces.first_launch()
        self.assertTrue(workspaces.all_spaces()["utilisateur"]["on"])
        self.assertEqual(workspaces.current(), "enseignant")
        workspaces.save_spaces(["enseignant"], workspaces.all_spaces())
        workspaces.first_launch()
        self.assertFalse(workspaces.all_spaces()["utilisateur"]["on"])


if __name__ == "__main__":
    unittest.main()
