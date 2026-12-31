# Path from repository root: tests/test_tutorial.py
import hashlib
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from bureau import actions, app, modes, tutorial, workspaces
from dispose import dispose


class TutorialTests(Settings):
    def setUp(self):
        super().setUp()
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        modes.CURRENT.update(mode="advanced", features=list(modes.FEATURES))
        self.root = self.base / "root"
        touch(self.root / "bibliothèque" / "notes.txt", "cucumber")
        touch(self.root / "index.json", "{}")

    def library(self, preset="enseignant"):
        workspaces.save_spaces([preset], {})
        window = app.Library(self.root)
        self.addCleanup(dispose, window)
        return window

    def greet(self, window):
        with mock.patch.object(app.QMessageBox, "question") as asked:
            app.greet(window, window.settings)
        asked.assert_not_called()

    def titles(self, window):
        return [step[0] for step in tutorial.steps(window)]

    def text(self, window):
        return " ".join(step[1] for step in tutorial.steps(window))

    def files(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def test_a_first_launch_offers_it_once(self):
        tutorial.schedule()
        window = self.library()
        self.greet(window)
        self.assertTrue(window.tutorial.isVisible())
        self.assertFalse(window.tutorial.isModal())
        window.tutorial.skip_button.click()
        self.assertIsNone(window.tutorial)
        self.assertFalse(tutorial.pending())
        self.greet(window)  # the next launch: neither the tutorial nor the folder question
        self.assertIsNone(window.tutorial)

    def test_an_upgraded_installation_is_not_shown_it(self):
        workspaces.registry().setValue("interface", '{"mode": "simple", "features": []}')
        self.assertFalse(modes.needs_onboarding())
        window = self.library()
        app.greet(window, window.settings)
        self.assertIsNone(window.tutorial)
        tutorial.show(window)  # but it can be asked for
        self.assertTrue(window.tutorial.isVisible())

    def test_quitting_in_the_middle_offers_it_again(self):
        tutorial.schedule()
        window = self.library()
        self.greet(window)
        dispose(window)
        self.assertTrue(tutorial.pending())

    def test_switching_workspace_keeps_it_open(self):
        tutorial.schedule()
        window = self.library()
        self.greet(window)
        workspaces.save_spaces(["enseignant", "programmeur"], workspaces.all_spaces())
        workspaces.registry().setValue("current", "programmeur")
        application = app.QApplication.instance()
        self.addCleanup(setattr, application, "window", None)
        root = self.root
        with mock.patch.object(app, "open_window", lambda _: app.Library(root)):
            window.reopen()
        new = application.window
        self.addCleanup(dispose, new)
        self.assertTrue(new.tutorial.isVisible())
        self.assertTrue(tutorial.pending())

    def test_completion_restart_and_reopening_from_help(self):
        tutorial.schedule()
        window = self.library()
        self.greet(window)
        shown = window.tutorial
        shown.next_button.click()
        shown.next_button.click()
        self.assertEqual(shown.at, 2)
        shown.restart_button.click()
        self.assertEqual((shown.at, shown.back_button.isEnabled()), (0, False))
        for _ in range(len(shown.steps) - 1):
            shown.next_button.click()
        self.assertEqual(shown.next_button.text(), "&Terminer")
        shown.next_button.click()
        self.assertIsNone(window.tutorial)
        self.assertFalse(tutorial.pending())
        replay = next(a for a in window.help_button.menu().actions() if a.text() == "Revoir le tutoriel")
        replay.trigger()
        self.assertEqual(window.tutorial.at, 0)
        window.tutorial.next_button.click()
        replay.trigger()  # asked again while open: back to the start, one window
        self.assertEqual(window.tutorial.at, 0)

    def test_the_keyboard_is_enough(self):
        window = self.library()
        shown = tutorial.show(window)
        QTest.keyClick(shown, Qt.Key_Return)
        self.assertEqual(shown.at, 1)
        for button in shown.findChildren(QPushButton):
            self.assertTrue(button.focusPolicy() & Qt.TabFocus)
            self.assertIn("&", button.text() or "&")
        QTest.keyClick(shown, Qt.Key_Escape)
        self.assertIsNone(window.tutorial)

    def test_the_steps_follow_the_mode_and_the_workspace(self):
        window = self.library()
        full = self.text(window)
        for expected in ("corbeille. Déplacer", "planificateur", "corrigé", "Vues enregistrées", "détacher"):
            self.assertIn(expected, full)
        shown = tutorial.show(window)
        shown.go(3)
        window.set_mode("simple")  # changed while it is open
        self.assertEqual(shown.at, 3)
        simple = self.text(window)
        for hidden in ("planificateur", "corrigé", "Vues enregistrées", "détacher", "PDF ou en ZIP"):
            self.assertNotIn(hidden, simple)
        self.assertIn("Organisation", simple)
        self.assertNotIn("Dans cet espace", self.titles(window))
        dispose(window)
        modes.save("advanced")
        window = self.library("programmeur")
        self.assertIn("Projets actifs", self.text(window))
        self.assertNotIn("corrigé", self.text(window))

    def test_trying_every_step_changes_no_file(self):
        window = self.library()
        before = self.files()
        shown = tutorial.show(window)
        with mock.patch.object(tutorial.QDesktopServices, "openUrl") as opened, \
                mock.patch.object(actions, "quick_preview") as previewed:
            for n in range(len(shown.steps)):
                shown.go(n)
                if not shown.try_button.isHidden():
                    shown.try_button.click()
        opened.assert_called_once()
        previewed.assert_called_once_with(window, "notes.txt")
        shown.reject()
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
