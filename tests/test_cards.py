import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from bureau import app, cards, workspaces
from dispose import dispose
from bureau.constants import DOC, SIZE


def write(path, data=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return path


def picture(path, width, height):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor("red"))
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.save(str(path))
    return path


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.png = str(self.folder / "card.png")

    def test_images_are_reduced(self):
        self.assertTrue(cards.make_image(str(picture(self.folder / "wide.jpg", 3000, 1500)), self.png))
        made = QImage(self.png)
        self.assertEqual((made.width(), made.height()), (SIZE.width(), SIZE.width() // 2))

    def test_unreadable_images_give_no_picture(self):
        for path in (write(self.folder / "empty.png"), write(self.folder / "broken.jpg", "not a picture"),
                     write(self.folder / "empty.svg"), self.folder / "missing.png", self.folder):
            self.assertFalse(cards.make_image(str(path), self.png), path.name)
            self.assertFalse(os.path.exists(self.png))

    def test_office_failures_give_no_picture(self):
        source = write(self.folder / "lesson.docx", "text")
        self.assertFalse(cards.make_office(str(source), self.png, str(self.folder / "no-such-program")))
        with mock.patch.object(cards, "_run", return_value=True):  # success, but nothing written
            self.assertFalse(cards.make_office(str(source), self.png, "soffice"))
        with mock.patch.object(cards, "_run") as run:
            self.assertFalse(cards.make_office(str(write(self.folder / "empty.docx")), self.png, "soffice"))
        run.assert_not_called()

    def test_slow_converter_is_stopped(self):
        started = time.monotonic()
        self.assertFalse(cards._run([sys.executable, "-c", "import time; time.sleep(60)"], 1))
        self.assertLess(time.monotonic() - started, 30)

    def test_project_language_framework_and_readme(self):
        write(self.folder / "requirements.txt", "Flask==3.0\n")
        write(self.folder / "README.md", "# Title\n\n[![badge](x.png)](y)\n\nA **small** [site](http://x).\n\nMore.")
        self.assertEqual(cards.project_info(str(self.folder)),
                         {"language": "Python", "framework": "Flask", "readme": "A small site."})

    def test_project_without_manifest_or_with_a_broken_one(self):
        write(self.folder / "plain" / "src" / "main.rs")
        self.assertEqual(cards.project_info(str(self.folder / "plain"))["language"], "Rust")
        write(self.folder / "bad" / "package.json", "[1, 2")
        self.assertEqual(cards.project_info(str(self.folder / "bad"))["language"], "JavaScript")
        empty = {"language": "", "framework": "", "readme": ""}
        self.assertEqual(cards.project_info(str(self.folder / "missing")), empty)


class CardTests(unittest.TestCase):
    """Every kind of card painted by the real window, including files it cannot read."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        cls.root, lib = folder / "root", folder / "root" / "bibliothèque"
        lib.mkdir(parents=True)
        write(cls.root / "index.json", json.dumps({}))
        for name in ("empty.pdf", "empty.png", "empty.docx", "empty.xlsx", "data.zip", "film.mp4", "song.mp3",
                     "script.py", "config.toml", "slides.pptx", "gone.jpg", "tool/pyproject.toml"):
            write(lib / name)
        picture(lib / "photo.png", 100, 50)

        def store(name):
            return QSettings(str(folder / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda root: folder / "cache"),
                                    (cards, "find_office", lambda: None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        cls.window = app.Library(cls.root)
        cls.addClassCleanup(dispose, cls.window)
        (lib / "gone.jpg").unlink()  # deleted before the next scan

    def doc(self, key):
        return self.window.docs[self.window.number[key]]

    def paint(self):
        model, delegate = self.window.view.model(), self.window.view.itemDelegate()
        image = QImage(400, 500, QImage.Format_ARGB32)
        painter = QPainter(image)
        painted = set()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if index.data(DOC) is None:
                continue
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, 200, 300)
            delegate.paint(painter, option, index)
            painted.add(self.window.docs[index.data(DOC)]["key"])
        painter.end()
        return painted

    def test_every_card_paints_before_and_after_its_picture(self):
        deadline = time.monotonic() + 60
        for _ in range(3):  # a repaint asks again: a PDF gets three tries
            for d in self.window.docs:  # also the entries of closed sections
                self.window.thumbnail(d)
            while (self.window.queue or self.window.running) and time.monotonic() < deadline:
                self.window.render()
                time.sleep(.02)
        self.assertFalse(self.window.queue or self.window.running)
        self.window.expand(True)
        self.assertEqual(self.paint(), set(self.window.number))
        self.assertIsNotNone(self.window.thumbnail(self.doc("photo.png")))
        for key in ("empty.pdf", "empty.png", "gone.jpg"):
            self.assertIsNone(self.window.thumbnail(self.doc(key)), key)
            self.assertEqual(self.window.card_note(self.doc(key)), "Aperçu impossible")
        self.assertEqual(self.window.card_note(self.doc("slides.pptx")), "Aperçu : LibreOffice requis")
        self.assertEqual(self.window.card_note(self.doc("empty.xlsx")), "")
        self.assertEqual(self.window.project_cards[self.doc("tool")["png"]]["language"], "Python")
        self.assertFalse(self.window.queue)  # failures are not asked again at each repaint

    def test_every_picture_loads_and_other_types_keep_the_symbol(self):
        files = [f"languages/{n}" for n in cards.LOGOS.values()] + [f"filetypes/{n}" for n in cards.TYPE_PICTURES.values()]
        for file in set(files):
            self.assertIsNotNone(cards.load_picture(file), file)
        for name in ("a.py", "a.docx", "a.xlsx", "A.PDF"):
            self.assertIsNotNone(cards.picture_for(Path(name)), name)
        for name in ("a.xyz", "a.ini", "no_extension"):
            self.assertIsNone(cards.picture_for(Path(name)), name)

    def test_cards_draw_at_every_size(self):
        image = QImage(400, 500, QImage.Format_ARGB32)
        painter = QPainter(image)
        colors = {"field": "#fff", "text": "#000", "accent": "#00f"}
        unknown = {"kind": "other", "path": Path("no_extension")}
        long = {"language": "Python " * 9, "framework": "x" * 200, "readme": "word " * 100}
        for width in (100, 165, 300):
            box = QRect(0, 0, width, int(width * 1.3))
            cards.draw(painter, box, unknown, colors, note="Aperçu impossible")
            cards.draw(painter, box, self.doc("tool"), colors, long)
        painter.end()


if __name__ == "__main__":
    unittest.main()
