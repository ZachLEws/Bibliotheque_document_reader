# Path from repository root: tests/test_groups.py
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from bureau import app, groups, workspaces
from dispose import dispose
from bureau.constants import LEVELS


def touch(path, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class NameTests(unittest.TestCase):
    def test_group_and_folder_names(self):
        self.assertEqual(groups.folder_for("cours du mardi › lecture"), "cours_du_mardi/lecture")
        self.assertEqual(groups.folder_for("primaire_3"), "primaire_3")
        self.assertEqual(groups.folder_for("autres"), "")
        self.assertEqual(groups.level_for("cours_du_mardi/lecture", []), "cours du mardi › lecture")
        self.assertEqual(groups.level_for("Primaire_3", ["primaire_3"]), "primaire_3")

    def test_folders_the_scan_skips_are_refused(self):
        for name in ("build", "venv", "..", ".secret"):
            with self.assertRaises(ValueError):
                groups.folder_for(name)


class Settings(unittest.TestCase):
    """Settings and registry in a temporary folder."""
    def setUp(self):
        QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        real = QSettings

        def ini(_, name):
            return real(str(self.base / f"{name}.ini"), real.IniFormat)
        saved = list(LEVELS)
        self.addCleanup(LEVELS.__setitem__, slice(None), saved)
        for target, name, value in ((workspaces, "QSettings", ini), (app, "cache_path", lambda _: self.base / "cache"),
                                    (workspaces.getpass, "getuser", lambda: "gaman"),
                                    (app.sources, "user_folder", lambda: self.base / "home")):  # never the real one
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class UserTests(Settings):
    def test_first_user_keeps_the_existing_settings_and_others_are_separate(self):
        self.assertEqual(workspaces.users(), ["gaman"])
        workspaces.store_for().setValue("favs", "mine")
        self.assertEqual(Path(workspaces.store_for().fileName()).name, "bureau.ini")
        self.assertIsNone(workspaces.add_user("Marie"))
        self.assertEqual(workspaces.current_user(), "Marie")
        self.assertIsNone(workspaces.store_for().value("favs"))
        with mock.patch.object(workspaces.QStandardPaths, "writableLocation", return_value=str(self.base)):
            self.assertEqual(workspaces.other_library_root("enseignant").name, "Bibliotheque-Marie")

    def test_names_are_checked(self):
        for name in ("", "  ", "GAMAN", "admin"):
            self.assertIsNotNone(workspaces.add_user(name), name)
        self.assertIsNone(workspaces.add_user("../Léa"))
        self.assertEqual(workspaces.users(), ["gaman", "Léa"])


class MoveTests(Settings):
    def setUp(self):
        super().setUp()
        self.root = self.base / "root"
        self.lib = self.root / "bibliothèque"
        touch(self.lib / "avoir.txt")
        touch(self.lib / "cours_du_mardi" / "lecture" / "conte.txt")
        (self.lib / "vide").mkdir()
        self.write("index.json", {"x": {"fichiers": ["avoir.txt"], "niveaux": ["primaire_3"], "matieres": ["français"]}})
        self.write("modifications.json", {"avoir.txt": {"tags": ["garde"]}})
        self.write("signets.json", {"avoir.txt": []})
        self.write("archives.json", [])
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)

    def write(self, name, data):
        (self.root / name).write_text(json.dumps(data), encoding="utf-8")

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def doc(self, key):
        return self.window.docs[self.window.number[key]]

    def move(self, key, level, answer=QMessageBox.Yes):
        with mock.patch.object(app.QMessageBox, "question", return_value=answer), \
                mock.patch.object(app.QMessageBox, "warning") as warned:
            self.window.move_to_group([key], level)
        return warned

    def test_folders_are_groups(self):
        self.assertEqual(self.doc("cours_du_mardi/lecture/conte.txt")["levels"], ["cours du mardi › lecture"])
        self.assertIn("vide", LEVELS)

    def test_move_keeps_information(self):
        w = self.window
        w.favs, w.lists = {"avoir.txt"}, {"L": ["avoir.txt"]}
        w.planner = {"2026-12-28": {"0": ["avoir.txt"]}}
        self.move("avoir.txt", "cours du mardi")
        new = "cours_du_mardi/avoir.txt"
        self.assertTrue((self.lib / new).is_file())
        self.assertFalse((self.lib / "avoir.txt").exists())
        self.assertEqual((w.favs, w.lists, w.planner), ({new}, {"L": [new]}, {"2026-12-28": {"0": [new]}}))
        self.assertEqual(self.read("modifications.json"), {new: {"tags": ["garde"]}})
        self.assertEqual(self.read("signets.json"), {new: []})
        self.assertEqual(self.read("index.json")["x"]["fichiers"], [new])
        self.assertEqual(self.doc(new)["levels"], ["cours du mardi", "primaire_3"])
        self.assertEqual(self.doc(new)["tags"], ["garde"])

    def test_refusal_and_collision_change_nothing(self):
        self.move("avoir.txt", "cours du mardi", QMessageBox.No)
        self.assertTrue((self.lib / "avoir.txt").is_file())
        touch(self.lib / "cours_du_mardi" / "avoir.txt", "other")
        warned = self.move("avoir.txt", "cours du mardi")
        warned.assert_called_once()
        self.assertEqual((self.lib / "avoir.txt").read_text(), "x")
        self.assertEqual((self.lib / "cours_du_mardi" / "avoir.txt").read_text(), "other")

    def test_unreadable_information_stops_the_move(self):
        (self.root / "signets.json").write_text("{broken", encoding="utf-8")
        self.move("avoir.txt", "cours du mardi").assert_called_once()
        self.assertTrue((self.lib / "avoir.txt").is_file())

    def test_import_with_one_group_goes_to_its_folder(self):
        touch(self.base / "new.txt")
        added, skipped = self.window.import_files([self.base / "new.txt"], ["cours du mardi"], ["autres"])
        self.assertEqual((added, skipped), (["cours_du_mardi/new.txt"], []))
        self.assertTrue((self.base / "new.txt").is_file())


if __name__ == "__main__":
    unittest.main()
