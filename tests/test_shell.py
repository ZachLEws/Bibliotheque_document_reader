# Path from repository root: tests/test_shell.py
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPlainTextEdit

from bureau import app, shell, shell_integration, workspaces

ROOT = Path(__file__).resolve().parent.parent
TRICKY = ["C:\\dossier à part\\a & b (1) %PATH% ^ ! ; '.txt", "\\\\serveur\\partage\\x y.pdf",
          "C:\\-n\\--project"]


def split_windows(line):
    """The arguments a program receives for this command line, as Windows splits it."""
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int()
    found = split(line, ctypes.byref(count))
    return [found[n] for n in range(count.value)]


@unittest.skipUnless(sys.platform == "win32", "Windows registry")
class RegistryTests(unittest.TestCase):
    """The real registry, in a scratch key: the user's menus are not touched."""
    def setUp(self):
        import winreg
        self.winreg = winreg
        self.scratch = rf"Software\BibliothequeTest-{uuid.uuid4().hex}"
        self.classes = self.scratch + r"\Classes"
        self.addCleanup(self.remove, self.scratch)

    def remove(self, path):
        try:
            with self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, path) as key:
                names = [self.winreg.EnumKey(key, n) for n in range(self.winreg.QueryInfoKey(key)[0])]
        except FileNotFoundError:
            return
        for name in names:
            self.remove(rf"{path}\{name}")
        self.winreg.DeleteKey(self.winreg.HKEY_CURRENT_USER, path)

    def value(self, path, name=""):
        with self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, rf"{self.classes}\{path}") as key:
            return self.winreg.QueryValueEx(key, name)[0]

    def test_install_and_uninstall(self):
        self.assertEqual(shell_integration.status(self.classes), "absent")
        shell_integration.uninstall(self.classes)  # nothing to remove is not an error
        shell_integration.install(self.classes)
        self.assertEqual(shell_integration.status(self.classes), "installed")
        for key, text in shell_integration.VERBS:
            self.assertEqual((self.value(key), self.value(key, "NeverDefault")), (text, ""))
            self.assertEqual(self.value(key + r"\command"), shell_integration.command())
        with mock.patch.object(shell_integration, "command", return_value="moved"):
            self.assertEqual(shell_integration.status(self.classes), "outdated")
        other = rf"{self.classes}\*\shell\SomeoneElse"
        self.winreg.CreateKey(self.winreg.HKEY_CURRENT_USER, other).Close()
        shell_integration.uninstall(self.classes)
        self.assertEqual(shell_integration.status(self.classes), "absent")
        self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, other).Close()  # not ours: kept

    def test_a_failed_install_leaves_nothing(self):
        real, calls = self.winreg.CreateKey, []

        def failing(*args):
            calls.append(args)
            if len(calls) == 3:
                raise PermissionError("refused")
            return real(*args)
        with mock.patch.object(self.winreg, "CreateKey", failing), self.assertRaises(PermissionError):
            shell_integration.install(self.classes)
        self.assertEqual(shell_integration.status(self.classes), "absent")

    def test_any_path_arrives_as_one_argument(self):
        program = ["C:\\Program Files\\Bib lio\\pythonw.exe", "C:\\mon code\\main.py"]
        with mock.patch.object(shell_integration, "program", return_value=program):
            line = shell_integration.command()
        for path in TRICKY:
            self.assertEqual(split_windows(line.replace("%1", path)), [*program, "--shell", path])
        root = split_windows(line.replace("%1", "D:\\"))[-1]  # the closing quote is eaten
        self.assertEqual(shell.clean(root), "D:\\")

    def test_unsafe_program_path_is_refused(self):
        with mock.patch.object(shell_integration, "program", return_value=["C:\\100%\\app.exe"]):
            with self.assertRaises(OSError):
                shell_integration.command()


class GatheringTests(unittest.TestCase):
    def setUp(self):
        QApplication.instance() or QApplication([])
        self.name = "bibliotheque-test-" + uuid.uuid4().hex

    def test_alone(self):
        self.assertEqual(shell.collect(["a"], self.name, quiet=50), ["a"])

    def test_several_processes_open_one_window(self):
        code = ("import sys, json; from PySide6.QtCore import QCoreApplication; from bureau import shell;"
                "a = QCoreApplication([]); print(json.dumps(shell.collect([sys.argv[2]], sys.argv[1], quiet=4000)))")
        names = ["é un.txt", "deux & trois.txt", "quatre.txt"]
        environment = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        running = [subprocess.Popen([sys.executable, "-c", code, self.name, name], env=environment,
                                    stdout=subprocess.PIPE, text=True) for name in names]
        results = [process.communicate(timeout=60)[0].strip() for process in running]
        self.assertEqual([process.returncode for process in running], [0, 0, 0])
        gathered = [result for result in results if result != "null"]
        self.assertEqual(len(gathered), 1, results)
        import json
        self.assertEqual(sorted(json.loads(gathered[0])), sorted(names))

    def test_nothing_listening(self):
        self.assertFalse(shell.hand_over(self.name, ["a"]))


class PreviewTests(Settings):
    def shown(self, window):
        QApplication.processEvents()
        editors = window.shown.findChildren(QPlainTextEdit) + \
            ([window.shown] if isinstance(window.shown, QPlainTextEdit) else [])
        labels = window.shown.findChildren(QLabel) + ([window.shown] if isinstance(window.shown, QLabel) else [])
        return "\n".join([x.toPlainText() for x in editors] + [x.text() for x in labels])

    def test_preview_reads_only_and_works_without_the_integration(self):
        folder = self.base / "mes notes"
        touch(folder / "a b.txt", "cucumber")
        touch(folder / "x.unknown", "data")
        before = sorted((p.name, p.stat().st_mtime_ns) for p in folder.iterdir())
        with mock.patch.object(shell_integration, "status", side_effect=AssertionError("not needed")):
            window = shell.Preview([str(folder / "a b.txt"), str(folder / "x.unknown"), str(folder), str(folder / "gone")])
            self.addCleanup(window.deleteLater)
            self.assertIn("cucumber", self.shown(window))
            for row, text in ((1, "Pas d’aperçu"), (2, "a b.txt"), (3, "n’existe plus")):
                window.items.setCurrentRow(row)
                self.assertIn(text, self.shown(window))
        self.assertEqual(sorted((p.name, p.stat().st_mtime_ns) for p in folder.iterdir()), before)
        self.assertFalse((self.base / "cache").exists())  # nothing indexed
        self.assertTrue(modes_still_unasked())

    def test_a_script_is_not_run(self):
        script = self.base / "x.bat"
        touch(script)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No), \
                mock.patch.object(shell.QDesktopServices, "openUrl") as opened:
            shell.open_path(script)
        opened.assert_not_called()

    def test_one_folder_opens_a_search_window_and_other_processes_exit(self):
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        opened = mock.Mock(return_value=0)
        with mock.patch.object(shell, "collect", lambda paths: paths):
            self.assertEqual(shell.run(None, [str(self.base)], opened), 0)
        opened.assert_called_once_with(None, self.base)
        self.assertEqual(Path.cwd(), Path.home())  # never the browsed folder
        with mock.patch.object(shell, "collect", lambda paths: None):
            self.assertEqual(shell.run(None, [str(self.base)], opened), 0)
        opened.assert_called_once()

    def test_consent_is_needed_and_can_be_refused(self):
        with mock.patch.object(shell_integration, "supported", return_value=True), \
                mock.patch.object(shell_integration, "status", return_value="absent"), \
                mock.patch.object(shell_integration, "install") as install:
            dialog = shell.Integration()
            self.addCleanup(dialog.deleteLater)
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                dialog.enable()
            install.assert_not_called()
            with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                dialog.enable()
            install.assert_called_once_with()

    def test_other_systems_are_told(self):
        with mock.patch.object(shell_integration.sys, "platform", "linux"):
            with self.assertRaises(OSError):
                shell_integration.install()
            dialog = shell.Integration()
            self.addCleanup(dialog.deleteLater)
            self.assertFalse(dialog.enable_button.isEnabled() or dialog.disable_button.isEnabled())
            self.assertIn(shell.UNAVAILABLE, [x.text() for x in dialog.findChildren(QLabel)])

    def test_uninstaller_removes_the_same_keys(self):
        script = (ROOT / "installer" / "Bibliotheque.iss").read_text(encoding="utf-8-sig")
        for key, _ in shell_integration.VERBS:
            self.assertIn(rf'"{shell_integration.CLASSES}\{key}"; ValueType: none; Flags: dontcreatekey uninsdeletekey', script)


def modes_still_unasked():
    from bureau import modes
    return modes.needs_onboarding()


class DropTests(unittest.TestCase):
    def test_files_are_imported_folders_searched_and_the_rest_explained(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            touch(base / "a.txt")
            touch(base / "b.unknown")
            (base / "dossier").mkdir()
            paths = [base / "a.txt", base / "b.unknown", base / "dossier"]
            window = mock.Mock(importable=app.Library.importable)
            for answer, searches in ((QMessageBox.No, 0), (QMessageBox.Yes, 1)):
                window.reset_mock()
                with mock.patch.object(app.QMessageBox, "question", return_value=answer), \
                        mock.patch.object(app.QMessageBox, "information") as told:
                    app.Library.receive_drop(window, paths)
                window.ask_import.assert_called_once_with([base / "a.txt"])
                self.assertIn("b.unknown", told.call_args[0][2])
                self.assertEqual(window.open_project.call_count, searches)


class FolderWindowTests(Settings):
    def open(self, files):
        folder = self.base / "dossier"
        for n in range(files):
            touch(folder / f"{n}.txt")
        data = self.base / "data"
        touch(data / "index.json", "{}")
        (data / "bibliothèque").mkdir()
        self.addCleanup(setattr, workspaces, "PROJECT", None)
        workspaces.enter_project(folder, data)
        workspaces.PROJECT["plain"] = True
        from dispose import dispose
        window = app.open_window(data)
        self.addCleanup(window.db.close)
        self.addCleanup(dispose, window)
        self.assertEqual(window.windowTitle(), "Dossier : dossier")
        return window

    def test_a_large_folder_asks_and_can_be_refused(self):
        with mock.patch.object(app.Library, "ask_indexing"):
            window = self.open(3)
        self.assertFalse(window.indexing)
        window.home_scan.thread.join(10)
        window.poll_home()
        window.ask_above = 2
        with mock.patch.object(QMessageBox, "exec"), mock.patch.object(QMessageBox, "clickedButton", return_value=None):
            window.ask_indexing()
        self.assertEqual((window.indexing, window.jobs), (False, {}))
        window.ask_above = 3
        window.ask_indexing()  # small: no question
        self.assertTrue(window.indexing)


if __name__ == "__main__":
    unittest.main()
