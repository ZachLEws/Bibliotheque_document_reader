# Path from repository root: tests/test_first_run.py
import hashlib
import re
import socket
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

import pymupdf
from PySide6.QtWidgets import QDialog, QLabel

from bureau import app, cards, guide, modes, quickview, workspaces
from bureau.config import CFG
from bureau.indexing import OCR_READY, index_job, tesseract_status
from dispose import dispose

ROOT = Path(__file__).resolve().parent.parent


def without_tools():
    """A computer with no LibreOffice and no OCR language data."""
    return (mock.patch.object(cards, "find_office", return_value=None),
            mock.patch.object(pymupdf, "get_tessdata", side_effect=RuntimeError("not found")))


class FirstRunTests(Settings):
    def setUp(self):
        super().setUp()
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        for patcher in without_tools():
            patcher.start()
            self.addCleanup(patcher.stop)

    def welcome(self, preset="enseignant"):
        workspaces.save_spaces([preset], {})
        dialog = modes.welcome()
        self.addCleanup(dialog.deleteLater)
        return dialog

    def answer(self, result, scope=None):
        def run(dialog):
            if scope:
                dialog.scope.setCurrentIndex(dialog.scope.findData(scope))
            return result
        with mock.patch.object(QDialog, "exec", run):
            modes.onboard()

    def library(self):
        root = self.base / "root"
        (root / "bibliothèque").mkdir(parents=True, exist_ok=True)
        touch(root / "index.json", "{}")
        window = app.Library(root)
        self.addCleanup(dispose, window)
        return window

    def test_the_defaults(self):
        for preset, mode in (("enseignant", "teacher"), ("programmeur", "simple")):
            dialog = self.welcome(preset)
            self.assertEqual((dialog.choice.mode(), dialog.scope.currentData()), (mode, "library"))
        self.assertEqual([dialog.scope.itemData(n) for n in range(dialog.scope.count())], ["library", "documents"])

    def test_the_whole_user_folder_has_no_scope_to_choose(self):
        self.assertIsNone(self.welcome("utilisateur").scope)

    def test_the_scope_chosen_is_the_library_setting(self):
        workspaces.save_spaces(["enseignant"], {})
        self.answer(QDialog.Accepted, "documents")
        with mock.patch.object(app.Library, "start_source_scan"):
            self.library()
        self.assertEqual(CFG["scope"], "documents")

    def test_closing_keeps_everything_shown_and_the_library_only(self):
        workspaces.save_spaces(["enseignant"], {})
        self.answer(QDialog.Rejected, "documents")
        self.assertEqual(modes.CURRENT["mode"], "advanced")
        self.library()
        self.assertEqual(CFG["scope"], "library")

    def test_missing_tools_are_named_with_their_setup(self):
        self.assertNotEqual(tesseract_status(), OCR_READY)
        self.assertIn("LibreOffice", guide.summary())
        self.assertIn("Tesseract", guide.summary())
        page = guide.html()
        for expected in ("absent", "libreoffice.org", "brew install tesseract", "Sans lui"):
            self.assertIn(expected, page)
        shown = " ".join(label.text() for label in self.welcome().findChildren(QLabel))
        self.assertIn(guide.summary(), shown)

    def test_installed_tools_need_no_setup(self):
        with mock.patch.object(cards, "find_office", return_value="soffice"), \
                mock.patch.object(guide, "tesseract_status", return_value=OCR_READY), \
                mock.patch.object(guide, "find_spec", return_value=True):
            self.assertIn("sont installés", guide.summary())
            self.assertNotIn("Sans lui", guide.html())

    def test_what_is_searched_depends_on_the_workspace(self):
        workspaces.save_spaces(["enseignant"], {})
        self.assertIn("<b>PDF</b>", guide.content_search())
        workspaces.save_spaces(["programmeur"], {})
        self.assertIn("bureautiques", guide.content_search())

    def test_an_empty_library_says_how_to_fill_it(self):
        window = self.library()
        self.assertIn("Ajouter des fichiers", window.empty.text())


class SafetyTests(Settings):
    """Indexing and preview read the files and nothing else, with no tools and no network."""
    def setUp(self):
        super().setUp()
        for patcher in (*without_tools(),
                        mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network used"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def files(self):
        folder = self.base / "sources"
        folder.mkdir()
        (folder / "notes.txt").write_bytes("préambule\r\n".encode("cp1252"))
        (folder / "data.csv").write_bytes(b"a,b\n1,2\n")
        with zipfile.ZipFile(folder / "letter.docx", "w") as archive:
            archive.writestr("word/document.xml", "<w:p>bonjour</w:p>")
        with pymupdf.open() as pdf:  # a scan: a picture and no text
            page = pdf.new_page()
            picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
            picture.clear_with(255)
            page.insert_image(page.rect, pixmap=picture)
            pdf.save(folder / "scan.pdf")
        (folder / "broken.pdf").write_bytes(b"not a pdf")
        return folder

    def test_sources_are_never_changed(self):
        folder = self.files()

        def state():
            return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in folder.iterdir()}
        before = state()
        root = self.base / "root"
        (root / "bibliothèque").mkdir(parents=True)
        touch(root / "index.json", "{}")
        window = app.Library(root)  # creates the index database
        self.addCleanup(dispose, window)
        results = {}
        for path in sorted(folder.iterdir()):
            results[path.name] = index_job(str(path), str(window.cache / "library.db"), path.name, None)[1]
            kind = "pdf" if path.suffix == ".pdf" else "document"
            quickview.body({"path": path, "kind": kind}).deleteLater()
        self.assertEqual(results["scan.pdf"], [""])  # no OCR: indexed without text, no error
        self.assertIn("bonjour", results["letter.docx"][0])
        self.assertIsNone(results["broken.pdf"])
        self.assertEqual(state(), before)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(before))

    def test_no_module_reaches_the_network(self):
        online = re.compile(r"^\s*(import|from)\s+(urllib\.request|http\.client|requests|socket|ftplib|smtplib)\b|QNetwork",
                            re.MULTILINE)
        found = [p.name for p in (ROOT / "bureau").glob("*.py") if online.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
