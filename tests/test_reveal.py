# Path from repository root: tests/test_reveal.py
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtWidgets import QApplication, QListWidget, QMenu, QMessageBox

from bureau import actions, app, reveal
from dispose import dispose

NAMES = ["dossier à part/notes d’été (1), v2 & co.txt", "漢字 ✓/a b.pdf", "-x/--y #%.txt"]


class RevealTests(unittest.TestCase):
    def setUp(self):
        QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.files = [self.base / name for name in NAMES]
        for path in self.files:
            touch(path)
        self.opened = []
        self.patch(reveal.QDesktopServices, "openUrl",
                   lambda url: self.opened.append(url.toLocalFile()) or True)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patched = patcher.start()
        self.addCleanup(patcher.stop)
        return patched

    def messages(self, answer=QMessageBox.No):
        return {name: self.patch(reveal.QMessageBox, name, mock.Mock(return_value=answer))
                for name in ("question", "warning", "information")}

    def test_the_item_is_selected_and_nothing_is_opened(self):
        selected = self.patch(reveal, "select", mock.Mock(return_value=True))
        for path in [*self.files, self.files[0].parent]:  # a folder too is selected in its parent
            self.assertEqual(reveal.reveal(path), reveal.SELECTED)
            selected.assert_called_with(str(path))
        self.assertEqual(self.opened, [])

    def test_each_platform_falls_back_to_the_folder_and_says_so(self):
        messages = self.messages()
        for platform in ("win32", "darwin", "linux"):
            with mock.patch.object(reveal.sys, "platform", platform), \
                    mock.patch.object(reveal, "select_windows", return_value=False), \
                    mock.patch.object(reveal.subprocess, "run", side_effect=FileNotFoundError):
                for path in self.files:
                    self.opened.clear()
                    reveal.show(path)
                    self.assertEqual([Path(x) for x in self.opened], [path.parent], platform)
                    self.assertTrue(self.opened[0].endswith("/"))  # only ever a folder
                    self.assertIn(path.name, messages["information"].call_args.args[2])

    def test_commands_outside_windows(self):
        path = str(self.files[0])
        with mock.patch.object(reveal.sys, "platform", "darwin"):
            self.assertEqual(reveal.select_command(path), ["/usr/bin/open", "-R", path])
            self.assertEqual(reveal.title(), "Afficher dans le Finder")
        with mock.patch.object(reveal.sys, "platform", "linux"):
            command = reveal.select_command(path)
            self.assertEqual(command[0], "dbus-send")
            uri = command[-2].removeprefix("array:string:")
            self.assertTrue(uri.startswith("file://"))
            self.assertNotIn(",", uri)  # dbus-send would split the path there
            self.assertNotIn(" ", uri)
            with mock.patch.object(reveal.subprocess, "run", return_value=mock.Mock(returncode=1)):
                self.assertFalse(reveal.select(path))  # no file manager answered

    def test_an_application_bundle_is_never_opened_as_a_folder(self):
        bundle = self.base / "Outil.app"
        touch(bundle / "Contents")
        with mock.patch.object(reveal.sys, "platform", "darwin"):
            self.assertFalse(reveal.open_folder(str(bundle)))
        self.assertEqual(self.opened, [])

    def test_a_removed_file_offers_its_folder(self):
        path = self.files[0]
        path.unlink()
        selected = self.patch(reveal, "select", mock.Mock())
        with self.assertRaises(reveal.Missing):
            reveal.reveal(path)
        self.messages(QMessageBox.No)
        reveal.show(path)
        self.assertEqual(self.opened, [])
        self.messages(QMessageBox.Yes)
        reveal.show(path)
        self.assertEqual([Path(x) for x in self.opened], [path.parent])
        selected.assert_not_called()

    def test_a_removed_folder_or_a_bad_path_is_only_reported(self):
        messages = self.messages(QMessageBox.Yes)
        for path in (self.base / "parti" / "x.txt", str(self.base / "a\0b" / "c")):
            reveal.show(path)
        self.assertEqual(messages["warning"].call_count, 2)
        self.assertEqual(self.opened, [])

    def test_right_click_on_a_list(self):
        view = QListWidget()
        view.addItem("un")
        reveal.attach(view, lambda item: str(self.files[0]))
        view.show()
        shown = self.patch(reveal, "show", mock.Mock())

        offered = []

        class Picked(QMenu):  # the real exec() would wait for a click
            def exec(self, *_):
                offered.extend(a.text() for a in self.actions())
                self.actions()[0].trigger()
        with mock.patch.object(reveal, "QMenu", Picked):
            view.customContextMenuRequested.emit(view.visualItemRect(view.item(0)).center())
        self.assertEqual(shown.call_args.args[0], str(self.files[0]))
        self.assertEqual(offered, [reveal.title()])
        view.close()


class MenuTests(Settings):
    def test_every_entry_menu_offers_it(self):
        root = self.base / "lib"
        touch(root / "index.json", "{}")
        touch(root / "bibliothèque" / "été, notes.txt")
        touch(root / "bibliothèque" / "jeu" / "package.json", "{}")
        window = app.Library(root)
        self.addCleanup(dispose, window)
        self.assertEqual(len(window.docs), 2)
        for i, doc in enumerate(window.docs):
            menu = QMenu()
            actions.add_actions(menu, window, i, [i], window)
            found = [a for a in menu.actions() if a.text() == reveal.title()]
            self.assertEqual(len(found), 1, doc["key"])
            with mock.patch.object(reveal, "show") as show:
                found[0].trigger()
            self.assertEqual(os.path.normpath(show.call_args.args[0]), os.path.normpath(doc["path"]))


if __name__ == "__main__":
    unittest.main()
