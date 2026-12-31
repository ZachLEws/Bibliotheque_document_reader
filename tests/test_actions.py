# Path from repository root: tests/test_actions.py
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMenu, QPlainTextEdit, QTableWidget, QTextBrowser

from bureau import actions, app, exports, printing, quickview, route_dialogs, routes, workspaces, reveal
from dispose import dispose


def widgets(widget, kind):
    return ([widget] if isinstance(widget, kind) else []) + widget.findChildren(kind)


class LibraryTests(unittest.TestCase):
    """The real window on a mixed folder, with settings and cache in a temporary place."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        cls.folder = folder = Path(os.path.realpath(temp.name))
        cls.root, cls.lib = folder / "root", folder / "root" / "bibliothèque"
        cls.lib.mkdir(parents=True)
        (cls.root / "index.json").write_text("{}", encoding="utf-8")
        (cls.root / "modifications.json").write_text(json.dumps(
            {"data.csv": {"title": "Notes du groupe", "tags": ["urgent"], "notes": "à revoir"}}), encoding="utf-8")
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "cucumber")
            pdf.save(cls.lib / "lesson.pdf")
        image = QImage(40, 20, QImage.Format_RGB32)
        image.fill(0xff0000)
        image.save(str(cls.lib / "photo.png"))
        files = {"data.csv": "a;b\n1;2\n", "list.json": '[{"a": 1}, {"b": 2}]', "notes.md": "# Title\n\ntext",
                 "movie.mp4": "x", "code/pyproject.toml": "", "code/README.md": "# Read me",
                 "code/main.py": "print(1)"}
        for name, text in files.items():
            (cls.lib / name).parent.mkdir(exist_ok=True)
            (cls.lib / name).write_text(text, encoding="utf-8")

        def store(name):
            return QSettings(str(folder / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda root: folder / "cache"),
                                    (route_dialogs, "store", lambda: store("apps"))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        cls.window = app.Library(cls.root)
        cls.addClassCleanup(dispose, cls.window)

    def doc(self, key):
        return self.window.docs[self.window.number[key]]

    def menu(self, key):
        menu = QMenu()
        i = self.window.number[key]
        actions.add_actions(menu, self.window, i, [i], self.window)
        return menu, {a.text().split("\t")[0]: a for a in menu.actions()}

    def test_previews_never_give_other_files_to_the_pdf_code(self):
        real, opened = pymupdf.open, []

        def spy(*args, **kwargs):
            opened.extend(Path(a).suffix for a in args[:1])
            return real(*args, **kwargs)
        with mock.patch.object(quickview.pymupdf, "open", spy):
            for key in ("data.csv", "list.json", "notes.md", "movie.mp4", "photo.png", "code"):
                self.assertIsNotNone(quickview.body(self.doc(key)))
                self.assertTrue(self.window.preview_widget(self.doc(key), "")[1])
        self.assertEqual(opened, [])

    def test_content_by_format(self):
        table = widgets(quickview.body(self.doc("data.csv")), QTableWidget)[0]
        self.assertEqual((table.rowCount(), table.columnCount(), table.item(0, 1).text()), (1, 2, "2"))
        self.assertEqual(table.horizontalHeaderItem(1).text(), "b")
        table = widgets(quickview.body(self.doc("list.json")), QTableWidget)[0]
        self.assertEqual([table.horizontalHeaderItem(n).text() for n in range(2)], ["a", "b"])
        for key, text in (("notes.md", "Title"), ("code", "Read me")):
            self.assertIn(text, widgets(quickview.body(self.doc(key)), QTextBrowser)[0].toPlainText())
        key = next(k for k in self.window.number if k.endswith(".csv"))
        self.assertEqual(widgets(quickview.body(self.doc(key)), QPlainTextEdit), [])
        picture = widgets(quickview.body(self.doc("photo.png")), quickview.Pictures)[0]
        before = picture.scale
        picture.zoom(before * 2)
        self.assertGreater(picture.scale, before)

    def test_overrides_are_shown(self):
        details = quickview.details(self.doc("data.csv"))
        for text in (str(self.doc("data.csv")["path"]), "Modifié le", "urgent", "à revoir"):
            self.assertIn(text, details)
        dialog = actions.quick_preview(self.window, "data.csv")
        self.assertIn("Notes du groupe", dialog.windowTitle())
        dialog.close()

    def test_menu_actions_and_copy_path(self):
        _, found = self.menu("notes.md")
        self.assertEqual(list(found), ["Ouvrir", "Aperçu rapide", "Lire sans distraction", "Modifier le texte", "Ouvrir avec…", "Comparer avec…", reveal.title(), "Copier le chemin"])
        found["Copier le chemin"].trigger()
        self.assertEqual(QApplication.clipboard().text(), str(self.doc("notes.md")["path"]))
        _, found = self.menu("code")  # a project has its own entries
        self.assertNotIn("Ouvrir avec…", found)

    def test_open_with_once_does_not_change_the_saved_choice(self):
        editor = {**routes.SYSTEM, "program": sys.executable, "args": ["{file}"]}
        with mock.patch.object(route_dialogs, "choose", return_value=(editor, False)), \
                mock.patch.object(route_dialogs.routes, "launch") as launch, \
                mock.patch.object(route_dialogs, "watch"):
            actions.open_with(self.window, self.window.number["notes.md"])
        launch.assert_called_once()
        self.assertEqual(route_dialogs.load(), {})

    def test_project_or_file_only(self):
        source = self.lib / "code" / "main.py"  # listed as in a project window
        doc = {"path": source, "kind": "code", "source": "", "key": "main"}
        editor = {**routes.SYSTEM, "program": sys.executable, "args": ["{file}"],
                  "project_args": ["{project_root}", "{file}"]}
        route_dialogs.save([".py"], editor)
        self.addCleanup(route_dialogs.save, [".py"], None)
        with mock.patch.object(self.window, "docs", [doc]), mock.patch.object(self.window, "number", {"main": 0}), \
                mock.patch.object(self.window, "record_open"), mock.patch.object(route_dialogs, "watch"), \
                mock.patch.object(route_dialogs.routes, "launch") as launch:
            menu, found = self.menu("main")
            found["Ouvrir le projet « code »"].trigger()
            found["Ouvrir seulement le fichier"].trigger()
        self.assertEqual([(c[0][2], c[0][4]) for c in launch.call_args_list],
                         [(self.lib / "code", True), (self.lib / "code", False)])

    def test_space_in_the_planner_opens_the_preview(self):
        self.window.show_planner()
        planner = self.window.planner_window
        self.addCleanup(planner.close)
        items = planner.lists[0]
        planner.place(["notes.md"], None, 0, 0)
        items.setCurrentRow(0)
        items.preview()
        self.assertEqual(self.window.quick.key, "notes.md")
        self.window.quick.close()

    def test_print_converts_pictures_and_says_what_is_left_out(self):
        paths = [self.doc(k)["path"] for k in ("lesson.pdf", "photo.png", "code", "movie.mp4", "data.csv")]
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(printing.QMessageBox, "information") as told:
            made = printing.printable(None, [*paths, paths[1]], None, folder, "Impression")
            self.assertEqual(made[0], paths[0])
            self.assertEqual(made[1], made[2])  # a repeated picture is converted once
            self.assertEqual(len(made), 3)
            with pymupdf.open(made[1]) as pdf:
                self.assertEqual(len(pdf), 1)
                self.assertGreater(pdf[0].rect.width, pdf[0].rect.height)  # a wide picture: landscape
        message = told.call_args[0][2]
        for text in ("3 élément(s)", "code : projet", "movie.mp4 : format", "data.csv : LibreOffice requis"):
            self.assertIn(text, message)

    def test_export_writes_converted_pages_outside_the_library(self):
        target = self.folder / "out.pdf"
        with mock.patch.object(self.window, "selection", return_value=[self.doc(k)["path"] for k in ("lesson.pdf", "photo.png")]), \
                mock.patch.object(exports, "ask_pdf_options", return_value={}), \
                mock.patch.object(exports.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.window.export()
        with pymupdf.open(target) as pdf:
            self.assertEqual(len(pdf), 2)


if __name__ == "__main__":
    unittest.main()
