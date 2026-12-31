# Path from repository root: tests/test_duplicates.py
import json
import os
import unittest
import zipfile
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTreeWidget

from bureau import app, duplicates
from dispose import dispose

WORDS = " ".join(f"word{n}" for n in range(200))
FORMATS = ("docx", "pptx", "xlsx", "png", "zip", "mp3", "txt", "py", "pdf")


def docx(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", f"<w:p><w:t>{text}</w:t></w:p>")


class LogicTests(Settings):
    def files(self, contents):
        found = []
        for name, data in contents.items():
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            found.append((name, path))
        return found

    def test_identical_files_of_every_format_are_grouped_with_their_savings(self):
        contents = {}
        for n, extension in enumerate(FORMATS):
            contents[f"a.{extension}"] = contents[f"copy/b.{extension}"] = contents[f"c.{extension}"] = bytes([n + 1]) * (n + 10)
        groups, skipped = duplicates.exact(self.files(contents))
        self.assertEqual(skipped, [])
        self.assertEqual(sorted(g["keys"] for g in groups),
                         sorted([f"a.{e}", f"c.{e}", f"copy/b.{e}"] for e in FORMATS))
        self.assertEqual([duplicates.saving(g) for g in groups], [2 * (n + 10) for n in reversed(range(len(FORMATS)))])

    def test_look_alikes_are_not_identical(self):
        files = self.files({"a.bin": b"x" * 3000, "b.bin": b"x" * 2999 + b"y", "empty.py": b"", "other/empty.py": b"",
                            "once.txt": b"alone"})
        os.link(self.base / "once.txt", self.base / "linked.txt")  # one file under two names
        files += [("linked.txt", self.base / "linked.txt"), ("gone.txt", self.base / "gone.txt")]
        groups, skipped = duplicates.exact(files)
        self.assertEqual(groups, [])
        self.assertEqual([key for key, _ in skipped], ["gone.txt"])

    def test_cancelling_stops_the_reading(self):
        files = self.files({"a.bin": b"x" * (3 * duplicates.CHUNK), "b.bin": b"x" * (3 * duplicates.CHUNK)})
        steps = []

        def step(done, total):
            steps.append(done)
            return len(steps) < 4
        with self.assertRaises(duplicates.Cancelled):
            duplicates.exact(files, step)
        self.assertLess(steps[-1], 3 * duplicates.CHUNK)  # in the middle of the first file

    def test_a_copy_must_remain_and_nothing_may_have_changed(self):
        files = self.files({"a.txt": b"same", "b.txt": b"same"})
        paths, (groups, _) = dict(files), duplicates.exact(files)
        self.assertIsNone(duplicates.unsafe(groups, {"b.txt"}, paths))
        self.assertIn("Aucune copie", duplicates.unsafe(groups, {"a.txt", "b.txt"}, paths))
        paths["a.txt"].write_bytes(b"new!")  # the copy to keep changed
        self.assertIn("Aucune copie", duplicates.unsafe(groups, {"b.txt"}, paths))
        paths["a.txt"].write_bytes(b"same")
        paths["b.txt"].write_bytes(b"new!")  # the copy to remove changed
        self.assertIn("a changé", duplicates.unsafe(groups, {"b.txt"}, paths))
        paths["b.txt"].unlink()
        os.link(paths["a.txt"], paths["b.txt"])
        self.assertIn("Aucune copie", duplicates.unsafe(groups, {"b.txt"}, paths))

    def test_near_duplicates_are_explained_and_different_texts_are_left_alone(self):
        half = " ".join(WORDS.split()[:100] + [f"else{n}" for n in range(100)])
        pairs = duplicates.near({"a": WORDS, "b": WORDS.replace("word199", "changed"), "half": half,
                                 "other": WORDS.replace("word", "autre"), "short": "same words", "short2": "same words"})
        self.assertEqual([p["keys"] for p in pairs], [("a", "b")])
        self.assertTrue(0.9 < pairs[0]["score"] < 1)
        self.assertEqual(pairs[0]["only"], (["word199"], ["changed"]))
        with self.assertRaises(duplicates.Cancelled):
            duplicates.near({"a": WORDS, "b": WORDS}, lambda *_: False)


class ReviewTests(Settings):
    def library(self):
        root = self.base / "root"
        self.lib = root / "bibliothèque"
        for name in ("notes.txt", "copy/notes.txt"):
            touch(self.lib / name, "cucumber")
        docx(self.lib / "plan.docx", WORDS)
        docx(self.lib / "plan v2.docx", WORDS + " added")
        for name in ("budget.xlsx", "budget v2.xlsx"):
            docx(self.lib / name, WORDS + name)
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "lesson")
            data = pdf.tobytes()
        for name in ("lesson.pdf", "lesson again.pdf"):
            (self.lib / name).write_bytes(data)
        touch(root / "index.json", "{}")
        touch(root / "modifications.json", json.dumps({}))
        window = app.Library(root)
        self.addCleanup(dispose, window)
        return window

    def contents(self):
        return {p.relative_to(self.lib).as_posix(): p.read_bytes() for p in self.lib.rglob("*") if p.is_file()}

    def review(self, window, use):
        seen = []

        def run(dialog):
            seen.append(dialog)
            use(dialog, dialog.findChildren(QTreeWidget)[0])
        with mock.patch.object(QDialog, "exec", run):
            window.show_duplicates()
        return seen

    def tick(self, tree, *names):
        for n in range(tree.topLevelItemCount()):
            head = tree.topLevelItem(n)
            for m in range(head.childCount()):
                if head.child(m).data(0, Qt.UserRole) in names:
                    head.child(m).setCheckState(0, Qt.Checked)

    def press(self, dialog):
        next(b for b in dialog.findChildren(QPushButton) if b.text().startswith("Mettre")).click()

    def test_the_review_lists_every_format_and_only_trashes_what_is_ticked(self):
        window = self.library()
        before = self.contents()

        def use(dialog, tree):
            listed = [tree.topLevelItem(n).child(m).data(0, Qt.UserRole)
                      for n in range(tree.topLevelItemCount()) for m in range(2)]
            self.assertEqual(sorted(listed), ["copy/notes.txt", "lesson again.pdf", "lesson.pdf", "notes.txt"])
            self.assertIn(str(window.lib / "copy" / "notes.txt"),
                          [tree.topLevelItem(n).child(m).text(0) for n in range(2) for m in range(2)])
            self.tick(tree, "copy/notes.txt")
            self.assertTrue(any("1 fichier(s), 8 o" in x.text() for x in dialog.findChildren(QLabel)))
            self.press(dialog)
        with mock.patch.object(window, "trash") as trash:
            self.review(window, use)
        trash.assert_called_once_with([window.lib / "copy" / "notes.txt"])
        self.assertEqual(self.contents(), before)

    def test_ticking_a_whole_group_or_cancelling_the_check_removes_nothing(self):
        window = self.library()

        def every(dialog, tree):
            self.tick(tree, "notes.txt", "copy/notes.txt")
            self.press(dialog)
        with mock.patch.object(window, "trash") as trash, mock.patch.object(app.QMessageBox, "warning") as warned:
            self.review(window, every)
        warned.assert_called_once()
        trash.assert_not_called()

        def cancelled(dialog, tree):
            self.tick(tree, "notes.txt")
            with mock.patch.object(duplicates, "unsafe", side_effect=duplicates.Cancelled):
                self.press(dialog)
        with mock.patch.object(window, "trash") as trash:
            self.review(window, cancelled)
        trash.assert_not_called()

    def test_cancelling_the_search_shows_nothing(self):
        window = self.library()
        with mock.patch.object(duplicates, "exact", side_effect=duplicates.Cancelled):
            self.assertEqual(self.review(window, lambda *_: self.fail("no review")), [])

    def test_near_duplicates_are_listed_apart_and_cannot_be_ticked(self):
        window = self.library()

        def use(dialog, tree):
            dialog.findChild(QPushButton, "near").click()
            pairs = dialog.findChild(QTreeWidget, "near_pairs")
            self.assertEqual(pairs.topLevelItemCount(), 1)  # not the two budgets
            head = pairs.topLevelItem(0)
            self.assertEqual(sorted(head.child(n).data(0, Qt.UserRole) for n in range(2)), ["plan v2.docx", "plan.docx"])
            self.assertIn("mots absents de l’autre : added", head.child(0).text(0) + head.child(1).text(0))
            for item in (head, head.child(0), head.child(1)):
                self.assertIsNone(item.data(0, Qt.CheckStateRole))
            self.assertIn("PAS des copies identiques", dialog.findChild(QLabel, "near_note").text())
        self.review(window, use)


if __name__ == "__main__":
    unittest.main()
