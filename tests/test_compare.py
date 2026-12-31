# Path from repository root: tests/test_compare.py
import codecs
import json
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

import pymupdf
from PySide6.QtWidgets import QApplication, QMenu

from bureau import actions, app, compare, modes
from dispose import dispose


class DiffTests(Settings):
    def write(self, name, data):
        path = self.base / name
        path.write_bytes(data)
        return path

    def result(self, a, b):
        first, second = compare.read(self.write("a.py", a)), compare.read(self.write("b.py", b))
        one, two, blocks = compare.aligned(first[1], second[1])
        return one, two, blocks, compare.summary(first, second, one, two, blocks)

    def test_identical_and_changed_files(self):
        one, two, blocks, text = self.result(b"a\nb\n", b"a\nb\n")
        self.assertEqual((blocks, one == two), ([], True))
        self.assertIn("identiques", text)
        one, two, blocks, text = self.result(b"a\nb\nc\nd\n", b"a\nB\nc\nd\ne\n")
        self.assertEqual(one, [(1, "a", ""), (2, "b", "changed"), (3, "c", ""), (4, "d", ""), (None, "", "empty")])
        self.assertEqual(two, [(1, "a", ""), (2, "B", "changed"), (3, "c", ""), (4, "d", ""), (5, "e", "added")])
        self.assertEqual(blocks, [1, 4])
        self.assertIn("1 ligne(s) modifiée(s), 1 ajoutée(s) (+), 0 retirée(s)", text)
        one, two, _, _ = self.result(b"a\nb\nc\n", b"x\n")
        self.assertEqual([row[2] for row in one], ["changed", "removed", "removed"])
        self.assertEqual([row[2] for row in two], ["changed", "empty", "empty"])
        self.assertIn("0 ligne(s) à gauche", self.result(b"", b"new\n")[3])

    def test_a_long_file_with_a_small_change(self):
        left = [f"line {n}" if n % 4 else "" for n in range(compare.LINES)]
        right = list(left)
        right[9001] = "changed"
        del right[5001]
        one, two, blocks = compare.aligned(left, right)
        self.assertEqual(blocks, [5001, 9001])
        self.assertEqual((one[5001][2], two[5001][2], two[9001]), ("removed", "empty", (9001, "changed", "changed")))

    def test_the_same_text_written_differently(self):
        accents = "été\nfin\n"
        for other, word in ((accents.encode("cp1252"), "encodage (UTF-8 / Windows-1252)"),
                            (codecs.BOM_UTF16_LE + accents.encode("utf-16-le"), "encodage"),
                            (accents.replace("\n", "\r\n").encode(), "fins de ligne"),
                            (accents.rstrip().encode(), "saut de ligne final")):
            _, _, blocks, text = self.result(accents.encode(), other)
            self.assertEqual(blocks, [])
            self.assertIn("Même texte", text)
            self.assertIn(word, text)

    def test_what_cannot_be_compared_says_why(self):
        for name, data, why in (("a.docx", b"PK", "Format non pris en charge"), ("a.pdf", b"%PDF", "Un PDF"),
                                ("a.txt", b"\0\1\2", "binaire"),
                                ("big.txt", b"x" * (compare.textfile.EDIT_LIMIT + 1), "trop gros"),
                                ("long.txt", b"\n" * (compare.LINES + 1), "trop long")):
            with self.assertRaisesRegex(compare.Unreadable, why):
                compare.read(self.write(name, data))
        with self.assertRaisesRegex(compare.Unreadable, "Lecture impossible"):
            compare.read(self.base / "gone.txt")


class WindowTests(Settings):
    def library(self):
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        modes.CURRENT.update(mode="advanced", features=list(modes.FEATURES))
        root = self.base / "root"
        self.lib = root / "bibliothèque"
        touch(self.lib / "v1.py", "".join(f"line{n} = {n}\n" for n in range(300)))
        touch(self.lib / "v2.py", "".join(f"line{n} = {n}\n" for n in range(300)).replace("= 250\n", "= 0\n"))
        touch(self.lib / "photo.png", "not text")
        for name, pages in (("short.pdf", 1), ("long.pdf", 4)):
            with pymupdf.open() as pdf:
                for _ in range(pages):
                    pdf.new_page()
                pdf.save(self.lib / name)
        touch(root / "index.json", "{}")
        touch(root / "modifications.json", json.dumps({}))
        window = app.Library(root)
        self.addCleanup(dispose, window)
        return window

    def contents(self):
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.lib.iterdir() if p.is_file()}

    def menu(self, window, *keys):
        menu = QMenu()
        chosen = [window.number[k] for k in keys]
        actions.add_actions(menu, window, chosen[0], chosen, window)
        return menu, {a.text(): a for a in menu.actions()}

    def test_two_selected_code_files_are_compared_without_being_touched(self):
        window = self.library()
        before = self.contents()
        menu, found = self.menu(window, "v1.py", "v2.py")
        found["Comparer avec…"].trigger()
        view = window.comparisons[0]
        self.assertEqual((view.other.currentText(), view.blocks), ("v2.py", [250]))
        self.assertIn("1 ligne(s) modifiée(s)", view.status.text())
        view.step(1)
        QApplication.processEvents()
        left, right = (v.editor for v in view.views)
        self.assertEqual((left.textCursor().blockNumber(), left.label(250)), (250, "~ 251"))
        self.assertGreater(left.verticalScrollBar().value(), 0)
        self.assertEqual(left.verticalScrollBar().value(), right.verticalScrollBar().value())
        self.assertEqual(len(left.extraSelections()), 2)  # the current line and the changed one
        view.load(str(self.lib / "photo.png"))
        self.assertIn("Format non pris en charge", view.status.text())
        self.assertEqual((view.views, view.next.isEnabled()), ([], False))
        view.load(str(self.lib / "v1.py"))
        self.assertIn("identiques", view.status.text())
        view.done(0)
        self.assertEqual(window.comparisons, [])
        self.assertEqual(self.contents(), before)

    def test_unsupported_formats_are_named_and_the_simple_mode_hides_comparing(self):
        window = self.library()
        menu, found = self.menu(window, "photo.png")
        self.assertFalse(found["Comparer (format non pris en charge)"].isEnabled())
        menu, found = self.menu(window, "v1.py")
        found["Comparer avec…"].trigger()
        self.assertEqual(window.comparisons[0].other.findText("photo.png"), -1)
        window.set_mode("simple")
        self.assertEqual(window.comparisons, [])
        menu, found = self.menu(window, "v1.py")
        self.assertFalse(any(text.startswith("Comparer") for text in found))

    def test_pdfs_of_different_lengths_use_the_viewer(self):
        window = self.library()
        before = self.contents()
        menu, found = self.menu(window, "long.pdf", "short.pdf")
        found["Comparer avec…"].trigger()
        viewer = window.viewers["long.pdf"]
        self.assertFalse(viewer.right.isHidden())
        self.assertEqual(viewer.other.currentData(), "short.pdf")
        self.assertEqual((viewer.left.pdf.pageCount(), viewer.right.pdf.pageCount()), (4, 1))
        self.assertEqual(viewer.other.findData("v1.py"), -1)
        self.assertEqual(self.contents(), before)


if __name__ == "__main__":
    unittest.main()
