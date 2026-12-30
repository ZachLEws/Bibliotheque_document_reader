# Path from repository root: tests/test_files.py
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from bureau import app, filetypes, lifecycle, printing, route_dialogs, workspaces
from dispose import dispose


def touch(path, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class DetectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Path(temp.name)

    def test_formats(self):
        for name, kind in (("a.PDF", "pdf"), ("a.docx", "document"), ("a.odp", "presentation"), ("a.csv", "spreadsheet"),
                           ("a.JPG", "image"), ("a.py", "code"), ("a.md", "code"), ("a.tar.gz", "archive"),
                           ("a.mp4", "video"), ("a.flac", "audio")):
            self.assertEqual(filetypes.kind_of(name), kind, name)
        for name in ("a.exe", "noextension", "._a.pdf", "~$a.docx", ".env.json", "desktop.ini", "a.tmp"):
            self.assertIsNone(filetypes.kind_of(name), name)
        self.assertEqual(filetypes.kind_of(".hidden.pdf"), "pdf")

    def test_each_marker_makes_one_project_entry(self):
        markers = (".git/HEAD", "pyproject.toml", "package.json", "Cargo.toml", "go.mod", ".vscode/settings.json", "App.sln")
        for n, marker in enumerate(markers):
            touch(self.lib / f"p{n}" / marker)
            touch(self.lib / f"p{n}" / "src" / "main.py")
        found = filetypes.scan(self.lib)
        self.assertEqual(sorted(found), [f"p{n}" for n in range(len(markers))])
        self.assertEqual({value[3] for value in found.values()}, {filetypes.PROJECT})

    def test_loose_files_exclusions_and_nesting(self):
        for name in ("loose.pdf", "notes.txt", "course/lesson.docx", "course/site/package.json",
                     "node_modules/pkg/package.json", ".venv/x.py", "venv/x.py", "__pycache__/x.py", "dist/x.zip",
                     "build/x.pdf", ".pytest_cache/x.txt", ".git/config.txt", "course/build/x.pdf"):
            touch(self.lib / name)
        found = filetypes.scan(self.lib)
        self.assertEqual(sorted(found), ["course/lesson.docx", "course/site", "loose.pdf", "notes.txt"])

    def test_library_folder_is_never_a_project(self):
        touch(self.lib / "package.json")
        self.assertEqual(filetypes.scan(self.lib)["package.json"][3], "code")

    def test_unreadable_folder_is_reported_not_fatal(self):
        touch(self.lib / "locked" / "a.txt")
        touch(self.lib / "b.txt")
        real, problems = os.scandir, []

        def scandir(path):
            if Path(path).name == "locked":
                raise PermissionError("no")
            return real(path)
        with mock.patch("os.scandir", scandir):
            found = filetypes.scan(self.lib, lambda path, error: problems.append(path))
        self.assertEqual(list(found), ["b.txt"])
        self.assertEqual([Path(p).name for p in problems], ["locked"])


class LibraryTests(unittest.TestCase):
    """The real window on a mixed folder, with settings and cache in a temporary place."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        cls.root, lib = folder / "root", folder / "root" / "bibliothèque"
        lib.mkdir(parents=True)
        (cls.root / "index.json").write_text(json.dumps(
            {"x": {"fichiers": ["lesson.pdf"], "niveaux": ["primaire_1"], "matieres": ["français"]}}), encoding="utf-8")
        (cls.root / "modifications.json").write_text(json.dumps({"lesson.pdf": {"tags": ["old"]}}), encoding="utf-8")
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "cucumber")
            pdf.save(lib / "lesson.pdf")
        for name in ("lesson.docx", "photo.png", "script.py", "tool/pyproject.toml", "sub/lesson.pdf"):
            touch(lib / name)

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
        silent = mock.patch.dict(app.CFG, {"ask_app": False})  # no "which application?" dialog
        silent.start()
        cls.addClassCleanup(silent.stop)

    def doc(self, key):
        return self.window.docs[self.window.number[key]]

    def test_entries_keys_and_existing_metadata(self):
        self.assertEqual(sorted(self.window.number),
                         ["lesson.docx", "lesson.pdf", "photo.png", "script.py", "sub/lesson.pdf", "tool"])
        self.assertEqual(self.doc("tool")["kind"], "project")
        self.assertEqual(self.doc("lesson.pdf")["levels"], ["primaire_1"])
        self.assertEqual(self.doc("lesson.pdf")["tags"], ["old"])
        # the cover cache keeps its old name, and same-named entries do not share one
        d = self.doc("lesson.pdf")
        self.assertEqual(d["png"].name, f"lesson.{d['mtime']}.png")
        self.assertEqual(len({d["png"] for d in self.window.docs}), len(self.window.docs))

    def test_only_pdfs_are_indexed_and_converted_as_pdfs(self):
        self.assertEqual(sorted(self.window.jobs.keys() | {r[0] for r in self.window.db.execute("SELECT name FROM files")}),
                         ["lesson.pdf", "sub/lesson.pdf"])
        for d in self.window.docs:
            if d["kind"] != "pdf":
                self.window.thumbnail(d)
                self.assertNotEqual(self.window.queue.get(d["png"], (None, None))[1], "pdf")

    def test_non_pdf_open_and_preview_avoid_pdf_code(self):
        with mock.patch.object(app, "Viewer") as viewer, mock.patch.object(app.pymupdf, "open") as opened, \
                mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as url, \
                mock.patch.object(app.subprocess, "Popen") as window:
            for key in ("lesson.docx", "photo.png", "tool"):
                self.window.open_document(self.window.number[key])
                self.assertTrue(self.window.preview_widget(self.doc(key), "")[1])
        viewer.assert_not_called()
        opened.assert_not_called()
        self.assertEqual(url.call_count, 2)
        window.assert_called_once()  # the project opens in a window of its own

    def test_script_is_not_run(self):
        with mock.patch.object(app.QMessageBox, "question", return_value=QMessageBox.Yes), \
                mock.patch.object(app.QDesktopServices, "openUrl", return_value=True) as url:
            self.window.open_document(self.window.number["script.py"])
        self.assertEqual(Path(url.call_args[0][0].toLocalFile()).name, "bibliothèque")

    def test_print_and_tools_skip_other_entries(self):
        paths = [d["path"] for d in self.window.docs]
        with mock.patch.object(printing.QMessageBox, "information") as told, \
                mock.patch.object(printing, "Preview") as preview:
            self.window.print_paths(paths)
            self.assertEqual(sorted(p.name for p in preview.call_args[0][1]), ["lesson.pdf", "lesson.pdf"])
            others = sum(d["kind"] != "pdf" for d in self.window.docs)
            self.assertTrue(told.call_args[0][2].startswith(f"{others} "))
            preview.reset_mock()
            self.window.print_paths([self.doc("tool")["path"]])
            preview.assert_not_called()
        with mock.patch.object(lifecycle.QMessageBox, "information") as told, \
                mock.patch.object(lifecycle.pymupdf, "open") as opened:
            lifecycle.tools(self.window, self.window.number["photo.png"])
        told.assert_called_once()
        opened.assert_not_called()

    def test_zip_keeps_pdfs_only(self):
        target = str(self.root / "list.zip")
        with mock.patch.object(app.QMessageBox, "information"):
            self.window.write_zip(target, "list", ["lesson.pdf", "tool", "photo.png"], {}, self.window)
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(sorted(archive.namelist()), ["liste.json", "pdf/lesson.pdf"])

    def test_editing_a_project_saves_metadata_under_its_own_key(self):
        before = (self.root / "modifications.json").read_text(encoding="utf-8")
        self.addCleanup((self.root / "modifications.json").write_text, before, encoding="utf-8")
        with mock.patch.object(app.QDialog, "exec", return_value=app.QDialog.Accepted), \
                mock.patch.object(app.QPdfDocument, "load") as load:
            self.window.edit_document(self.window.number["tool"])
        load.assert_not_called()
        saved = json.loads((self.root / "modifications.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["lesson.pdf"], {"tags": ["old"]})
        self.assertEqual(saved["tool"]["title"], "tool")

    def test_import_accepts_supported_files_only(self):
        with tempfile.TemporaryDirectory() as folder:
            sheet, program = Path(folder) / "marks.csv", Path(folder) / "setup.exe"
            touch(sheet)
            touch(program)
            added, skipped = self.window.import_files([sheet, program], ["autres"], ["autres"])
        self.addCleanup(lambda: (self.window.lib / "marks.csv").unlink(missing_ok=True))
        self.assertEqual(added, ["marks.csv"])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(self.doc("marks.csv")["kind"], "spreadsheet")


if __name__ == "__main__":
    unittest.main()
