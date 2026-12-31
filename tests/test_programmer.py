# Path from repository root: tests/test_programmer.py
import json
import os
import time
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMenu, QTabWidget

from bureau import actions, app, filters, programmer, quickview, route_dialogs, routes, workspaces
from bureau.config import CFG
from bureau.constants import LEVELS, SUBJECT_COLORS
from dispose import dispose


def age(folder, days):
    """Make a folder and all it holds look unchanged for this long."""
    stamp = time.time() - days * 86400
    for path in (*folder.rglob("*"), folder):
        os.utime(path, (stamp, stamp))


class ProgrammerTests(Settings):
    def setUp(self):
        super().setUp()
        self.root = self.base / "library"
        self.lib = self.root / "bibliothèque"
        touch(self.lib / "web" / "package.json", '{"dependencies": {"react": "1"}}')
        touch(self.lib / "web" / "README.md", "# Web\n\nShows the kumquat harvest.")
        touch(self.lib / "web" / "src" / "main.js")
        for name in ("old", "paused"):
            touch(self.lib / name / "pyproject.toml", 'dependencies = ["django"]')
            touch(self.lib / name / "app.py")
        for name in ("tool.py", "settings.yaml", "journal.log", "notes.md"):
            touch(self.lib / name, "papaya")
        (self.root / "index.json").write_text("{}", encoding="utf-8")
        (self.root / "modifications.json").write_text(json.dumps({"paused": {"tags": ["En pause"]}}), encoding="utf-8")
        age(self.lib / "old", 100)
        age(self.lib / "paused", 30)
        patcher = mock.patch.object(route_dialogs, "store",
                                    lambda: QSettings(str(self.base / "apps.ini"), QSettings.IniFormat))
        patcher.start()
        self.addCleanup(patcher.stop)
        workspaces.save_spaces(["enseignant", "programmeur"], {})

    def open_space(self, space="programmeur"):
        workspaces.registry().setValue("current", space)
        window = app.Library(self.root)
        self.addCleanup(dispose, window)
        return window

    def found_projects(self, window):
        window.project_scan.thread.join(30)
        window.poll_projects()
        return sorted(d["title"] for d in window.docs if d["kind"] == "project" and d["source"])

    def test_projects_of_the_user_folder_are_listed_where_they_are(self):
        home = self.base / "home"
        touch(home / "code" / "site" / "package.json", "{}")
        touch(home / "code" / "site" / "src" / "main.js")
        touch(home / "Documents" / "school" / "tp" / ".git" / "HEAD")
        touch(home / "notes.txt")
        for hidden in ("AppData/cache", "steamapps/game", "code/site/node_modules/dep"):
            touch(home / hidden / "package.json", "{}")
        before = sorted(home.rglob("*"))
        window = self.open_space()
        self.assertEqual(self.found_projects(window), ["site", "tp"])
        key = (home / "code" / "site").resolve().as_posix()
        self.assertEqual(window.docs[window.number[key]]["levels"], ["Projets"])
        self.assertEqual(sorted(home.rglob("*")), before)
        dispose(window)
        again = self.open_space()  # the last result shows before the new search ends
        self.assertIn(key, again.number)
        self.assertEqual(self.found_projects(again), ["site", "tp"])
        (home / "code" / "site" / "package.json").unlink()
        again.start_project_scan()
        self.assertEqual(self.found_projects(again), ["tp"])

    def test_other_workspaces_do_not_search_for_projects(self):
        touch(self.base / "home" / "site" / "package.json", "{}")
        window = self.open_space("enseignant")
        self.assertIsNone(window.project_scan)
        self.assertNotIn("site", [d["title"] for d in window.docs])

    def index(self, window):
        until = time.monotonic() + 30
        while window.jobs and time.monotonic() < until:
            time.sleep(0.05)
            window.collect()

    def shown(self, window):
        window.refresh()
        return [window.docs[i]["key"] for i in window.shown_ids]

    def view(self, window, name):
        window.filters.set_state({"smart": name})
        return sorted(self.shown(window))

    def menu(self, window, key):
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        i = window.number[key]
        actions.add_actions(menu, window, i, [i], window)
        return menu, {a.text(): a for a in menu.actions()}

    def test_the_preset_has_its_groups_tags_and_marks(self):
        self.open_space()
        for level in ("Projets", "Scripts & Outils", "Configuration", "autres"):
            self.assertIn(level, LEVELS)
        self.assertIn("application", SUBJECT_COLORS)
        self.assertEqual(filters.marks(), ["Actif", "En pause", "Terminé"])

    def test_switching_workspaces_leaks_nothing(self):
        teacher = self.open_space("enseignant")
        before = list(LEVELS), dict(SUBJECT_COLORS), filters.marks()
        teacher.views = {"mine": {"query": "x", **teacher.filters.state()}}
        teacher.save_state()
        saved = workspaces.store_for().value("views")
        dispose(teacher)

        window = self.open_space()
        window.set_setting("categories", {"marks": ["Urgent"], "subjects": ["rust"]})
        window.filters.toggle_smart("loose")
        dispose(window)

        teacher = self.open_space("enseignant")
        self.assertEqual((list(LEVELS), dict(SUBJECT_COLORS), filters.marks()), before)
        self.assertEqual(CFG["categories"], {})
        self.assertEqual(teacher.filters.smart, "")
        self.assertEqual(workspaces.store_for().value("views"), saved)
        self.assertNotIn("smart", teacher.filters.state())
        teacher.filters.set_state({"smart": "loose"})  # such as a restored programmer view
        self.assertEqual(teacher.filters.smart, "")
        self.assertNotIn("Ouvrir la racine du projet dans l’éditeur", self.menu(teacher, "web")[1])
        self.assertFalse(teacher.readable(teacher.docs[teacher.number["web"]]))
        self.assertFalse(teacher.readable(teacher.docs[teacher.number["tool.py"]]))

    def test_smart_views(self):
        window = self.open_space()
        self.assertEqual(self.view(window, "active"), ["web"])
        self.assertEqual(self.view(window, "recent"), ["web"])
        self.assertEqual(self.view(window, "loose"), ["settings.yaml", "tool.py"])
        window.set_mark([window.number["old"]], "Actif", True, window)
        self.assertEqual(self.view(window, "active"), ["old", "web"])
        touch(self.lib / "old" / "deep" / "er" / "new.py")  # does not touch the project folder
        window.changes.clear()
        self.assertEqual(self.view(window, "recent"), ["old", "web"])

    def test_a_saved_view_keeps_its_smart_view(self):
        window = self.open_space()
        window.filters.toggle_smart("loose")
        with mock.patch.object(filters.QInputDialog, "getText", return_value=("loose", True)):
            window.filters.save_view()
        window.clear()
        window.apply_backup(app.read_backup(window.backup_data()), False)
        window.filters.apply_view("loose")
        self.assertEqual(sorted(self.shown(window)), ["settings.yaml", "tool.py"])

    def test_readmes_manifests_files_and_languages_are_searchable(self):
        window = self.open_space()
        self.index(window)
        for query, expected in (("kumquat", ["web"]), ("react", ["web"]), ("django", ["old", "paused"]),
                                ("papaya", ["journal.log", "notes.md", "settings.yaml", "tool.py"])):
            window.search.setText(query)
            self.assertEqual(sorted(self.shown(window)), expected, query)

        readme = self.lib / "web" / "README.md"
        touch(readme, "Now about rambutan.")
        later = time.time() + 5
        os.utime(readme, (later, later))
        window.check_folder()
        self.index(window)
        window.search.setText("rambutan")
        self.assertEqual(self.shown(window), ["web"])

    def test_preview_has_the_readme_and_manifests(self):
        window = self.open_space()
        widget = quickview.body(window.docs[window.number["web"]])
        self.addCleanup(widget.deleteLater)
        self.assertIsInstance(widget, QTabWidget)
        self.assertEqual([widget.tabText(n) for n in range(widget.count())], ["README.md", "package.json"])

    def test_project_root_and_file_only_actions_use_the_chosen_application(self):
        window = self.open_space()
        route = {**routes.SYSTEM, "program": "editor", "args": ["{file}"], "project_args": ["{project_root}", "{file}"],
                 "project": "file"}
        route_dialogs.save([".md", ".json"], route)
        launched = []

        def launch(route_, file, root, line=1, use_project=False):
            launched.append((file.name, root.name, use_project))
            return mock.Mock(poll=lambda: 0)
        menu, found = self.menu(window, "web")
        with mock.patch.object(route_dialogs.routes, "launch", launch):
            found["Ouvrir la racine du projet dans l’éditeur"].trigger()
            single = found["Ouvrir un fichier seulement"].menu()
            {a.text(): a for a in single.actions()}["package.json"].trigger()
        self.assertEqual(launched, [("README.md", "web", True), ("package.json", "web", False)])


if __name__ == "__main__":
    unittest.main()
