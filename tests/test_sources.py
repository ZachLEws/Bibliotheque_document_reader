# Path from repository root: tests/test_sources.py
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
from PySide6.QtWidgets import QApplication

from bureau import app, filetypes, sources, workspaces
from dispose import dispose
from bureau.config import CFG


def touch(path, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def pdf(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        document.save(path)


def finished(scan):
    scan.thread.join(30)
    return scan


class RootTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(sources.canonical(temp.name))
        self.data = self.base / "docs" / "Bibliotheque"
        self.library = self.data / "bibliothèque"
        self.library.mkdir(parents=True)

    def roots(self, scope, extra=()):
        return sources.resolve_roots(scope, list(extra), self.data, self.library)

    def scan(self, *folders, skip=()):
        roots = self.roots("custom", [str(f) for f in folders])
        return finished(sources.SourceScan(roots, self.library, [self.data, *skip]).start())  # as the app does

    def names(self, scan):
        return sorted(Path(key).relative_to(self.base).as_posix() for key in scan.found)

    def test_default_scope_adds_nothing(self):
        self.assertEqual(self.roots("library", [str(self.base)]), [])

    def test_standard_folders_scope(self):
        folders = [str(self.base / "docs"), str(self.base / "desktop")]
        with mock.patch.object(sources, "standard_folders", return_value=folders):
            self.assertEqual(sorted(self.roots("documents")), sorted(folders))

    def test_roots_are_canonical_and_unique(self):
        docs = self.base / "docs"
        written = [str(docs), str(docs) + os.sep, str(docs / "Bibliotheque" / ".."), "", str(self.library),
                   str(self.data)]
        self.assertEqual(self.roots("custom", written), [str(docs)])

    def test_overlapping_roots_list_each_file_once(self):
        touch(self.base / "docs" / "a.txt")
        touch(self.base / "docs" / "sub" / "b.txt")
        touch(self.library / "mine.txt")
        touch(self.data / "notes.json")  # the library's own data
        scan = self.scan(self.base / "docs", self.base / "docs" / "sub")
        self.assertEqual(self.names(scan), ["docs/a.txt", "docs/sub/b.txt"])
        self.assertEqual(scan.found[(self.base / "docs/sub/b.txt").as_posix()][4], str(self.base / "docs" / "sub"))

    def test_broad_scan_skips_noise_and_keeps_projects(self):
        root = self.base / "broad"
        for name in ("keep.pdf", ".secret.pdf", "draft.txt~", "~$open.docx", "download.pdf.part", "AppData/a.txt",
                     "Temp/a.txt", "cache/a.txt", "node_modules/a.txt", ".config/a.txt", "code/app/go.mod"):
            touch(root / name)
        self.assertEqual(self.names(self.scan(root)), ["broad/code/app", "broad/keep.pdf"])

    @unittest.skipUnless(os.name == "nt", "Windows file attribute")
    def test_hidden_attribute_is_skipped(self):
        import ctypes
        touch(self.base / "broad" / "hidden.txt")
        ctypes.windll.kernel32.SetFileAttributesW(str(self.base / "broad" / "hidden.txt"), 2)
        self.assertEqual(self.names(self.scan(self.base / "broad")), [])

    def test_skipped_folders_are_not_entered(self):
        touch(self.base / "broad" / "other-workspace" / "private.txt")
        scan = self.scan(self.base / "broad", skip=[self.base / "broad" / "other-workspace"])
        self.assertEqual(self.names(scan), [])

    def test_failures_are_recorded_and_the_rest_is_scanned(self):
        touch(self.base / "one" / "locked" / "a.txt")
        touch(self.base / "one" / "b.txt")
        real = os.scandir

        def scandir(path):
            if Path(path).name == "locked":
                raise PermissionError("denied")
            return real(path)
        with mock.patch("os.scandir", scandir):
            scan = self.scan(self.base / "one", self.base / "not-there")
        self.assertEqual(self.names(scan), ["one/b.txt"])
        self.assertEqual(sorted(Path(p).name for p, _ in scan.errors), ["locked", "not-there"])
        # nothing unreadable or unavailable is ever reported as deleted
        self.assertFalse(scan.confirmed_missing((self.base / "one/locked/a.txt").as_posix()))
        self.assertFalse(scan.confirmed_missing((self.base / "not-there/a.txt").as_posix()))
        self.assertTrue(scan.confirmed_missing((self.base / "one/gone.txt").as_posix()))

    def test_cancelled_scan_confirms_nothing(self):
        touch(self.base / "one" / "a.txt")
        scan = sources.SourceScan(self.roots("custom", [str(self.base / "one")]), self.library)
        scan.cancel()
        finished(scan.start())
        self.assertEqual((scan.found, scan.done), ({}, []))
        self.assertFalse(scan.confirmed_missing((self.base / "one/a.txt").as_posix()))


class ScopeSwitchTests(unittest.TestCase):
    def test_switching_scope_keeps_files_index_and_metadata(self):
        QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        base = Path(sources.canonical(temp.name))
        root, extra = base / "root", base / "extra"
        pdf(root / "bibliothèque" / "mine.pdf", "cucumber")
        pdf(extra / "outside.pdf", "tomato")
        (root / "index.json").write_text("{}", encoding="utf-8")
        outside = (extra / "outside.pdf").as_posix()
        edits = json.dumps({outside: {"tags": ["kept"]}})
        (root / "modifications.json").write_text(edits, encoding="utf-8")

        def store(name):
            return QSettings(str(base / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda _: base / "cache")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        window = app.Library(root)
        self.addCleanup(dispose, window)

        def rows():
            return sorted(r[0] for r in window.db.execute("SELECT name FROM files"))

        def settle():
            if window.source_scan:
                finished(window.source_scan)
                window.poll_sources()
            for _, job, *_ in list(window.jobs.values()):
                job.result(60)
            window.collect()

        settle()
        self.assertEqual((list(window.number), rows()), (["mine.pdf"], ["mine.pdf"]))
        window.set_setting("folders", [str(extra)])
        window.set_setting("scope", "custom")
        settle()
        self.assertEqual(sorted(window.number), sorted(["mine.pdf", outside]))
        self.assertEqual(rows(), sorted(["mine.pdf", outside]))
        entry = window.docs[window.number[outside]]
        self.assertEqual((entry["source"], entry["tags"]), ("extra", ["kept"]))

        # a shared ZIP never carries a full path
        with mock.patch.object(app.QMessageBox, "information"):
            window.write_zip(str(base / "list.zip"), "list", ["mine.pdf", outside], {}, window)
        with zipfile.ZipFile(base / "list.zip") as archive:
            self.assertEqual(sorted(archive.namelist()), ["liste.json", "pdf/mine.pdf", "pdf/outside.pdf"])
            self.assertNotIn(base.name, archive.read("liste.json").decode("utf-8"))

        window.set_setting("scope", "library")
        settle()
        self.assertEqual(list(window.number), ["mine.pdf"])
        self.assertEqual(rows(), sorted(["mine.pdf", outside]))  # the index is kept
        self.assertTrue((extra / "outside.pdf").is_file())
        self.assertEqual((root / "modifications.json").read_text(encoding="utf-8"), edits)

        # only a finished scan that finds the file gone removes its index rows
        (extra / "outside.pdf").unlink()
        window.set_setting("scope", "custom")
        settle()
        self.assertEqual(rows(), ["mine.pdf"])
        self.assertEqual(CFG["folders"], [str(extra)])


if __name__ == "__main__":
    unittest.main()
