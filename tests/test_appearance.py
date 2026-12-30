# Path from repository root: tests/test_appearance.py
import json
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QPushButton

from bureau import app, appearance, modes, quickview, workspaces
from bureau.config import CFG, DEFAULTS, scheme
from dispose import dispose


def old_cfg(space, **values):
    """Settings as a version without global appearance saved them: every key, chosen or not."""
    store = workspaces.store_for(space)
    store.setValue("cfg", json.dumps({**DEFAULTS, **values}))
    return store


class LookTests(Settings):
    def setUp(self):
        super().setUp()
        self.addCleanup(CFG.update, dict(DEFAULTS))
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        workspaces.save_spaces(["enseignant", "personnel", "admin"], {})

    def look(self, space, *keys):
        appearance.load(workspaces.store_for(space))
        return tuple(CFG[k] for k in keys)


class MigrationTests(LookTests):
    def test_the_current_workspace_becomes_global_and_other_choices_become_overrides(self):
        old_cfg("enseignant", theme="Sombre", size=220)
        personal = old_cfg("personnel", theme="Clair", lines=3, sort="opens")
        old_cfg("admin")  # never customised
        before = personal.value("cfg")
        self.assertEqual(self.look("enseignant", "theme", "size", "lines"), ("Sombre", 220, 2))
        self.assertEqual(self.look("personnel", "theme", "size", "lines"), ("Clair", 220, 3))
        self.assertEqual(self.look("admin", "theme", "size"), ("Sombre", 220))
        self.assertEqual(appearance.overrides(personal), {"theme": "Clair", "lines": 3})
        self.assertEqual(appearance.record(), {"theme": "Sombre", "size": 220})
        self.assertEqual(personal.value("cfg"), before)

    def test_it_runs_once(self):
        old_cfg("enseignant", size=220)
        appearance.load(workspaces.store_for())
        old_cfg("enseignant", size=120)
        self.assertEqual(self.look("enseignant", "size"), (220,))

    def test_an_interrupted_migration_runs_again(self):
        old_cfg("enseignant", theme="Sombre")
        personal = old_cfg("personnel", theme="Clair")
        with mock.patch.object(appearance, "_write", side_effect=OSError):
            self.assertRaises(OSError, appearance.migrate)
        self.assertIsNone(appearance.record())
        self.assertEqual(self.look("personnel", "theme"), ("Clair",))
        self.assertEqual(appearance.overrides(personal), {"theme": "Clair"})

    def test_settings_of_the_first_versions(self):
        store = workspaces.store_for()
        store.setValue("dark", "1")
        store.setValue("size", 140)
        self.assertEqual(self.look("enseignant", "theme", "size"), ("Sombre", 140))

    def test_colour_schemes_with_the_same_name_keep_their_colours(self):
        old_cfg("enseignant", schemes={"Mine": {"accent": "#111111"}})
        old_cfg("personnel", theme="Mine", schemes={"Mine": {"accent": "#222222"}, "Clair": {"window": "#333333"}})
        old_cfg("admin", theme="Other", schemes={"Other": {"accent": "#444444"}})
        for space, name, key, value in (("personnel", "Mine (Personnel / Maison)", "accent", "#222222"),
                                        ("admin", "Other", "accent", "#444444")):
            self.assertEqual(self.look(space, "theme"), (name,))
            self.assertEqual(scheme(name)[key], value)
        self.assertEqual(self.look("personnel", "light_scheme"), ("Clair (Personnel / Maison)",))
        self.assertEqual(self.look("enseignant", "light_scheme"), ("Clair",))
        self.assertEqual(scheme("Mine")["accent"], "#111111")

    def test_each_user_has_their_own_global_appearance(self):
        old_cfg("enseignant", size=220)
        appearance.load(workspaces.store_for())
        workspaces.add_user("Marie")
        self.assertEqual(self.look("enseignant", "size"), (165,))
        workspaces.registry().setValue("user", "gaman")
        self.assertEqual(self.look("enseignant", "size"), (220,))


class PrecedenceTests(LookTests):
    def test_override_then_global_then_default(self):
        mine, other = workspaces.store_for("enseignant"), "personnel"
        self.assertEqual(self.look("enseignant", "size"), (165,))
        appearance.save_value(mine, "size", 200)
        self.assertEqual(self.look(other, "size"), (200,))
        appearance.load(mine)
        appearance.set_override(mine, "size", True)
        appearance.save_value(mine, "size", 250)
        self.assertEqual((self.look("enseignant", "size"), self.look(other, "size")), ((250,), (200,)))
        appearance.load(mine)
        appearance.set_override(mine, "size", False)
        self.assertEqual(CFG["size"], 200)

    def test_an_override_equal_to_the_default_still_wins(self):
        mine = workspaces.store_for("enseignant")
        appearance.load(mine)
        appearance.set_override(mine, "titles", True)
        appearance.save_value(workspaces.store_for("personnel"), "titles", False)
        self.assertEqual(self.look("enseignant", "titles"), (True,))
        self.assertEqual(self.look("personnel", "titles"), (False,))

    def test_bad_values_and_missing_schemes_are_passed_over(self):
        mine = workspaces.store_for("enseignant")
        workspaces.registry().setValue(appearance.record_key(), json.dumps({"theme": "Sombre", "size": "big"}))
        mine.setValue(appearance.LOCAL, json.dumps({"theme": "Deleted", "lines": True, "sort": "opens"}))
        self.assertEqual(self.look("enseignant", "theme", "size", "lines"), ("Sombre", 165, 2))

    def test_apply_to_all_and_scheme_renames(self):
        mine, other = workspaces.store_for("enseignant"), workspaces.store_for("personnel")
        appearance.load(other)
        appearance.set_override(other, "size", True)
        appearance.load(mine)
        appearance.save_value(mine, "schemes", {"A": {}})
        appearance.load(mine)
        appearance.set_override(mine, "theme", True)
        appearance.save_value(mine, "theme", "A")
        appearance.load(mine)
        appearance.apply_to_all(mine)
        self.assertEqual((appearance.overrides(mine), appearance.overrides(other)), ({}, {}))
        self.assertEqual(self.look("personnel", "theme"), ("A",))
        appearance.set_override(other, "theme", True)
        appearance.rename_schemes([("A", "B")])
        self.assertEqual((appearance.record()["theme"], appearance.overrides(other)), ("B", {"theme": "B"}))
        appearance.rename_schemes([("B", None)])
        self.assertEqual((appearance.record().get("theme"), appearance.overrides(other)), (None, {}))

    def test_a_project_window_looks_like_the_workspace_it_came_from(self):
        mine = workspaces.store_for("enseignant")
        appearance.load(mine)
        appearance.save_value(mine, "size", 200)
        appearance.load(mine)
        appearance.set_override(mine, "lines", True)
        appearance.save_value(mine, "lines", 3)
        self.addCleanup(setattr, workspaces, "PROJECT", None)
        folder = self.base / "temporary"
        folder.mkdir()
        workspaces.enter_project(self.base, folder)
        self.assertEqual(self.look("utilisateur", "size", "lines"), (200, 3))


class WindowTests(LookTests):
    def setUp(self):
        super().setUp()
        self.root = self.base / "root"
        touch(self.root / "bibliothèque" / "notes.txt")
        touch(self.root / "index.json", "{}")

    def library(self):
        window = app.Library(self.root)
        self.addCleanup(dispose, window)
        return window

    def test_changes_are_live_and_survive_a_restart(self):
        window = self.library()
        window.show_planner()
        code = quickview.plain("x = 1")
        self.addCleanup(code.deleteLater)
        family = code.font().family()
        window.set_setting("text", 18)
        window.set_setting("theme", "Sombre")
        self.assertEqual((QApplication.font().pointSize(), code.font().pointSize()), (18, 18))
        self.assertEqual(code.font().family(), family)  # code stays monospaced
        self.assertEqual(window.planner_window.lists[0].font().pointSize(), 18)
        self.assertIn(scheme("Sombre")["window"], QApplication.instance().styleSheet())
        dispose(window)
        self.library()
        self.assertEqual((CFG["text"], CFG["theme"]), (18, "Sombre"))
        self.assertEqual(appearance.overrides(workspaces.store_for()), {})

    def test_saving_other_settings_keeps_what_the_workspace_had(self):
        old_cfg("enseignant", size=220)
        window = self.library()
        window.set_setting("size", 130)
        window.set_setting("sort", "opens")
        saved = json.loads(window.settings.value("cfg"))
        self.assertEqual((saved["size"], saved["sort"], appearance.record()["size"]), (220, "opens", 130))

    def test_the_dialog_overrides_resets_and_applies_to_all(self):
        window = self.library()
        other = workspaces.store_for("personnel")

        def use(dialog):
            box, size = dialog.findChild(QCheckBox, "local_size"), dialog.findChild(app.QSpinBox, "size")
            reset = dialog.findChild(QPushButton, "reset_look")
            self.assertFalse(reset.isEnabled())
            box.setChecked(True)
            size.setValue(240)
            self.assertTrue(reset.isEnabled())
            self.assertEqual((window.size_px, window.slider.value()), (240, 240))
            self.assertEqual(appearance.overrides(window.settings), {"size": 240})
            self.assertNotIn("size", appearance.record())
            reset.click()
            self.assertEqual((size.value(), window.size_px, box.isChecked()), (165, 165, False))
            box.setChecked(True)
            size.setValue(210)
            appearance._write(other, appearance.LOCAL, {"size": 110})
            with mock.patch.object(app.QMessageBox, "question", return_value=app.QMessageBox.Yes):
                dialog.findChild(QPushButton, "look_to_all").click()
            self.assertFalse(box.isChecked())
            self.assertEqual((appearance.record()["size"], appearance.overrides(other)), (210, {}))
        with mock.patch.object(QDialog, "exec", use):
            window.open_settings()

    def test_cancelling_the_colour_editor_changes_nothing(self):
        window = self.library()
        with mock.patch.object(QDialog, "exec", return_value=QDialog.Rejected):
            window.edit_colors(window)
        self.assertEqual(appearance.record(), {})


if __name__ == "__main__":
    unittest.main()
