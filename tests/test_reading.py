# Path from repository root: tests/test_reading.py
import hashlib
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import QAbstractSlider, QApplication, QMenu

from bureau import actions, app, reader, reading, route_dialogs, workspaces
from dispose import dispose

LONG = "\n".join(f"Ligne {n} du long texte. Elle continue ici." for n in range(400))


def make_pdf(path, pages):
    """pages: a text, None for a scanned page (a picture only), "" for a blank one."""
    with pymupdf.open() as pdf:
        for text in pages:
            page = pdf.new_page()
            if text is None:
                picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
                picture.clear_with(120)
                page.insert_image(pymupdf.Rect(50, 50, 250, 250), pixmap=picture)
            elif text:
                page.insert_textbox(pymupdf.Rect(50, 50, 550, 750), text)
        pdf.save(path)


class TextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def write(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def refused(self, path, kind, *words):
        with self.assertRaises(reading.Unreadable) as caught:
            reading.load(path, kind)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_text_formats(self):
        self.assertEqual(reading.load(self.write("a.txt", b"un\r\ndeux\r\n"), "code").page(0), "un\ndeux\n")
        self.assertTrue(reading.load(self.write("a.md", b"# T"), "code").markdown)
        with zipfile.ZipFile(self.folder / "a.docx", "w") as archive:
            archive.writestr("word/document.xml", "<w:p><w:t>Bonjour</w:t></w:p>")
        self.assertIn("Bonjour", reading.load(self.folder / "a.docx", "document").page(0))

    def test_unsupported_and_unreadable(self):
        self.refused(self.write("a.mp4", b"x"), "video", "pas pris en charge")
        self.refused(self.write("a.png", b"x"), "image", "pas pris en charge")
        self.refused(self.write("a.doc", b"x"), "document", "pas pris en charge")
        self.refused(self.write("empty.txt", b""), "code", "aucun texte")
        self.refused(self.write("binary.txt", b"a\0b"), "code", "binaire")
        self.refused(self.write("bad.docx", b"not a zip"), "document", "endommagé")
        self.refused(self.write("bad.pdf", b"not a pdf"), "pdf", "illisible")
        self.refused(self.folder / "gone.txt", "code", "Lecture impossible")

    def test_scanned_pdf(self):
        path = self.folder / "scan.pdf"
        make_pdf(path, [None, None])
        self.refused(path, "pdf", "numérisé", "OCR")
        document = reading.load(path, "pdf", lambda page: "Texte reconnu" if page else "")
        self.assertEqual((document.page(0), document.page(1)), ("", "Texte reconnu"))
        document.close()
        make_pdf(path, [""])
        self.refused(path, "pdf", "aucun texte")
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
        self.refused(path, "pdf", "mot de passe")

    def test_sentences(self):
        text = "Un. Deux ! 3,5 m...\n\n— \nFin"
        self.assertEqual([text[a:b].strip() for a, b in reading.sentences(text)], ["Un.", "Deux !", "3,5 m...", "Fin"])
        parts = reading.sentences("mot " * 500)
        self.assertGreater(len(parts), 3)
        self.assertLessEqual(max(b - a for a, b in parts), reading.SENTENCE)
        self.assertEqual(reader.units("😀 a", 2), 3)  # Qt counts the emoji twice
        self.assertEqual(reading.reflow("Une ligne\ncoupée :\n• un\n• deux"), "Une ligne coupée :\n• un\n• deux")

    def test_positions(self):
        settings = QSettings(str(self.folder / "s.ini"), QSettings.IniFormat)
        self.assertEqual(reading.position(settings, "a"), (0, 0))
        reading.remember(settings, "a", 2, 30)
        reading.follow(settings, lambda key: {"a": "b"}.get(key, key))
        self.assertEqual((reading.position(settings, "a"), reading.position(settings, "b")), ((0, 0), (2, 30)))
        for n in range(reading.KEPT + 5):
            reading.remember(settings, str(n), 0, n)
        self.assertEqual(reading.position(settings, "b"), (0, 0))  # the oldest are dropped
        settings.setValue(reading.POSITIONS, "damaged")
        self.assertEqual(reading.position(settings, "1"), (0, 0))


class FakeEngine:
    """A voice that says nothing and only changes state when the test tells it to."""
    def __init__(self):
        self.said, self.calls = [], []

    def say(self, text):
        self.said.append(text)

    def pause(self):
        self.calls.append("pause")

    def resume(self):
        self.calls.append("resume")

    def stop(self):
        self.calls.append("stop")

    def engineCapabilities(self):
        return QTextToSpeech.Capability.PauseResume


class ReaderTests(unittest.TestCase):
    """The reading view opened from the real library window."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        cls.folder = folder = Path(os.path.realpath(temp.name))
        cls.root, cls.lib = folder / "root", folder / "root" / "bibliothèque"
        cls.lib.mkdir(parents=True)
        (cls.root / "index.json").write_text("{}", encoding="utf-8")
        make_pdf(cls.lib / "lesson.pdf", ["Première page. Deux phrases.", "", "Troisième page."])
        make_pdf(cls.lib / "scan.pdf", [None])
        (cls.lib / "long.txt").write_text(LONG, encoding="utf-8")
        (cls.lib / "move.txt").write_text(LONG, encoding="utf-8")
        (cls.lib / "movie.mp4").write_bytes(b"x")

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

    def setUp(self):
        self.window.settings.remove(reading.POSITIONS)
        self.engine = FakeEngine()
        patcher = mock.patch.object(reader, "make_engine", lambda parent: (None, []))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: [x.close() for x in list(self.window.readers.values())])

    def open(self, key, speech=False):
        view = actions.read_entry(self.window, self.window.number[key])
        if speech:  # as if a voice had been found
            view.engine = self.engine
            view.play_button.setEnabled(True)
        QApplication.processEvents()
        return view

    def state(self, view, *states):
        for name in states:
            view.speech_state(getattr(QTextToSpeech.State, name))

    def test_menu_and_one_window_per_document(self):
        def entries(key):
            menu, i = QMenu(), self.window.number[key]
            actions.add_actions(menu, self.window, i, [i], self.window)
            return {a.text().split("\t")[0]: a.isEnabled() for a in menu.actions()}
        self.assertTrue(entries("lesson.pdf")["Lire sans distraction"])
        self.assertTrue(entries("long.txt")["Ouvrir"])
        if "movie.mp4" in self.window.number:
            self.assertFalse(entries("movie.mp4")["Lire sans distraction (format non pris en charge)"])
        self.assertIs(self.open("long.txt"), self.open("long.txt"))

    def test_page_navigation_and_resume(self):
        view = self.open("lesson.pdf")
        self.assertEqual((view.page.maximum(), view.previous.isEnabled()), (3, False))
        view.next.click()
        self.assertIn("aucun texte", view.notice.text())  # the blank page says so
        view.turn(1)
        self.assertEqual((view.number, view.next.isEnabled()), (2, False))
        self.assertIn("Troisième page.", view.view.toPlainText())
        view.turn(1)
        self.assertEqual(view.number, 2)
        view.close()
        self.assertNotIn("lesson.pdf", self.window.readers)
        self.assertEqual(self.open("lesson.pdf").number, 2)

    def test_scroll_position_survives_reopening_and_resizing_text(self):
        view = self.open("long.txt")
        bar = view.view.verticalScrollBar()
        bar.triggerAction(QAbstractSlider.SliderPageStepAdd)
        bar.triggerAction(QAbstractSlider.SliderPageStepAdd)
        QApplication.processEvents()
        place, scrolled = view.anchor, bar.value()
        self.assertGreater(place, 0)
        view.resize_text(4)
        view.set_spacing(200)
        self.assertEqual(view.anchor, place)
        self.assertAlmostEqual(view.top(), place, delta=60)
        view.resize_text(-4)
        view.set_spacing(150)
        view.close()
        view = self.open("long.txt")
        self.assertEqual(view.anchor, place)
        self.assertAlmostEqual(view.view.verticalScrollBar().value(), scrolled, delta=40)

    def test_position_follows_a_move_and_the_window_closes(self):
        view = self.open("move.txt")
        view.anchor = 500
        self.window.close_viewers(["move.txt"])
        self.assertEqual(self.window.readers, {})
        self.window.follow(lambda key: "other.txt" if key == "move.txt" else key)
        self.assertEqual(reading.position(self.window.settings, "other.txt"), (0, 500))
        self.window.follow(lambda key: "move.txt" if key == "other.txt" else key)

    def test_speech_pause_resume_and_next_page(self):
        view = self.open("lesson.pdf", speech=True)
        view.play_pause()
        self.assertEqual(self.engine.said, ["Première page."])
        self.state(view, "Ready")  # nothing was heard yet: not the end of this sentence
        self.assertEqual(len(self.engine.said), 1)
        self.state(view, "Speaking")
        view.play_pause()
        self.assertEqual((view.play_button.text(), self.engine.calls), ("Reprendre", ["pause"]))
        view.play_pause()
        self.assertEqual((view.play_button.text(), self.engine.calls[-1]), ("Pause", "resume"))
        self.state(view, "Ready", "Speaking", "Ready")  # skips the blank page
        self.assertEqual((self.engine.said[1:], view.number), (["Deux phrases.", "Troisième page."], 2))
        self.state(view, "Speaking", "Ready")
        self.assertEqual((view.speech, view.status.text()), ("off", "Fin du document."))

    def test_speech_resumes_where_it_was_left(self):
        view = self.open("long.txt", speech=True)
        view.play_pause()
        for _ in range(5):
            self.state(view, "Speaking", "Ready")
        sentence = self.engine.said[-1]
        view.close()
        view = self.open("long.txt", speech=True)
        view.play_pause()
        self.assertEqual(self.engine.said[-1], sentence)
        view.turn(1)  # there is no next page: the voice goes on
        self.assertEqual(view.speech, "on")
        view.stop()
        self.assertEqual((view.speech, view.stop_button.isEnabled()), ("off", False))

    def test_changing_page_stops_the_voice(self):
        view = self.open("lesson.pdf", speech=True)
        view.play_pause()
        view.turn(1)
        self.assertEqual((view.speech, self.engine.calls[-1]), ("off", "stop"))

    def test_speech_unavailable(self):
        view = self.open("lesson.pdf")
        self.assertFalse(view.play_button.isEnabled())
        self.assertIn("indisponible", view.status.text())
        view.play_pause()
        QTest.keyClick(view, Qt.Key_L, Qt.ControlModifier)
        self.assertEqual(view.speech, "off")
        view.turn(1)
        self.assertEqual(view.number, 1)

    def test_no_local_engine(self):
        with mock.patch.object(reader, "QTextToSpeech", None):
            self.assertEqual(REAL_ENGINE(None), (None, []))
        with mock.patch.object(reader, "LOCAL", ()):
            self.assertEqual(REAL_ENGINE(None), (None, []))
        self.assertNotIn("mock", reader.LOCAL)

    def test_with_the_signals_of_a_real_engine(self):
        if "mock" not in QTextToSpeech.availableEngines():
            self.skipTest("no silent Qt engine")
        with mock.patch.object(reader, "LOCAL", ("mock",)), mock.patch.object(reader, "make_engine", REAL_ENGINE):
            view = self.open("lesson.pdf")
        self.assertTrue(view.play_button.isEnabled())
        view.play_pause()
        view.play_pause()
        self.assertEqual(view.speech, "paused")
        QTest.qWait(300)
        self.assertEqual((view.speech, view.number, view.at), ("paused", 0, 0))
        view.play_pause()
        end = time.monotonic() + 30
        while view.speech != "off" and time.monotonic() < end:
            QTest.qWait(50)
        self.assertEqual((view.speech, view.number, view.status.text()), ("off", 2, "Fin du document."))

    def test_scanned_pdf_explains_and_keeps_nothing(self):
        view = self.open("scan.pdf")
        self.assertIn("numérisé", view.notice.text())
        self.assertTrue(view.bar.isHidden())
        view.close()
        self.assertNotIn("scan.pdf", self.window.settings.value(reading.POSITIONS, "{}"))

    def test_source_files_are_unchanged(self):
        def snapshot():
            return {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
                    for path in self.lib.iterdir() if path.is_file()}
        before = snapshot()
        for key in ("lesson.pdf", "long.txt", "scan.pdf"):
            view = self.open(key, speech=True)
            view.play_pause()
            view.resize_text(1)
            view.set_spacing(175)
            view.close()
        self.assertEqual(snapshot(), before)


REAL_ENGINE = reader.make_engine


if __name__ == "__main__":
    unittest.main()
