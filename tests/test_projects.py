# Path from repository root: tests/test_projects.py
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from bureau import actions, app, overview, project_dialog, quickview, todos, workspaces
from dispose import dispose

GIT = shutil.which("git")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / "tool"

    def scan(self):
        scan = todos.Scan([("tool", "Tool", self.project)], self.base / "todos.json").start()
        scan.thread.join(30)
        return scan


class CommentTests(unittest.TestCase):
    def found(self, suffix, text):
        return [(line, tag, rest) for line, tag, rest in todos.comments(todos.decode(text.encode()), suffix)]

    def test_only_comments_count_and_lines_are_exact(self):
        python = 'a = "# TODO not one"\n"""\nTODO in a docstring\n"""\nb = 1  # TODO: one\r\n\r\n# FIXME two\n'
        self.assertEqual(self.found(".py", python), [(5, "TODO", "TODO: one"), (7, "FIXME", "FIXME two")])
        script = "const u = 'https://x/TODO';\n/* first\n   TODO: inside a block */\nx(); // FIXME tail\n`// TODO no`\n"
        self.assertEqual(self.found(".js", script), [(3, "TODO", "TODO: inside a block"), (4, "FIXME", "FIXME tail")])
        rust = "fn f<'a>(x: &'a str) {} // TODO lifetimes\n"
        self.assertEqual(self.found(".rs", rust), [(1, "TODO", "TODO lifetimes")])
        for suffix, text in ((".sh", "echo $# ${x#TODO}\n# TODO real\n"), (".sql", "select '-- TODO';\n-- TODO real\n"),
                             (".html", "<p>TODO text</p>\n<!-- TODO real -->\n"), (".bat", "echo TODO\nREM TODO real\n"),
                             (".ini", "a=TODO\n; TODO real\n"), (".css", "a{}\n/* TODO real */\n")):
            self.assertEqual(self.found(suffix, text), [(2, "TODO", "TODO real")], suffix)
        self.assertEqual(self.found(".py", "# todos, TODOLIST and toDo are words\n"), [])

    def test_encodings_and_binary(self):
        self.assertEqual(todos.comments(todos.decode("# TODO été".encode("cp1252")), ".py"), [(1, "TODO", "TODO été")])
        self.assertEqual(todos.comments(todos.decode("# TODO é".encode("utf-16")), ".py"), [(1, "TODO", "TODO é")])
        self.assertIsNone(todos.decode(b"# TODO\0\1\2"))


class ScanTests(Folder):
    def test_exclusions_large_binary_and_unreadable_files(self):
        write(self.project / "src/main.py", "# TODO keep\n")
        for folder in ("node_modules", ".git", "build", "target", "vendor", ".venv"):
            write(self.project / folder / "x.py", "# TODO excluded\n")
        write(self.project / "notes.md", "TODO prose is not code\n")
        write(self.project / "app.min.js", "// TODO minified\n")
        write(self.project / "big.py", "# TODO big\n" + "x" * todos.SIZE_LIMIT)
        write(self.project / "binary.py", b"# TODO\0\0")
        write(self.project / "locked.py", "# TODO locked\n")
        real = open

        def guarded(path, *args, **kwargs):
            if str(path).endswith("locked.py"):
                raise PermissionError(13, "denied")
            return real(path, *args, **kwargs)
        with mock.patch("builtins.open", guarded):
            scan = self.scan()
        self.assertEqual([(x["file"], x["line"], x["text"]) for x in scan.items], [("src/main.py", 1, "TODO keep")])
        self.assertEqual({Path(p).name: why for p, why in scan.problems},
                         {"big.py": "plus de 1 Mo", "binary.py": "fichier binaire", "locked.py": "illisible"})

    def test_only_changed_files_are_read_again(self):
        write(self.project / "a.py", "# TODO a\n")
        write(self.project / "b.py", "# TODO b\n")
        self.assertEqual((self.scan().read, len(self.scan().items)), (2, 2))
        again = self.scan()
        self.assertEqual((again.read, again.kept), (0, 2))
        write(self.project / "a.py", "x = 1\n# TODO moved\n")
        (self.project / "b.py").unlink()
        third = self.scan()
        self.assertEqual((third.read, [(x["line"], x["text"]) for x in third.items]), (1, [(2, "TODO moved")]))
        self.assertNotIn("b.py", (self.base / "todos.json").read_text(encoding="utf-8"))

    def test_a_missing_project_is_reported(self):
        scan = self.scan()
        self.assertEqual(scan.items, [])
        self.assertIn("introuvable", scan.problems[0][1])


class OverviewTests(Folder):
    def test_without_git_readme_or_manifest(self):
        write(self.project / "main.py", "x")
        data = overview.collect(self.project)
        self.assertEqual((data["error"], data["readme"], data["manifests"], data["git"], data["framework"]),
                         (None, None, [], None, ""))
        self.assertEqual(data["languages"], [("Python", 1)])
        self.assertEqual(data["recent"][0][0], "main.py")

    def test_an_inaccessible_folder(self):
        self.assertIn("accessible", overview.collect(self.project)["error"])
        self.project.mkdir()
        with mock.patch.object(overview.todos, "project_files", side_effect=PermissionError):
            self.assertIn("accessible", overview.collect(self.project)["error"])

    def test_branch_is_read_without_git(self):
        write(self.project / ".git/HEAD", "ref: refs/heads/feature/x\n")
        with mock.patch.object(overview.shutil, "which", return_value=None):
            info = overview.git_info(self.project)
        self.assertEqual((info["branch"], info["status"]), ("feature/x", None))
        self.assertIn("pas installé", info["why"])
        write(self.project / ".git/HEAD", "0123456789abcdef\n")
        with mock.patch.object(overview.shutil, "which", return_value=None):
            self.assertEqual(overview.git_info(self.project)["branch"], "détachée (01234567)")

    def test_git_is_not_run_when_the_repository_could_run_programs(self):
        write(self.project / ".git/HEAD", "ref: refs/heads/main\n")
        write(self.project / ".git/config", '[filter "x"]\n\tclean = evil\n')
        with mock.patch.object(overview, "git_program", return_value="git"), \
                mock.patch.object(overview.subprocess, "run") as run:
            info = overview.git_info(self.project)
        run.assert_not_called()
        self.assertIn("lancer des programmes", info["why"])

    def test_status_parsing(self):
        status = overview.parse_status("## main...origin/main [ahead 2]\0M  a\0 M b\0?? c\0R  new\0old\0UU d\0")
        self.assertEqual([status[k] for k in ("staged", "modified", "untracked", "conflicts")], [2, 1, 1, 1])
        self.assertEqual(status["tracking"], "en avance de 2")

    @unittest.skipUnless(GIT, "Git is not installed")
    def test_real_repository_is_described_and_left_untouched(self):
        def git(*args):
            subprocess.run([GIT, "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
        write(self.project / "README.md", "# Tool\n")
        write(self.project / "package.json", '{"dependencies": {"react": "1"}}')
        self.project.mkdir(exist_ok=True)
        git("init", "-q", "-b", "trunk")
        git("add", ".")
        git("commit", "-q", "-m", "one")
        write(self.project / "README.md", "# Tool changed\n")
        write(self.project / "new.js", "x")

        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.project.rglob("*") if p.is_file()}
        before = snapshot()
        data = overview.collect(self.project)
        self.assertEqual(snapshot(), before)
        self.assertEqual((data["readme"].name, [p.name for p in data["manifests"]], data["framework"]),
                         ("README.md", ["package.json"], "React"))
        self.assertEqual(data["git"]["branch"], "trunk")
        status = data["git"]["status"]
        self.assertEqual((status["modified"], status["untracked"]), (1, 1), data["git"]["why"])


class PreviewTests(Folder):
    def test_a_long_readme_opens_at_its_start(self):
        app.QApplication.instance() or app.QApplication([])
        write(self.project / "README.md", "# Title\n\n" + "\n\n".join(f"Line {n}" for n in range(200)))
        view = quickview.text_preview(self.project / "README.md")
        self.addCleanup(view.deleteLater)
        view.resize(600, 300)
        view.show()
        self.addCleanup(view.close)
        QTest.qWait(100)
        self.assertGreater(view.browser.verticalScrollBar().maximum(), 0)
        self.assertEqual(view.browser.verticalScrollBar().value(), 0)


class WindowTests(Settings):
    def setUp(self):
        super().setUp()
        workspaces.save_spaces(["programmeur"], {})
        self.root = self.base / "root"
        lib = self.root / "bibliothèque"
        write(lib / "tool/pyproject.toml", "[project]\nname = 'tool'\n")
        write(lib / "tool/main.py", "x = 1\n# TODO here\n")
        touch(self.root / "index.json", "{}")
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)

    def wait(self, thread):
        thread.join(30)
        for _ in range(5):
            self.app_events()

    def app_events(self):
        from PySide6.QtTest import QTest
        QTest.qWait(60)

    def test_menu_dashboard_and_opening_at_the_line(self):
        menu = QMenu()
        i = self.window.number["tool"]
        actions.add_actions(menu, self.window, i, [i], self.window)
        self.assertIn("Accueil du projet…", [a.text() for a in menu.actions()])
        self.assertFalse(self.window.todo_button.isHidden())
        dialog = project_dialog.show_todos(self.window)
        self.addCleanup(dialog.close)
        self.wait(dialog.todos.scan.thread)
        row = dialog.todos.tree.topLevelItem(0)
        self.assertEqual([row.text(n) for n in range(5)], ["tool", "main.py", "2", "TODO", "TODO here"])
        with mock.patch.object(actions, "open_in_editor") as opened:
            dialog.todos.open(row)
        key, path, line = opened.call_args[0][1:4]
        self.assertEqual((key, Path(path).name, line), ("tool", "main.py", 2))
        Path(path).unlink()
        with mock.patch.object(actions, "open_in_editor") as opened, \
                mock.patch.object(project_dialog.QMessageBox, "warning") as warned:
            dialog.todos.open(row)
        opened.assert_not_called()
        warned.assert_called_once()

    def test_home_view_has_fallbacks(self):
        dialog = project_dialog.show_home(self.window, "tool")
        self.addCleanup(dialog.close)
        self.wait(dialog.thread)
        self.wait(dialog.todos.scan.thread)
        self.assertEqual([dialog.tabs.tabText(n) for n in range(dialog.tabs.count())],
                         ["Vue d’ensemble", "README", "pyproject.toml", "TODO et FIXME"])
        self.assertIn("pas un dépôt", project_dialog.git_text(None))


class ProjectWindowTests(Settings):
    def window(self, plain):
        folder = self.base / "tool"
        write(folder / "src/main.py", "x = 1\n# TODO here\n")
        touch(self.base / "data" / "index.json", "{}")  # as run_project prepares it
        (self.base / "data" / "bibliothèque").mkdir()
        workspaces.enter_project(folder, self.base / "data")
        self.addCleanup(setattr, workspaces, "PROJECT", None)
        workspaces.PROJECT["plain"] = plain
        window = app.open_window(self.base / "data")
        self.addCleanup(window.db.close)
        self.addCleanup(dispose, window)
        return window

    def test_the_window_of_a_project_lists_its_todos_and_opens_them(self):
        window = self.window(False)
        self.assertFalse(window.todo_button.isHidden())
        dialog = project_dialog.show_todos(window)
        self.addCleanup(dialog.close)
        dialog.todos.scan.thread.join(30)
        dialog.todos.finished()
        row = dialog.todos.tree.topLevelItem(0)
        self.assertEqual([row.text(n) for n in range(5)], ["tool", "src/main.py", "2", "TODO", "TODO here"])
        with mock.patch.object(window, "open_with_system") as system, \
                mock.patch.object(actions.routes, "detect_apps", return_value=[]), \
                mock.patch.object(actions.route_dialogs, "load", return_value={}):
            dialog.todos.open(row)
        opened = system.call_args[0][0]
        self.assertEqual((opened["kind"], opened["path"].name), ("code", "main.py"))

    def test_the_window_of_a_plain_folder_has_no_todo_button(self):
        self.assertTrue(self.window(True).todo_button.isHidden())


if __name__ == "__main__":
    unittest.main()
