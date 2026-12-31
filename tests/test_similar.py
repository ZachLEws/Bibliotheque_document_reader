# Path from repository root: tests/test_similar.py
import json
import os
import unittest
from unittest import mock

from test_duplicates import docx  # test_groups, imported by it, sets the offscreen platform first
from test_groups import Settings, touch

import pymupdf
from PySide6.QtWidgets import QDialog, QInputDialog, QListWidget, QPushButton

from bureau import app, duplicates, filetypes
from dispose import dispose

TOPIC = "photosynthesis chlorophyll leaves sunlight glucose oxygen "
OTHER = "invoice mortgage interest payment banking account "


class SimilarTests(Settings):
    def setUp(self):
        super().setUp()
        root = self.base / "root"
        self.lib = root / "bibliothèque"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), TOPIC)
            (self.lib).mkdir(parents=True)
            (self.lib / "lesson.pdf").write_bytes(pdf.tobytes())
        docx(self.lib / "plan.docx", TOPIC * 3)
        touch(self.lib / "notes.md", TOPIC * 2)
        touch(self.lib / "bank.txt", OTHER * 3)
        touch(self.lib / "garden" / "pyproject.toml", "")
        touch(self.lib / "garden" / "README.md", TOPIC)
        touch(root / "index.json", "{}")
        touch(root / "modifications.json", json.dumps({}))
        self.root = root
        self.window = app.Library(root)
        self.addCleanup(dispose, self.window)
        for _, job, *_ in list(self.window.jobs.values()):
            job.result(timeout=60)
        self.window.collect()

    def tree(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def similar(self, key):
        return {other: shared for other, _, shared in self.window.similar_to(key)}

    def test_every_format_and_projects_match_with_shared_words(self):
        w = self.window
        self.assertEqual(w.docs[w.number["garden"]]["kind"], filetypes.PROJECT)
        self.assertFalse(w.readable(w.docs[w.number["notes.md"]]))  # compared although never indexed
        for key in ("lesson.pdf", "plan.docx", "notes.md", "garden"):
            found = self.similar(key)
            self.assertEqual(set(found), {"lesson.pdf", "plan.docx", "notes.md", "garden"} - {key}, key)
            for shared in found.values():
                self.assertTrue(set(shared) <= set(TOPIC.replace("leaves", "leave").split()) and shared, shared)

    def test_an_edited_readme_is_compared_again(self):
        self.assertIn("garden", self.similar("plan.docx"))
        readme = self.lib / "garden" / "README.md"
        readme.write_text(OTHER, encoding="utf-8")
        later = os.stat(readme).st_mtime + 60
        os.utime(readme, (later, later))
        self.assertNotIn("garden", self.similar("plan.docx"))

    def test_files_inside_a_project_are_left_to_it_and_online_files_are_not_read(self):
        w = self.window
        w.docs[w.number["notes.md"]]["inner"] = True
        w.offline = {"plan.docx"}
        with mock.patch.object(app, "file_text", wraps=app.file_text) as read:
            found = self.similar("lesson.pdf")
        self.assertNotIn("notes.md", found)
        self.assertNotIn("plan.docx", found)
        self.assertNotIn(self.lib / "plan.docx", [c.args[0] for c in read.call_args_list])
        self.assertIn("lesson.pdf", self.similar("notes.md"))  # asked about, it is compared

    def test_results_can_be_added_to_a_list_and_nothing_else_changes(self):
        w = self.window
        w.lists = {"science": ["bank.txt"]}
        w.save_state()
        before, groups = self.tree(), [(d["key"], d["levels"]) for d in w.docs]
        w.show_similar("plan.docx")
        dialog = next(d for d in w.findChildren(QDialog) if d.windowTitle() == "Documents similaires")
        items = dialog.findChild(QListWidget)
        texts = {items.item(n).data(app.Qt.UserRole): items.item(n).text() for n in range(items.count())}
        self.assertIn("Projet · garden", texts["garden"])
        self.assertIn("mots communs : ", texts["notes.md"])
        self.assertEqual(w.lists, {"science": ["bank.txt"]})  # looking adds nothing
        next(items.item(n) for n in range(items.count())
             if items.item(n).data(app.Qt.UserRole) == "garden").setSelected(True)
        with mock.patch.object(QInputDialog, "getItem", return_value=("science", True)):
            next(b for b in dialog.findChildren(QPushButton) if b.text().startswith("Ajouter")).click()
        self.assertEqual(w.lists, {"science": ["bank.txt", "plan.docx", "garden"]})
        self.assertEqual(self.tree(), before)
        self.assertEqual([(d["key"], d["levels"]) for d in w.docs], groups)

    def test_cancelling_shows_no_results(self):
        with mock.patch.object(self.window, "similar_to", side_effect=duplicates.Cancelled):
            self.window.show_similar("plan.docx")
        self.assertFalse([d for d in self.window.findChildren(QDialog) if d.windowTitle() == "Documents similaires"])


if __name__ == "__main__":
    unittest.main()
