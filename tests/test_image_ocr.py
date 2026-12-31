# Path from repository root: tests/test_image_ocr.py
"""Text of images in the library search. Tesseract is replaced: it may not be installed."""
import hashlib
import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QLabel

from bureau import app, indexing, quickview, route_dialogs, workspaces
from bureau.config import CFG
from dispose import dispose

WORDS = [[0.1, 0.2, 0.3, 0.3, "Facture", "0.0"], [0.35, 0.2, 0.6, 0.3, "électricité", "0.0"],
         [0.1, 0.8, 0.3, 0.9, "Total", "1.0"]]


def picture(path, width=200, height=100, color="white"):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(color))
    image.save(str(path))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


class Now:
    """A pool that works at once, in this process, so that the replaced recognition is used."""
    def submit(self, function, *args):
        job = Future()
        job.set_result(function(*args))
        return job

    def shutdown(self, **_):
        pass

    _processes = {}


class JobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_text_and_positions_and_unchanged_files(self):
        picture(self.folder / "a.png")
        before = digest(self.folder / "a.png")
        with mock.patch.object(indexing, "recognise", return_value=WORDS) as read:
            found, pages, _ = indexing.index_job(str(self.folder / "a.png"), "", "a.png", None)
            self.assertEqual((list(pages), pages.words), (["Facture électricité\nTotal"], WORDS))
            again = indexing.index_job(str(self.folder / "a.png"), "", "a.png", found)
            self.assertEqual((again[1], read.call_count), ("same", 1))  # incremental
        with mock.patch.object(indexing, "recognise", return_value=[]):
            self.assertEqual(list(indexing.image_job(str(self.folder / "a.png"), None, False)[1]), [])
        self.assertEqual(digest(self.folder / "a.png"), before)

    def test_unreadable_and_large_images_are_not_recognised(self):
        (self.folder / "bad.png").write_bytes(b"not an image")
        (self.folder / "heavy.png").write_bytes(b"0" * 100)
        picture(self.folder / "wide.png", 300, 300)
        with mock.patch.object(indexing, "recognise") as read:
            self.assertIsNone(indexing.image_job(str(self.folder / "bad.png"), None, False)[1])
            with mock.patch.object(indexing, "IMAGE_BYTES", 50):
                self.assertIsNone(indexing.image_job(str(self.folder / "heavy.png"), None, False)[1])
            with mock.patch.object(indexing, "IMAGE_PIXELS", 300 * 299):
                self.assertIsNone(indexing.image_job(str(self.folder / "wide.png"), None, False)[1])
            read.assert_not_called()
        self.assertEqual(indexing.image_job(str(self.folder / "gone.png"), None, False), (None, None, False))

    def test_recognition_failure_and_picture_preparation(self):
        picture(self.folder / "a.png", 100, 50)
        with mock.patch.object(indexing, "recognise", side_effect=RuntimeError("no tessdata")):
            self.assertIsNone(indexing.image_job(str(self.folder / "a.png"), None, False)[1])
        self.assertEqual(indexing.load_image(self.folder / "a.png").width(), 200)  # small ones are enlarged
        with mock.patch.object(indexing, "IMAGE_SIDE", 40), mock.patch.object(indexing, "SMALL_SIDE", 0):
            self.assertEqual(indexing.load_image(self.folder / "a.png").width(), 40)
        see_through = QImage(20, 20, QImage.Format_ARGB32)
        see_through.fill(0)
        see_through.save(str(self.folder / "b.png"))
        self.assertEqual(indexing.load_image(self.folder / "b.png").pixelColor(0, 0), QColor("white"))

    def test_matching_regions(self):
        self.assertEqual(indexing.matching_regions(WORDS, [(["electricite"], False)]), [(0.35, 0.2, 0.6, 0.3)])
        self.assertEqual(len(indexing.matching_regions(WORDS, [(["facture", "electricite"], True)])), 2)
        self.assertEqual(indexing.matching_regions(WORDS, [(["absent"], False)]), [])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        folder = Path(os.path.realpath(temp.name))
        self.root, self.lib = folder / "root", folder / "root" / "bibliothèque"
        self.lib.mkdir(parents=True)
        (self.root / "index.json").write_text("{}", encoding="utf-8")
        picture(self.lib / "capture.png")
        self.tesseract = indexing.OCR_READY

        def store(name):
            return QSettings(str(folder / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda root: folder / "cache"),
                                    (app, "tesseract_status", lambda: self.tesseract),
                                    (app, "ProcessPoolExecutor", lambda *_: Now()),
                                    (route_dialogs, "store", lambda: store("apps")),
                                    (indexing, "recognise", lambda image: WORDS)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self):
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        self.window.collect()

    def rows(self, table, key="capture.png"):
        return self.window.db.execute(f"SELECT count(*) FROM {table} WHERE name=?", (key,)).fetchone()[0]

    def found(self, query):
        self.window.search.setText(query)
        self.window.refresh()
        return [self.window.docs[i]["key"] for i in self.window.shown_ids]

    def rescan(self):
        self.window.scan()
        self.window.collect()

    def messages(self, widget):
        return " ".join(x.text() for x in widget.findChildren(QLabel))

    def test_search_highlight_and_cleanup(self):
        before = digest(self.lib / "capture.png")
        self.open()
        self.assertEqual(self.found("electricite"), ["capture.png"])
        self.assertEqual(self.found("zucchini"), [])
        self.found("electricite")
        doc = self.window.docs[0]
        self.assertEqual(self.window.image_marks(doc), ((0.35, 0.2, 0.6, 0.3),))
        shown = quickview.body(doc, 400, marks=self.window.image_marks(doc))
        self.assertIn("surligné", self.messages(shown))
        painted = shown.findChild(quickview.Pictures).images[0].toImage()
        self.assertNotEqual(painted.pixelColor(95, 25), QColor("white"))  # inside the word
        self.assertEqual(painted.pixelColor(10, 90), QColor("white"))
        self.found("")
        self.assertEqual(self.window.image_marks(doc), ())
        self.assertEqual(digest(self.lib / "capture.png"), before)

        (self.lib / "capture.png").rename(self.lib / "renamed.png")
        self.window.follow(lambda key: "renamed.png" if key == "capture.png" else key)
        self.assertEqual((self.rows("regions"), self.rows("regions", "renamed.png")), (0, 1))
        (self.lib / "renamed.png").unlink()
        self.rescan()
        for table in ("files", "pages", "regions"):
            self.assertEqual(self.rows(table, "renamed.png"), 0, table)

    def test_a_changed_image_is_read_again_and_a_damaged_one_keeps_no_regions(self):
        self.open()
        with mock.patch.object(indexing, "recognise", lambda image: [[0, 0, 1, 1, "Nouveau", "0.0"]]):
            picture(self.lib / "capture.png", color="yellow")
            os.utime(self.lib / "capture.png", (1_900_000_000, 1_900_000_000))
            self.rescan()
        self.assertEqual((self.found("nouveau"), self.found("facture")), (["capture.png"], []))
        (self.lib / "capture.png").write_bytes(b"damaged")
        os.utime(self.lib / "capture.png", (1_950_000_000, 1_950_000_000))
        self.rescan()
        self.assertEqual(self.rows("regions"), 0)
        self.assertIn("illisible ou trop grand", self.window.image_note(self.window.docs[0]))
        self.assertIn("capture.png", self.window.incomplete_ocr())

    def test_without_tesseract_it_is_said_and_read_later(self):
        self.tesseract = "Tesseract introuvable."
        self.open()
        doc = self.window.docs[0]
        self.assertFalse(self.window.readable(doc))
        self.assertEqual((self.rows("files"), self.found("facture")), (0, []))
        self.assertEqual(self.found("capture"), ["capture.png"])  # still found by its name
        self.assertIn("Tesseract introuvable", self.window.image_note(doc))
        self.assertIn("capture.png", self.window.incomplete_ocr())
        content = self.window.preview_widget(doc, "")[0]
        self.assertIn("Tesseract introuvable", self.messages(content))
        self.window.ocr_status = indexing.OCR_READY  # as at the next start, once installed
        self.rescan()
        self.assertEqual(self.found("facture"), ["capture.png"])

    def test_ocr_turned_off(self):
        self.open()
        with mock.patch.dict(CFG, {"ocr": False}):
            self.assertIn("désactivée", self.window.image_note(self.window.docs[0]))
            self.rescan()
            self.assertEqual(self.found("facture"), ["capture.png"])  # what was read stays
            os.utime(self.lib / "capture.png", (1_900_000_000, 1_900_000_000))
            self.rescan()
            self.assertEqual((self.rows("files"), self.rows("regions"), self.found("facture")), (0, 0, []))


if __name__ == "__main__":
    unittest.main()
