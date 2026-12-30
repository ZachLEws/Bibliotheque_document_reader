# Path from repository root: tests/test_editor.py
import codecs
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bureau import editor, textfile, workspaces


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.copies = self.folder / "copies"

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path.resolve()


class TextFileTests(Folder):
    def test_encoding_and_line_endings_survive_a_change(self):
        cases = {"utf-8": "é\u00a0a\r\nb\r\n".encode(), "bom": codecs.BOM_UTF8 + "é\nb".encode(),
                 "utf-16": codecs.BOM_UTF16_LE + "é\r\nb\r\n".encode("utf-16-le"), "cp1252": b"\xe9 \x80\r\nb\r\n",
                 "cr": b"a\rb\r", "mixed": b"a\r\nb\nc\r\nd", "empty": b""}
        for name, data in cases.items():
            with self.subTest(name):
                file = textfile.load(self.file(name + ".txt", data))
                self.assertEqual(file.encode(file.text), data)
        file = textfile.load(self.folder / "mixed.txt")
        self.assertEqual(file.encode("new\na\nb\nc\nd"), b"new\r\na\r\nb\nc\r\nd")

    def test_what_cannot_be_written_back_is_not_opened(self):
        for data in (b"a\0b", b"\x81\x8d", codecs.BOM_UTF32_LE + b"a\0\0\0", "a\u2028b".encode()):
            with self.subTest(data=data), self.assertRaises(textfile.NotEditable):
                textfile.load(self.file("a.txt", data))
        with mock.patch.object(textfile, "EDIT_LIMIT", 3), self.assertRaises(textfile.NotEditable):
            textfile.load(self.file("big.txt", b"abcd"))

    def test_formats(self):
        for name in ("a.py", "a.md", "a.txt", "a.csv", "a.tsv", "a.json", "go.mod", "Makefile", "App.csproj"):
            self.assertTrue(textfile.editable(self.folder / name), name)
        for name in ("a.pdf", "a.docx", "a.xlsx", "a.png", "a.zip", "missing"):
            self.assertFalse(textfile.editable(self.folder / name), name)
        self.assertTrue(textfile.editable(self.file("run", b"#!/bin/sh\n")))

    def test_saving_is_atomic(self):
        path = self.file("a.txt", b"old")
        with mock.patch.object(textfile, "_replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            textfile.write_atomic(path, b"new")
        self.assertEqual((path.read_bytes(), os.listdir(self.folder)), (b"old", ["a.txt"]))
        created = getattr(os.stat(path), "st_birthtime", None)
        textfile.write_atomic(path, b"new")
        self.assertEqual(path.read_bytes(), b"new")
        if os.name == "nt" and created:  # the library sorts on the creation date
            self.assertEqual(os.stat(path).st_birthtime, created)

    def test_read_only_file_is_left_alone(self):
        path = self.file("a.txt", b"old")
        os.chmod(path, 0o444)
        self.addCleanup(os.chmod, path, 0o666)
        with self.assertRaises(PermissionError):
            textfile.write_atomic(path, b"new")
        self.assertEqual(path.read_bytes(), b"old")

    def test_only_the_last_copies_are_kept(self):
        path = self.file("a.txt", b"")
        for n in range(textfile.KEPT + 3):
            textfile.backup(self.copies, path, str(n).encode())
        kept = sorted(textfile.folder_for(self.copies, path).iterdir())
        self.assertEqual((len(kept), kept[0].read_bytes()), (textfile.KEPT, b"3"))


class EditorTests(Folder):
    CODE = b"def area(r):\r\n    return 3 * r * r  # r\xc3\xa9\r\n"

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        store = self.folder / "workspaces.ini"
        patcher = mock.patch.object(workspaces, "registry", lambda: QSettings(str(store), QSettings.IniFormat))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.answers, self.questions = [], []

        def ask(parent, title, text, choices):
            self.questions.append(title)
            return self.answers.pop(0)
        patcher = mock.patch.object(editor, "ask", ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self, path, **options):
        window = editor.Editor(path, recovery=self.copies, **options)
        self.addCleanup(self.discard, window)
        window.show()
        return window

    def discard(self, window):
        import shiboken6
        if shiboken6.isValid(window):
            window.closed = True
            window.close()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def change(self, window, old="3 *", new="3.14 *"):
        self.assertTrue(window.text.find(old))
        window.text.insertPlainText(new)

    def test_one_line_edit_is_saved_and_reopens(self):
        path, saved = self.file("a.py", self.CODE), []
        window = self.open(path, saved=saved.append)
        self.change(window)
        self.assertTrue(window.modified())
        self.assertIn("●", window.windowTitle())
        QTest.keyClick(window.text, Qt.Key_S, Qt.ControlModifier)
        if window.modified():  # offscreen windows may not receive shortcuts
            self.assertTrue(window.save())
        expected = self.CODE.replace(b"3 *", b"3.14 *")
        self.assertEqual((path.read_bytes(), saved, window.modified()), (expected, [path], False))
        copies = list(textfile.folder_for(self.copies, path).glob("copie-*"))
        self.assertEqual([x.read_bytes() for x in copies], [self.CODE])
        window.close()
        self.assertEqual(self.questions, [])
        self.assertEqual(self.open(path).text.raw(), expected.decode().replace("\r\n", "\n"))

    def test_undo_redo_find(self):
        window = self.open(self.file("a.py", self.CODE))
        start = window.text.raw()
        self.change(window)
        window.text.undo()
        self.assertEqual((window.text.raw(), window.modified()), (start, False))
        window.text.redo()
        self.assertTrue(window.modified())
        window.view.open_find()
        window.view.field.setText("return")
        self.assertEqual(window.text.textCursor().selectedText(), "return")

    def test_indentation(self):
        window = self.open(self.file("a.py", b"def f():\n    a\n    b\n"))
        text = window.text
        text.moveCursor(QTextCursor.Start)
        text.moveCursor(QTextCursor.EndOfLine)
        QTest.keyClick(text, Qt.Key_Return)
        QTest.keyClick(text, Qt.Key_X)
        QTest.keyClick(text, Qt.Key_Return, Qt.ShiftModifier)
        QTest.keyClick(text, Qt.Key_Tab)
        QTest.keyClick(text, Qt.Key_Y)
        self.assertEqual(text.raw(), "def f():\n    x\n        y\n    a\n    b\n")
        text.selectAll()
        QTest.keyClick(text, Qt.Key_Tab)
        self.assertEqual(text.raw(), "    def f():\n        x\n            y\n        a\n        b\n")
        QTest.keyClick(text, Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertEqual(text.raw(), "def f():\n    x\n        y\n    a\n    b\n")
        sheet = self.open(self.file("a.tsv", b"a\n"))
        QTest.keyClick(sheet.text, Qt.Key_Tab)
        self.assertEqual(sheet.text.raw(), "\ta\n")

    def test_cancel_and_discard_unsaved_text(self):
        path = self.file("a.py", self.CODE)
        window = self.open(path)
        self.change(window)
        self.answers = ["cancel"]
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertTrue(window.isVisible() and window.modified())
        self.answers = [None]  # the question itself was closed
        self.assertFalse(window.close())
        window.keep_draft()
        self.answers = ["discard"]
        self.assertTrue(window.close())
        self.assertEqual(path.read_bytes(), self.CODE)
        self.assertIsNone(textfile.load_draft(self.copies, path))

    def test_save_as_keeps_the_original(self):
        path, other = self.file("a.py", self.CODE), self.folder.resolve() / "b.py"
        window = self.open(path)
        self.change(window)
        with mock.patch.object(editor.QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertFalse(window.save_as())
        with mock.patch.object(editor.QFileDialog, "getSaveFileName", return_value=(str(other), "")):
            self.assertTrue(window.save_as())
        self.assertEqual((path.read_bytes(), other.read_bytes()), (self.CODE, self.CODE.replace(b"3 *", b"3.14 *")))
        self.assertEqual((window.path, window.modified()), (other, False))

    def test_external_change_asks_before_overwriting(self):
        path = self.file("a.py", self.CODE)
        window = self.open(path)
        self.change(window)
        path.write_bytes(b"theirs\n")
        window.check_disk()
        self.assertTrue(window.banner.isVisible())
        self.answers = ["cancel"]
        self.assertFalse(window.save())
        self.assertEqual((path.read_bytes(), window.modified()), (b"theirs\n", True))
        self.answers = ["overwrite"]
        self.assertTrue(window.save())
        self.assertIn(b"3.14 *", path.read_bytes())
        self.assertFalse(window.banner.isVisible())
        kept = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("copie-*")]
        self.assertEqual(kept, [b"theirs\n"])

    def test_external_change_can_be_reloaded(self):
        path = self.file("a.py", self.CODE)
        window = self.open(path)
        self.change(window)
        path.write_bytes(b"theirs\n")
        self.answers = ["reload"]
        self.assertFalse(window.save())
        self.assertEqual((window.text.raw(), window.modified(), path.read_bytes()), ("theirs\n", False, b"theirs\n"))
        mine = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("abandon-*")]
        self.assertIn(b"3.14 *", mine[0])

    def test_deleted_file_is_recreated_only_on_request(self):
        path = self.file("a.py", self.CODE)
        window = self.open(path)
        path.unlink()
        self.answers = ["cancel"]
        self.assertFalse(window.save())
        self.assertFalse(path.exists())
        self.answers = ["overwrite"]
        self.assertTrue(window.save())
        self.assertEqual(path.read_bytes(), self.CODE)

    def test_characters_the_encoding_lacks(self):
        path = self.file("a.txt", b"\xe9\n")
        window = self.open(path)
        window.text.insertPlainText("→")
        self.answers = ["cancel"]
        self.assertFalse(window.save())
        self.assertEqual(path.read_bytes(), b"\xe9\n")
        self.answers = ["utf8"]
        self.assertTrue(window.save())
        self.assertEqual(path.read_bytes(), "→é\n".encode())

    def test_unsaved_text_is_recovered_after_a_crash(self):
        path = self.file("a.py", self.CODE)
        first = self.open(path)
        self.change(first)
        first.keep_draft()
        self.answers = ["yes"]
        second = self.open(path)
        second.recover()
        self.assertIn("3.14 *", second.text.raw())
        self.assertTrue(second.modified())
        second.text.undo()
        self.assertEqual(second.text.raw(), self.CODE.decode().replace("\r\n", "\n"))
        textfile.save_draft(self.copies, path, "other", textfile.digest(self.CODE))
        self.answers = ["no"]
        third = self.open(path)
        third.recover()
        self.assertIsNone(textfile.load_draft(self.copies, path))
        kept = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("abandon-*")]
        self.assertEqual(kept, [b"other"])


if __name__ == "__main__":
    unittest.main()
