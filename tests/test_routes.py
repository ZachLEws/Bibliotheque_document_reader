# Path from repository root: tests/test_routes.py
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from bureau import route_dialogs, routes


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")


class Temporary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(os.path.realpath(temp.name))


class PlaceholderTests(unittest.TestCase):
    def test_each_value_stays_one_argument(self):
        file = r"C:\my files\a & calc {line}.py"
        self.assertEqual(routes.expand(["--goto", "{file}:{line}", "{project_root}", "{}"], file, "C:\\my files", 7),
                         ["--goto", file + ":7", "C:\\my files", "{}"])

    def test_urls_are_encoded_and_drive_letters_are_not_urls(self):
        self.assertEqual(routes.expand(["obsidian://open?path={file}", "C://{file}"], "/a b&c.md", "/"),
                         ["obsidian://open?path=%2Fa%20b%26c.md", "C:///a b&c.md"])

    def test_unknown_placeholder(self):
        with self.assertRaises(routes.LaunchError):
            routes.check_arguments(["{folder}"])


class ProjectRootTests(Temporary):
    def find(self, file, library="lib", home="home", sources=()):
        return routes.find_project_root(self.base / file, self.base / library, self.base / home,
                                        [self.base / x for x in sources])

    def test_closest_marker(self):
        for name in ("lib/pyproject.toml", "lib/site/package.json", "lib/site/src/a.js", "lib/b.py"):
            touch(self.base / name)
        self.assertEqual(self.find("lib/site/src/a.js"), self.base / "lib" / "site")
        self.assertEqual(self.find("lib/b.py"), self.base / "lib")

    def test_never_above_the_library(self):
        for name in ("package.json", "lib/sub/a.py"):
            touch(self.base / name)
        self.assertIsNone(self.find("lib/sub/a.py"))

    def test_the_home_folder_is_never_a_project(self):
        for name in ("home/.vscode/x", "home/code/a.py"):
            touch(self.base / name)
        self.assertIsNone(self.find("home/code/a.py"))
        self.assertIsNone(self.find("home/code/a.py", library="home"))

    def test_scanned_folder_and_unbounded_file(self):
        for name in ("extra/go.mod", "extra/x/a.go"):
            touch(self.base / name)
        self.assertEqual(self.find("extra/x/a.go", sources=["extra"]), self.base / "extra")
        self.assertIsNone(self.find("extra/x/a.go"))


class LaunchTests(Temporary):
    def route(self, program, **values):
        return {**routes.SYSTEM, "program": str(program), **values}

    def test_arguments_go_to_the_program_without_a_shell(self):
        with mock.patch.object(routes.subprocess, "Popen") as popen, \
                mock.patch.dict(routes.os.environ, {"ELECTRON_RUN_AS_NODE": "1"}):
            routes.launch(self.route(sys.executable, args=["-n{line}", "{file}"], project_args=["{project_root}"]),
                          "a & b.py", "root", 3)
        self.assertEqual(popen.call_args[0][0], [sys.executable, "-n3", "a & b.py"])
        self.assertFalse(popen.call_args[1]["shell"])
        self.assertNotIn("ELECTRON_RUN_AS_NODE", popen.call_args[1]["env"])

    def test_missing_program(self):
        for program in (self.base / "gone.exe", "no-such-program-here"):
            with self.assertRaisesRegex(routes.LaunchError, "introuvable"):
                routes.launch(self.route(program), "a.py", "root")

    def test_failure_to_start(self):
        with mock.patch.object(routes.subprocess, "Popen", side_effect=PermissionError("refused")):
            with self.assertRaisesRegex(routes.LaunchError, "refused"):
                routes.launch(self.route(sys.executable), "a.py", "root")

    def test_batch_files_are_refused(self):
        script = self.base / "open.cmd"
        touch(script)
        with mock.patch.object(routes.sys, "platform", "win32"), \
                mock.patch.object(routes.subprocess, "Popen") as popen, self.assertRaises(routes.LaunchError):
            routes.launch(self.route(script), "a.py", "root")
        popen.assert_not_called()


class DetectionTests(Temporary):
    def test_interpreters_are_never_suggested(self):
        programs = [self.base / name for name in ("python3.13.exe", "pyw.exe", "editor.exe")]
        for program in programs:
            touch(program)
        with mock.patch.object(routes.sys, "platform", "win32"), mock.patch.object(routes, "KNOWN", ()), \
                mock.patch.object(routes, "_registered", return_value=[str(x) for x in programs]), \
                mock.patch.object(routes, "_association", return_value=""):
            self.assertEqual([name for name, _ in routes.detect_apps(".py")], ["editor"])


class OpenEntryTests(Temporary):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(route_dialogs, "store",
                                    lambda: QSettings(str(self.base / "apps.ini"), QSettings.IniFormat))
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("lib/tool/pyproject.toml", "lib/tool/a.py", "lib/notes.md", "lib/setup.exe"):
            touch(self.base / name)
        self.library = mock.Mock(lib=self.base / "lib")
        self.editor = {**routes.SYSTEM, "program": sys.executable, "args": ["{file}:{line}"],
                       "project_args": ["{project_root}", "{file}"]}

    def open(self, name, kind="code", ask=True, chosen=None, **kwargs):
        doc = {"path": self.base / "lib" / name, "kind": kind, "source": ""}
        with mock.patch.dict(route_dialogs.CFG, {"ask_app": ask}), \
                mock.patch.object(route_dialogs, "choose", return_value=chosen) as self.asked, \
                mock.patch.object(route_dialogs.routes, "launch") as self.launch, \
                mock.patch.object(route_dialogs, "watch"), \
                mock.patch.object(route_dialogs, "report") as self.report:
            if "error" in kwargs:
                self.launch.side_effect = routes.LaunchError(kwargs["error"])
            route_dialogs.open_entry(self.library, doc, kwargs.get("needles", ()))

    def test_asks_once_then_remembers(self):
        self.open("notes.md", chosen=(dict(routes.SYSTEM), True))
        self.open("notes.md")
        self.asked.assert_not_called()
        self.library.open_with_system.assert_called()
        self.assertEqual(route_dialogs.load()[".md"], routes.SYSTEM)

    def test_cancelling_opens_nothing_and_saves_nothing(self):
        self.open("notes.md")
        self.library.open_with_system.assert_not_called()
        self.assertEqual(route_dialogs.load(), {})

    def test_unconfigured_without_asking_and_programs_keep_the_default_route(self):
        self.open("notes.md", ask=False)
        self.open("setup.exe", kind="other")
        self.assertEqual(self.library.open_with_system.call_count, 2)
        self.asked.assert_not_called()

    def test_project_or_file(self):
        route_dialogs.save([".py"], self.editor)
        for answer in (True, False):
            with mock.patch.object(route_dialogs, "ask_scope", return_value=answer):
                self.open("tool/a.py")
            self.assertEqual(self.launch.call_args[0][2], self.base / "lib" / "tool")
            self.assertEqual(self.launch.call_args[0][4], answer)
        with mock.patch.object(route_dialogs, "ask_scope", return_value=None):
            self.open("tool/a.py")
        self.launch.assert_not_called()

    def test_line_of_the_search_and_launch_error(self):
        (self.base / "lib" / "notes.md").write_text("one\ntwo\nCucumber salad\n", encoding="utf-8")
        route_dialogs.save([".md"], self.editor)
        self.open("notes.md", needles=[(["cucumber"], False)], error="boom")
        self.assertEqual(self.launch.call_args[0][3], 3)
        self.assertEqual(self.report.call_args[0][1:], (".md", "boom"))

    def test_damaged_choices_are_ignored(self):
        route_dialogs.store().setValue("routes", '{".md": {"program": 1}, ".py": []}')
        self.assertEqual(route_dialogs.load(), {})

    def test_dialogs_build(self):
        with mock.patch.object(routes, "detect_apps", return_value=[("Editor", self.editor)]):
            dialog = route_dialogs.RouteDialog(None, [".py"], self.editor, asking=True)
        self.assertEqual(dialog.route(), self.editor)
        dialog.apps.setCurrentRow(0)
        self.assertEqual(dialog.route(), routes.SYSTEM)
        dialog.apps.setCurrentItem(dialog.other)
        with self.assertRaises(routes.LaunchError):
            dialog.route()
        dialog.deleteLater()
        docs = [{"path": self.base / "lib" / "notes.md", "kind": "code"}]
        with mock.patch.object(route_dialogs.QDialog, "exec", return_value=0):
            route_dialogs.edit_routes(mock.Mock(docs=docs), None)


if __name__ == "__main__":
    unittest.main()
