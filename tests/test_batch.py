# Path from repository root: tests/test_batch.py
import json
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMenu, QMessageBox

from bureau import app, batch, batch_dialog, groups
from dispose import dispose

SAVED = {
    "math/a.txt": {"title": "Mon titre", "tags": ["Dys", "lu"], "notes": "à revoir", "corrige_pages": [2]},
    "b.txt": {"matieres": ["science"], "tags": ["dys"], "notes": "prêt"},
}


class NoteTests(unittest.TestCase):
    def test_notes_are_added_and_removed_by_whole_lines(self):
        self.assertEqual(batch.new_note("", batch.APPEND, "vu"), "vu")
        self.assertEqual(batch.new_note("revu", batch.APPEND, "vu"), "revu\nvu")
        self.assertEqual(batch.new_note("revu\nvu", batch.APPEND, "vu"), "revu\nvu")
        self.assertEqual(batch.new_note("revu\nvu", batch.REMOVE, "vu"), "revu")
        self.assertEqual(batch.new_note("revu", batch.REMOVE, "vu"), "revu")
        self.assertEqual(batch.new_note("revu", batch.REPLACE, ""), "")


class BatchTests(Settings):
    def setUp(self):
        super().setUp()
        self.root = self.base / "root"
        self.lib = self.root / "bibliothèque"
        for name in ("math/a.txt", "b.txt", "c.txt"):
            touch(self.lib / name, name)
        touch(self.root / "index.json", "{}")
        touch(self.root / "modifications.json", json.dumps(SAVED))
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        self.keys = ["math/a.txt", "b.txt", "c.txt"]

    def saved(self):
        return json.loads((self.root / "modifications.json").read_text(encoding="utf-8"))

    def files(self):
        return {p.relative_to(self.lib).as_posix(): p.read_bytes() for p in self.lib.rglob("*") if p.is_file()}

    def doc(self, key):
        return self.window.docs[self.window.number[key]]

    def run_edit(self, choose, confirm=QDialog.Accepted):
        """Make the choices once, answer the preview, then close. Returns the preview's lines."""
        lines, rounds = [], []

        def choices(dialog):
            rounds.append(dialog)
            if len(rounds) > 1:
                return QDialog.Rejected
            choose(dialog)
            return QDialog.Accepted

        def preview(dialog):
            for n in range(dialog.tree.topLevelItemCount()):
                head = dialog.tree.topLevelItem(n)
                lines.extend((head.text(0), head.child(m).text(0)) for m in range(head.childCount()))
            return confirm
        with mock.patch.object(batch_dialog.Choices, "exec", choices), \
                mock.patch.object(batch_dialog.Preview, "exec", preview):
            batch_dialog.edit(self.window, [self.window.number[k] for k in self.keys])
        return lines

    def item(self, dialog, field, value):
        box = dialog.lists[field]
        return next(box.item(n) for n in range(box.count()) if box.item(n).data(Qt.UserRole) == value)

    def choose(self, dialog):
        self.assertEqual(self.item(dialog, "tags", "Dys").checkState(), Qt.PartiallyChecked)
        self.assertEqual(self.item(dialog, "matieres", "science").checkState(), Qt.PartiallyChecked)
        self.item(dialog, "tags", "Dys").setCheckState(Qt.Unchecked)
        self.item(dialog, "matieres", "science").setCheckState(Qt.Checked)
        dialog.new_tags.setText("urgent")
        dialog.mode.setCurrentIndex(dialog.mode.findData(batch.APPEND))
        dialog.note.setPlainText("vu")

    def test_untouched_mixed_boxes_change_nothing(self):
        def nothing(dialog):
            self.assertEqual(dialog.operations(), {})
        with mock.patch.object(QMessageBox, "information") as told:
            self.assertEqual(self.run_edit(nothing), [])
        told.assert_called_once()
        self.assertEqual(self.saved(), SAVED)

    def test_the_preview_shows_each_change_and_refusing_it_saves_nothing(self):
        lines = self.run_edit(self.choose, confirm=QDialog.Rejected)
        text = "\n".join(f"{head} | {line}" for head, line in lines)
        self.assertIn("Mon titre  (a.txt) | Étiquettes : Dys, lu  →  lu, urgent", text)
        self.assertIn("Notes : « à revoir »  →  « à revoir ⏎ vu »", text)
        self.assertEqual(self.saved(), SAVED)
        self.assertFalse((self.root / batch.HISTORY_FILE).exists())

    def test_cancelling_the_choices_saves_nothing(self):
        with mock.patch.object(batch_dialog.Choices, "exec", return_value=QDialog.Rejected):
            batch_dialog.edit(self.window, [0, 1])
        self.assertEqual(self.saved(), SAVED)

    def test_apply_keeps_other_overrides_and_files_and_undo_restores_exactly(self):
        files = self.files()
        self.run_edit(self.choose)
        after = self.saved()
        self.assertEqual(after["math/a.txt"]["title"], "Mon titre")
        self.assertEqual(after["math/a.txt"]["corrige_pages"], [2])
        self.assertEqual(after["math/a.txt"]["tags"], ["lu", "urgent"])
        self.assertEqual(after["b.txt"]["tags"], ["urgent"])
        self.assertEqual(after["c.txt"], {"matieres": ["science"], "tags": ["urgent"], "notes": "vu"})
        self.assertNotIn("niveaux", after["math/a.txt"])  # not chosen, so not written
        self.assertEqual(self.doc("c.txt")["subjects"], ["science"])
        self.assertEqual(self.files(), files)
        with mock.patch.object(batch_dialog.Preview, "exec", return_value=QDialog.Rejected):
            batch_dialog.undo(self.window)
        self.assertEqual(self.saved(), after)
        with mock.patch.object(batch_dialog.Preview, "exec", return_value=QDialog.Accepted):
            batch_dialog.undo(self.window)
        self.assertEqual(self.saved(), SAVED)
        self.assertEqual(batch.history(self.root), [])
        self.assertEqual(self.doc("c.txt")["tags"], [])
        self.assertEqual(self.files(), files)

    def test_undo_keeps_what_was_edited_afterwards(self):
        self.run_edit(self.choose)
        data = self.saved()
        data["b.txt"]["notes"] = "réécrite"
        (self.root / "modifications.json").write_text(json.dumps(data), encoding="utf-8")
        step = batch.history(self.root)[-1]
        self.assertEqual(batch.reversal(data, step)[1], [("b.txt", "notes")])
        batch.undo(self.root, step)
        self.assertEqual(self.saved(), {**SAVED, "b.txt": {**SAVED["b.txt"], "notes": "réécrite"}})

    def test_a_folder_group_stays_and_no_file_moves(self):
        files = self.files()
        group = self.doc("math/a.txt")["levels"][0]
        entries = batch_dialog.entries(self.window, self.keys)
        changes, kept = batch.plan(entries, self.window.edits, {"niveaux": (["primaire_3"], [group])})
        self.assertEqual(kept, ["math/a.txt"])
        batch.apply(self.root, changes, self.window.edits)
        self.window.scan()
        self.assertEqual(self.doc("math/a.txt")["levels"], [group, "primaire_3"])
        self.assertEqual(self.doc("b.txt")["levels"], ["primaire_3"])
        self.assertEqual(self.files(), files)

    def test_nothing_is_saved_if_the_information_changed_or_cannot_be_written(self):
        entries = batch_dialog.entries(self.window, self.keys)
        changes, _ = batch.plan(entries, self.window.edits, {"tags": (["x"], [])})
        with self.assertRaises(batch.Changed):
            batch.apply(self.root, changes, {})
        real = batch.write

        def fail(path, text):
            if path.name == "modifications.json":
                raise PermissionError("verrouillé")
            real(path, text)
        with mock.patch.object(batch, "write", fail), self.assertRaises(OSError):
            batch.apply(self.root, changes, self.window.edits)
        self.assertEqual(self.saved(), SAVED)
        self.assertEqual(batch.history(self.root), [])

    def test_a_renamed_file_can_still_be_undone(self):
        self.run_edit(self.choose)
        groups.move(self.root, self.lib, "c.txt", "d.txt")
        batch.undo(self.root, batch.history(self.root)[-1])
        self.assertNotIn("d.txt", self.saved())

    def test_the_menu_offers_it_for_a_selection_only(self):
        def labels(chosen):
            menu = QMenu()
            self.window.document_menu(menu, chosen[0], chosen, len(chosen) > 1, self.window)
            return [a.text() for a in menu.actions()]
        self.assertFalse([x for x in labels([0]) if x.startswith(("Modifier la sélection", "Annuler une"))])
        self.assertIn("Modifier la sélection (2 éléments)…", labels([0, 1]))
        self.run_edit(self.choose)
        self.assertIn("Annuler une modification groupée…", labels([0]))


if __name__ == "__main__":
    unittest.main()
