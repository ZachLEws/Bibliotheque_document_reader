# Path from repository root: tests/test_fixes.py
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_groups import touch  # sets the offscreen platform first
from test_rename import RenameTests

from PySide6.QtWidgets import QMessageBox

from bureau import app, cards, groups, indexing, printing, quickview, rename, rename_dialog

SHEET = ('<worksheet xmlns="urn:x"><sheetData><row><c t="s"><v>0</v></c><c><v>4250</v></c>'
         '<c t="inlineStr"><is><t>en ligne</t></is></c><c t="str"><f>A1</f><v>formule</v></c></row>'
         '</sheetData></worksheet>')
SHARED = '<sst xmlns="urn:x"><si><t>Total</t><rPh><t>guide</t></rPh></si></sst>'


class TextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def test_spreadsheet_numbers_are_read(self):
        with zipfile.ZipFile(self.base / "a.xlsx", "w") as archive:
            archive.writestr("xl/sharedStrings.xml", SHARED)
            archive.writestr("xl/worksheets/sheet1.xml", SHEET)
        self.assertEqual(indexing.file_text(self.base / "a.xlsx"), "Total\t4250\ten ligne\tformule")

    def test_rtf_is_searched_and_previewed_as_text(self):
        path = self.base / "a.rtf"
        path.write_bytes(b"{\\rtf1\\ansi{\\fonttbl{\\f0 Arial;}} Bonjour {\\b courgette}\\par Fin\\par}")
        self.assertTrue(indexing.has_text(path))
        text = indexing.file_text(path)
        self.assertIn("courgette", text)
        self.assertNotIn("Arial", text)
        self.assertEqual(quickview.preview_kind(path, "document"), "text")
        path.write_bytes(b"not rtf")
        self.assertEqual(indexing.file_text(path), "")

    def test_tsv_is_converted_through_a_csv_copy(self):
        path = self.base / "a.tsv"
        path.write_text("nom\tnote\nAda\t9,5\n", encoding="utf-8")
        seen = []

        def convert(source, folder, office):
            seen.append((source.suffix, source.read_text(encoding="utf-8-sig")))
            return "made.pdf"
        with mock.patch.object(cards, "office_pdf", convert):
            self.assertEqual(printing.converted_pdf(path, str(self.base), "soffice"), ("made.pdf", None))
        self.assertEqual(seen, [(".csv", 'nom,note\nAda,"9,5"\n')])


class SavedInformationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = self.root / "lib"
        touch(self.lib / "old.txt")

    def save(self, data):
        (self.root / "modifications.json").write_text(json.dumps(data), encoding="utf-8")

    def test_a_rename_never_merges_over_information_left_under_the_new_name(self):
        self.save({"old.txt": {"notes": "mine"}, "new.txt": {"notes": "left over"}})
        before = (self.root / "modifications.json").read_bytes()
        with self.assertRaises(ValueError):
            groups.move(self.root, self.lib, "old.txt", "new.txt")
        self.assertTrue((self.lib / "old.txt").is_file())
        self.assertEqual((self.root / "modifications.json").read_bytes(), before)

    def test_an_empty_entry_does_not_erase_information(self):
        self.save({"old.txt": {"notes": "mine"}, "new.txt": {}})
        groups.move(self.root, self.lib, "old.txt", "new.txt")
        saved = json.loads((self.root / "modifications.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"new.txt": {"notes": "mine"}})


class Crash(BaseException):
    """The program stops: nothing of the application handles it."""


class InterruptedRenameTests(RenameTests):
    def test_a_batch_stopped_partway_is_put_back(self):
        before = self.state()
        rows = self.rows("x {nom}")
        for stop in ("second file", "during the information", "before the window saved"):
            real_move, real_write = rename.os.rename, rename.groups.write

            def move(source, target):
                if stop == "second file" and Path(source).name == "other.txt":
                    raise Crash
                real_move(source, target)

            def write(path, text):
                if stop == "during the information" and path.name == "signets.json":
                    raise Crash
                real_write(path, text)
            with mock.patch.object(rename.os, "rename", move), mock.patch.object(rename.groups, "write", write):
                if stop == "before the window saved":
                    rename.apply(self.root, rows)
                else:
                    with self.assertRaises(Crash):
                        rename.apply(self.root, rows)
            self.assertTrue(rename.pending(self.root), stop)
            self.window.scan()
            with mock.patch.object(rename_dialog.QMessageBox, "question", return_value=QMessageBox.No):
                self.assertFalse(rename_dialog.recover(self.window))  # nothing without a yes
            self.assertTrue(rename.pending(self.root))
            with mock.patch.object(rename_dialog.QMessageBox, "question", return_value=QMessageBox.Yes):
                self.assertTrue(rename_dialog.recover(self.window), stop)
            self.assertFalse(rename.pending(self.root))
            self.assertEqual(self.state()[:-1], before[:-1], stop)  # the index is rebuilt by the scan
            self.assertEqual(rename.history(self.root), [])

    def test_a_finished_batch_leaves_no_journal(self):
        self.apply(self.rows("x {nom}"))
        self.assertFalse(rename.pending(self.root))


# only the tests written here, not those of the class they borrow their setup from
for name in [n for n in vars(RenameTests) if n.startswith("test_")]:
    setattr(InterruptedRenameTests, name, None)
del RenameTests

if __name__ == "__main__":
    unittest.main()
