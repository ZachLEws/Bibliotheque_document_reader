import io
import os
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bureau import actions, editor, formulas, sheeteditor, sheets, textfile
from test_editor import Folder

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def package(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name, text, zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED)
    return out.getvalue()


def part(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name).decode("utf-8")


NOTES = ('<dimension ref="A1:C4"/><cols><col min="2" max="2" width="25" customWidth="1"/></cols><sheetData>'
         '<row r="1" spans="1:3"><c r="A1" t="s" s="1"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Note</t></is></c></row>'
         '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" s="2"><v>12</v></c><c r="C2"><f t="shared" si="0" ref="C2:C3">B2*2</f>'
         '<v>24</v></c></row>'
         '<row r="3"><c r="B3"><v>15</v></c><c r="C3"><f t="shared" si="0"/><v>30</v></c></row>'
         '<row r="4"><c r="B4"><f>SUM(B2:B3)</f><v>27</v></c></row></sheetData>'
         '<mergeCells count="1"><mergeCell ref="A6:C6"/></mergeCells>'
         '<conditionalFormatting sqref="B2:B3"><cfRule type="expression" priority="1"><formula>B2&gt;10</formula></cfRule>'
         '</conditionalFormatting>')


def xlsx(first=NOTES, **extra):
    def sheet(body):
        return f'<?xml version="1.0"?><worksheet xmlns="{MAIN}">{body}</worksheet>'
    return package({
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets><sheet name="Notes" sheetId="1" r:id="a"/>'
                           '<sheet name="Bilan total" sheetId="2" r:id="b"/></sheets><definedNames>'
                           '<definedName name="liste">Notes!$B$2:$B$3</definedName></definedNames></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="a" Target="worksheets/sheet1.xml"/>'
                                      '<Relationship Id="b" Target="/xl/worksheets/sheet2.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{MAIN}"><si><t>Élève</t></si><si><r><t>A</t></r><r><t>na</t></r></si></sst>',
        "xl/styles.xml": f'<styleSheet xmlns="{MAIN}"><cellXfs><xf numFmtId="0"/><xf numFmtId="0"/><xf numFmtId="14"/>'
                         '</cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": sheet(first),
        "xl/worksheets/sheet2.xml": sheet('<sheetData><row r="1"><c r="A1"><f>SUM(Notes!B2:B3)</f><v>27</v></c></row>'
                                          '</sheetData>'),
        "xl/theme/theme1.xml": "<theme/>", **extra})


ODF = "urn:oasis:names:tc:opendocument:xmlns:"


def ods(extra_rows=""):
    names = "".join(f' xmlns:{n}="{ODF}{n}:1.0"' for n in ("office", "table", "text", "style"))
    names += f' xmlns:of="{ODF}of:1.2"'

    def number(v, formula=""):
        formula = f' table:formula="{formula}"' if formula else ""
        return (f'<table:table-cell{formula} table:style-name="ce1" office:value-type="float" office:value="{v}">'
                f'<text:p>{v}</text:p></table:table-cell>')

    def words(t):
        return f'<table:table-cell office:value-type="string"><text:p>{t}</text:p></table:table-cell>'
    content = (f'<office:document-content{names}><office:body><office:spreadsheet>'
               '<table:table table:name="Notes"><table:table-column table:number-columns-repeated="16384"/>'
               f'<table:table-row>{words("Élève")}{words("Note")}</table:table-row>'
               f'<table:table-row>{words("Ana")}{number(12)}{number(24, "of:=[.B2]*2")}</table:table-row>'
               f'<table:table-row>{words("Bo")}{number(15)}</table:table-row>'
               f'<table:table-row><table:table-cell/>{number(27, "of:=SUM([.B2:.B3])")}</table:table-row>{extra_rows}'
               '<table:table-row table:number-rows-repeated="1048572"><table:table-cell table:number-columns-repeated="16384"/>'
               '</table:table-row></table:table>'
               '<table:table table:name="Bilan total"><table:table-column/>'
               f'<table:table-row>{number(27, "of:=SUM([$Notes.B2:.B3])")}</table:table-row></table:table>'
               '</office:spreadsheet></office:body></office:document-content>')
    return package({"mimetype": "application/vnd.oasis.opendocument.spreadsheet", "content.xml": content,
                    "styles.xml": "<styles/>"})


CSV = 'Élève;Note;"Remarque; longue"\r\nAna;12;"dit ""oui"""\r\nBo;15;\r\n'.encode("cp1252")


def read(suffix, data):
    return sheets.parse(suffix, data)


def grid(book, sheet=0):
    return {formulas.cell_name(*at): value for at, value in sorted(book.sheets[sheet].cells.items())}


class FormulaTests(unittest.TestCase):
    def test_references_follow_rows_and_columns(self):
        insert, delete = formulas.Shift(0, 1, 2), formulas.Shift(0, 1, -1)
        for formula, change, expected in (
                ("SUM(A1:A3)+$B$2", insert, "SUM(A1:A5)+$B$4"), ("A2+A3", delete, "#REF!+A2"),
                ('IF(A3>0,"A3",LOG10(A3))', delete, 'IF(A2>0,"A3",LOG10(A2))'), ("SUM(A1:A2)", delete, "SUM(A1:A1)"),
                ("SUM(A:A)+Autre!A3", insert, "SUM(A:A)+Autre!A3")):
            self.assertEqual(formulas.shift(formula, "F", "F", change), expected, formula)
        self.assertEqual(formulas.offset("A1*$B$1+C$2", 2, 1), "B3*$B$1+D$2")
        self.assertEqual(formulas.from_odf('of:=IF([$\'B t\'.A1];"x;y";[.B2:.C3])'), '=IF(\'B t\'!A1,"x;y",B2:C3)')
        self.assertEqual(formulas.to_odf('=IF(\'B t\'!A1,"x,y",B2:C3)'), 'of:=IF([$\'B t\'.A1];"x,y";[.B2:.C3])')


class CsvTests(unittest.TestCase):
    def test_only_changed_fields_are_rewritten(self):
        book = read(".csv", CSV)
        self.assertEqual((book.delimiter, book.encoding, book.newline), (";", "cp1252", "\r\n"))
        self.assertEqual(grid(book)["C2"], 'dit "oui"')
        self.assertIs(book.set(0, {(1, 1): "12"}), CSV)
        self.assertEqual(book.set(0, {(1, 1): "18; bis"}), CSV.replace(b";12;", b';"18; bis";'))

    def test_rows_columns_encodings_and_tabs(self):
        book = read(".csv", CSV)
        self.assertEqual(book.reshape(0, 0, 1, 1), CSV.replace(b"\r\nAna", b"\r\n;;\r\nAna"))
        self.assertEqual(book.reshape(0, 1, 1, -1), 'Élève;"Remarque; longue"\r\nAna;"dit ""oui"""\r\nBo;\r\n'.encode("cp1252"))
        tsv = "\ufeffa\tb,c\n1\t2".encode("utf-8")
        book = read(".tsv", tsv)
        self.assertEqual(book.set(0, {(3, 0): "é"}), "\ufeffa\tb,c\n1\t2\n\t\né\t".encode("utf-8"))
        with self.assertRaises(textfile.NotEditable):
            read(".csv", CSV).set(0, {(0, 0): "😀"})
        with self.assertRaises(textfile.NotEditable):
            read(".csv", b'a;"b\n')


class WorkbookTests(unittest.TestCase):
    def test_values_formulas_and_sheets_are_read(self):
        for suffix, data in ((".xlsx", xlsx()), (".ods", ods())):
            with self.subTest(suffix):
                book = read(suffix, data)
                self.assertEqual([s.name for s in book.sheets], ["Notes", "Bilan total"])
                self.assertEqual((grid(book)["A2"], grid(book)["B2"], grid(book)["C2"], grid(book)["B4"]),
                                 ("Ana", "12" if suffix == ".ods" else "1900-01-11", "=B2*2", "=SUM(B2:B3)"))
                self.assertEqual(grid(book, 1), {"A1": "=SUM(Notes!B2:B3)"})

    def test_cell_edits_keep_styles_and_other_parts(self):
        for suffix, data in ((".xlsx", xlsx()), (".ods", ods())):
            with self.subTest(suffix):
                book = read(suffix, data)
                made = book.set(0, {(1, 1): "2026-02-01" if suffix == ".xlsx" else "18", (2, 0): "Béa <&>  x",
                                    (7, 3): "=B2+1", (8, 0): "007", (9, 0): "3,5", (10, 0): "vrai"})
                after = grid(read(suffix, made))
                self.assertEqual([after[x] for x in ("A3", "D8", "A9", "A10", "A11")],
                                 ["Béa <&>  x", "=B2+1", "007", "3.5", "TRUE"])
                main = "xl/worksheets/sheet1.xml" if suffix == ".xlsx" else "content.xml"
                xml = part(made, main)
                if suffix == ".xlsx":
                    self.assertIn('<c r="B2" s="2"><v>46054</v></c>', xml)
                    for kept in ('width="25"', '<mergeCell ref="A6:C6"/>', '<c r="A1" t="s" s="1"><v>0</v></c>',
                                 '<dimension ref="A1:D11"/>'):
                        self.assertIn(kept, xml)
                    self.assertNotIn("<v>24</v>", xml)  # old results are not kept beside formulas
                    self.assertIn('fullCalcOnLoad="1"', part(made, "xl/workbook.xml"))
                    self.assertEqual(part(made, "xl/theme/theme1.xml"), "<theme/>")
                else:
                    self.assertIn('table:style-name="ce1" office:value-type="float" office:value="18"', xml)
                    self.assertNotIn('office:value="24"', xml)

    def test_rows_and_columns_move_formulas_on_every_sheet(self):
        for suffix, data in ((".xlsx", xlsx()), (".ods", ods())):
            with self.subTest(suffix):
                book = read(suffix, data)
                made = book.reshape(0, 0, 1, 2)
                after = read(suffix, made)
                self.assertEqual((grid(after)["C4"], grid(after)["B6"], grid(after, 1)["A1"]),
                                 ("=B4*2", "=SUM(B4:B5)", "=SUM(Notes!B4:B5)"))
                if suffix == ".xlsx":
                    xml = part(made, "xl/worksheets/sheet1.xml")
                    for moved in ('<mergeCell ref="A8:C8"/>', 'sqref="B4:B5"', "<formula>B4&gt;10</formula>", 'min="2"'):
                        self.assertIn(moved, xml)
                    self.assertIn("Notes!$B$4:$B$5", part(made, "xl/workbook.xml"))
                else:
                    self.assertIn('table:number-rows-repeated="1048570"', part(made, "content.xml"))
                made = after.reshape(0, 1, 0, 1)
                after = read(suffix, made)
                self.assertEqual((grid(after)["B4"], grid(after)["D4"], grid(after, 1)["A1"]),
                                 ("Ana", "=C4*2", "=SUM(Notes!C4:C5)"))
                after = read(suffix, after.reshape(0, 1, 2, -1))  # the column the formulas use
                self.assertEqual(grid(after, 1)["A1"], "=SUM(#REF!)")
                self.assertEqual(grid(after)["C4"], "=#REF!*2")
                self.assertFalse(after.sheets[0].locked.get((3, 2)))  # still editable

    def test_structure_that_would_not_follow_is_fixed_but_cells_can_change(self):
        chart = xlsx(**{"xl/charts/chart1.xml": "<c/>"})
        book = read(".xlsx", chart)
        self.assertIn("graphiques", book.sheets[0].fixed)
        with self.assertRaises(textfile.NotEditable):
            book.reshape(0, 0, 1, 1)
        made = book.set(0, {(1, 0): "Cy"})
        self.assertEqual(part(made, "xl/charts/chart1.xml"), "<c/>")
        for extra in ("<tableParts/>", '<drawing r:id="x"/>'):
            data = xlsx(NOTES + extra.replace(' r:id="x"', ""))
            self.assertTrue(read(".xlsx", data).sheets[0].fixed, extra)

    def test_what_cannot_be_preserved_is_not_opened_or_changed(self):
        for suffix, data in ((".xlsx", xlsx(**{"xl/vbaProject.bin": "x"})), (".xlsx", xlsx(**{"_xmlsignatures/a.xml": "x"})),
                             (".xlsx", b"\xd0\xcf\x11\xe0" + bytes(100)), (".ods", xlsx()), (".xls", b"x")):
            with self.subTest(suffix), self.assertRaises(textfile.NotEditable):
                read(suffix, data)
        book = read(".xlsx", xlsx(NOTES + "<sheetProtection/>"))
        with self.assertRaises(textfile.NotEditable):
            book.set(0, {(1, 0): "x"})
        for edits in ({(5, 1): "x"}, {(0, 0): "=SUM(A1"}, {(0, 0): "=SOMME(A1;A2)"}):
            with self.subTest(edits=edits), self.assertRaises(textfile.NotEditable):
                read(".xlsx", xlsx()).set(0, edits)


class SheetEditorTests(Folder):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.answers = []
        for target, name, value in ((editor, "ask", lambda *_: self.answers.pop(0)),
                                    (editor, "backup_root", lambda: self.copies)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self, path):
        window = actions.make_editor(path, None)
        self.addCleanup(self.discard, window)
        window.show()
        return window

    def discard(self, window):
        import shiboken6
        if shiboken6.isValid(window):
            window.closed = True
            window.close()

    def test_edit_undo_save_reopen_each_format(self):
        for suffix, data in ((".csv", CSV), (".tsv", b"a\tb\n"), (".xlsx", xlsx()), (".ods", ods())):
            with self.subTest(suffix):
                path = self.file("a" + suffix, data)
                window = self.open(path)
                view = window.text
                self.assertIsInstance(window, sheeteditor.SheetEditor)
                self.assertFalse(window.modified())
                view.model.setData(view.model.index(0, 0), "Nom")
                self.assertTrue(window.modified())
                view.undo()
                self.assertFalse(window.modified())
                view.redo()
                view.table.setCurrentIndex(view.model.index(0, 0))
                view.insert(0, False)
                self.assertTrue(window.save())
                self.assertFalse(window.modified())
                self.assertEqual(grid(self.open(path).text.book)["A2"], "Nom")
                kept = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("copie-*")]
                self.assertEqual(kept, [data])

    def test_typing_in_a_cell_is_saved_and_refusals_are_shown(self):
        path = self.file("a.xlsx", xlsx())
        window = self.open(path)
        view = window.text
        view.table.setCurrentIndex(view.model.index(4, 0))
        view.table.edit(view.model.index(4, 0))
        view.delegate.current.setText("en cours")
        self.assertTrue(window.save())  # the cell still being typed
        self.assertEqual(grid(read(".xlsx", path.read_bytes()))["A5"], "en cours")
        self.assertFalse(view.write({(0, 0): "=("}))
        self.assertIn("parenthèses", window.status.text())
        view.tabs.setCurrentIndex(1)
        self.assertEqual(view.model.data(view.model.index(0, 0)), "=SUM(Notes!B2:B3)")

    def test_copy_paste_clear_and_find(self):
        window = self.open(self.file("a.csv", CSV))
        view = window.text
        QApplication.clipboard().setText("x\ty\nz\tw\n")
        view.table.setCurrentIndex(view.model.index(3, 0))
        view.paste()
        self.assertEqual((grid(view.book)["B4"], grid(view.book)["A5"]), ("y", "z"))
        QTest.keyClick(view.table, Qt.Key_Delete)
        view.field.setText("ana")
        view.find_next()
        self.assertEqual(view.table.currentIndex().row(), 1)

    def test_recovery_conflict_and_a_csv_the_table_cannot_hold(self):
        path = self.file("a.ods", ods())
        first = self.open(path)
        first.text.write({(1, 0): "Zoé"})
        first.keep_draft()
        self.answers = ["yes"]
        second = self.open(path)
        second.recover()
        self.assertEqual((grid(second.text.book)["A2"], second.modified()), ("Zoé", True))
        path.write_bytes(read(".ods", ods()).set(0, {(2, 0): "ailleurs"}))
        self.answers = ["cancel"]
        self.assertFalse(second.save())
        self.answers = ["reload"]
        self.assertFalse(second.save())
        self.assertEqual(grid(second.text.book)["A3"], "ailleurs")
        broken = self.file("b.csv", b'a;"b\n')
        self.assertNotIsInstance(self.open(broken), sheeteditor.SheetEditor)


if __name__ == "__main__":
    unittest.main()
