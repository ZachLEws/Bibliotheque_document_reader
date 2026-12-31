import io
import os
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bureau import editor, richdoc, richeditor, textfile
from test_editor import Folder

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
     'xmlns:x="urn:unknown"')
DOCX_BODY = (
    '<w:p><w:pPr><w:pStyle w:val="Titre1"/></w:pPr><w:r><w:t>Plan</w:t></w:r></w:p>'
    '<w:p><w:bookmarkStart w:id="0" w:name="ici"/><w:r><w:t xml:space="preserve">Lire </w:t></w:r>'
    '<w:r><w:rPr><w:color w:val="FF0000"/></w:rPr><w:t>un conte</w:t></w:r><w:bookmarkEnd w:id="0"/>'
    '<w:r><w:drawing><x:picture/></w:drawing></w:r><x:extra keep="1"/></w:p>'
    '<w:tbl><w:tblPr><x:look/></w:tblPr><w:tr><w:tc><w:p><w:r><w:t>15 min</w:t></w:r></w:p></w:tc>'
    '<w:tc><w:p/></w:tc></w:tr></w:tbl><w:sectPr/>')
ODF = "urn:oasis:names:tc:opendocument:xmlns:"
ODT_BODY = (
    '<text:h text:style-name="Titre" text:outline-level="1">Plan</text:h>'
    '<text:p text:style-name="P1">Lire <text:span text:style-name="T1">un conte</text:span>'
    '<draw:frame draw:name="image"/> <text:bookmark text:name="ici"/>ensuite</text:p>'
    '<table:table><table:table-row><table:table-cell><text:p>15 min</text:p></table:table-cell>'
    '<table:table-cell><text:p/></table:table-cell></table:table-row></table:table>')
RTF = (rb"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0 Arial;}}{\stylesheet{\s1 heading 1;}}{\header En-t\'eate\par}"
       rb"\pard\s1\b Plan\b0\par" b"\r\n"
       rb"\pard Lire {\b un conte}{\*\bkmkstart ici}{\pict\pngblip 89504e47}\par" b"\r\n"
       rb"\trowd\cellx1000\cellx2000\pard\intbl 15 min\cell\cell\row\pard Fin\par}")


def package(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name, text, zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED)
    return out.getvalue()


def docx(body=DOCX_BODY, **extra):
    return package({"word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}'
                    '</w:body></w:document>',
                    "word/styles.xml": f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Titre1">'
                    '<w:name w:val="heading 1"/><w:rPr><w:b/></w:rPr></w:style></w:styles>',
                    "word/header1.xml": "<header/>", "word/media/image1.png": "png", **extra})


def odt(body=ODT_BODY, **extra):
    names = "".join(f' xmlns:{n}="{ODF}{u}:1.0"' for n, u in (
        ("office", "office"), ("text", "text"), ("table", "table"), ("style", "style"), ("draw", "drawing"),
        ("fo", "xsl-fo-compatible")))
    content = (f'<office:document-content{names}><office:automatic-styles>'
               '<style:style style:name="T1" style:family="text"><style:text-properties fo:font-weight="bold"/>'
               '</style:style><style:style style:name="P1" style:family="paragraph" '
               'style:parent-style-name="Standard"/></office:automatic-styles>'
               f'<office:body><office:text>{body}</office:text></office:body></office:document-content>')
    return package({"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": content,
                    "styles.xml": f'<office:document-styles{names}><office:styles><style:style style:name="Titre" '
                    'style:family="paragraph"><style:text-properties fo:font-weight="bold"/></style:style>'
                    '</office:styles></office:document-styles>', **extra})


MAKE = {".docx": docx(), ".odt": odt(), ".rtf": RTF}


def read(suffix, data):
    return richdoc.parse(suffix, data)


def texts(model):
    return ["".join(s.text for s in segs) for _, segs in model.initial()]


def change(content, old, new=None, fmt=None):
    for _, segs in content:
        for n, seg in enumerate(segs):
            if old in seg.text:
                segs[n] = seg._replace(text=seg.text if new is None else seg.text.replace(old, new),
                                       fmt=seg.fmt if fmt is None else fmt)
                return content
    raise AssertionError(old)


def part(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name).decode("utf-8")


class FormatTests(unittest.TestCase):
    def test_an_unchanged_document_is_the_same_file(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                self.assertIs(model.serialize(model.initial()), data)

    def test_headings_styles_and_tables_are_read(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                found = texts(model)
                self.assertEqual(found[0], "Plan")
                self.assertEqual((model.paragraphs[0].heading > 0, model.paragraphs[0].slots[0].fmt[0]), (True, True))
                cell = found.index("15 min")
                self.assertEqual(model.paragraphs[cell].where, "Tableau 1 · ligne 1, colonne 1")
                self.assertEqual(model.paragraphs[cell + 1].where, "Tableau 1 · ligne 1, colonne 2")

    def test_text_and_formatting_change_and_the_rest_is_kept(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                content = change(model.initial(), "un conte", "une « fable » 😀 {\\}  <&>")
                change(content, "Lire", fmt=(False, True, True))
                change(content, "15 min", "20 min", (True, False, False))
                made = model.serialize(content)
                after = read(suffix, made)
                self.assertEqual(richdoc.signature(s for _, s in after.initial()),
                                 richdoc.signature(s for _, s in content))
                self.assertEqual(after.paragraphs[0].heading > 0, True)
                if suffix == ".rtf":
                    for kept in (rb"{\header En-t\'eate\par}", rb"{\*\bkmkstart ici}{\pict\pngblip 89504e47}",
                                 rb"\trowd\cellx1000\cellx2000", rb"\pard\s1\b Plan\b0\par"):
                        self.assertIn(kept, made)
                    continue
                main = model.part
                with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(io.BytesIO(made)) as new:
                    self.assertEqual(old.namelist(), new.namelist())
                    self.assertEqual([n for n in old.namelist() if old.read(n) != new.read(n)], [main])
                xml = part(made, main)
                for kept in (('<w:drawing><x:picture/></w:drawing>', '<x:extra keep="1"/>', 'w:name="ici"',
                              '<w:color w:val="FF0000"/>', '<x:look/>', '<w:pStyle w:val="Titre1"/>')
                             if suffix == ".docx" else
                             ('<draw:frame draw:name="image"/>', '<text:bookmark text:name="ici"/>', 'style-name="T1"',
                              'style-name="P1"', 'style-name="Titre"', 'fo:font-style="italic"')):
                    self.assertIn(kept, xml)

    def test_enter_adds_a_paragraph_of_the_same_style(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                content = model.initial()
                number, segs = content[1]
                first = segs[0]
                content[1:2] = [(number, [first._replace(text="Li")]),
                                (number, [first._replace(text="re "), *segs[1:]])]
                made = read(suffix, model.serialize(content))
                self.assertEqual(texts(made)[1:3], ["Li", "".join(s.text for s in content[2][1])])
                self.assertEqual(len(texts(made)), len(texts(model)) + 1)

    def test_text_can_be_added_to_an_empty_cell(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                content = model.initial()
                cell = texts(model).index("15 min") + 1
                content[cell][1].append(richdoc.Seg(None, None, "neuf", richdoc.PLAIN))
                self.assertEqual(texts(read(suffix, model.serialize(content)))[cell], "neuf")

    def test_protected_objects_and_paragraphs_cannot_be_lost(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                model = read(suffix, data)
                without = [(n, [s for s in segs if s.obj is None]) for n, segs in model.initial()]
                for content in (without, model.initial()[1:]):
                    with self.assertRaises(textfile.NotEditable):
                        model.serialize(content)

    def test_a_field_is_one_protected_object(self):
        body = ('<w:p><w:r><w:t>p. </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                '<w:r><w:instrText>PAGE</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
                '<w:r><w:t>3</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
        model = read(".docx", docx(body))
        self.assertEqual(texts(model), ["p. ⟦champ : 3⟧"])
        made = model.serialize(change(model.initial(), "p. ", "page "))
        self.assertIn(body[body.index('<w:r><w:fldChar'):], part(made, "word/document.xml"))

    def test_what_cannot_be_preserved_is_not_opened(self):
        settings = f'<w:settings {W}>%s</w:settings>'
        cases = {
            "tracked": (".docx", docx(**{"word/settings.xml": settings % "<w:trackRevisions/>"})),
            "protected": (".docx", docx(**{"word/settings.xml": settings %
                                           '<w:documentProtection w:edit="readOnly" w:enforcement="1"/>'})),
            "signed": (".docx", docx(**{"_xmlsignatures/sig1.xml": "<s/>"})),
            "encrypted": (".docx", b"\xd0\xcf\x11\xe0" + bytes(200)),
            "broken": (".docx", docx("<w:p>")),
            "odt tracked": (".odt", odt('<text:tracked-changes><text:changed-region/></text:tracked-changes>')),
            "odt signed": (".odt", odt(**{"META-INF/documentsignatures.xml": "<s/>"})),
            "rtf revision": (".rtf", rb"{\rtf1 {\revised new}\par}"),
            "rtf truncated": (".rtf", rb"{\rtf1 text"),
            "not rtf": (".rtf", b"text"),
            "legacy": (".doc", b"\xd0\xcf\x11\xe0"),
        }
        for name, (suffix, data) in cases.items():
            with self.subTest(name), self.assertRaises(textfile.NotEditable):
                read(suffix, data)
        self.assertFalse(richdoc.editable("a.doc"))
        self.assertIn("Lecture seule", richdoc.read_only_reason("a.DOC"))


class DocumentEditorTests(Folder):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.answers = []
        patcher = mock.patch.object(editor, "ask", lambda *_: self.answers.pop(0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self, path):
        window = richeditor.DocumentEditor(path, recovery=self.copies)
        self.addCleanup(self.discard, window)
        window.show()
        return window

    def discard(self, window):
        import shiboken6
        if shiboken6.isValid(window):
            window.closed = True
            window.close()

    def select(self, window, what, length=None):
        area = window.text
        cursor = area.document().find(what)
        self.assertFalse(cursor.isNull(), what)
        if length is not None:
            start = cursor.selectionStart()
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.KeepAnchor)
        area.setTextCursor(cursor)
        return area

    def test_edit_save_and_reopen_each_format(self):
        for suffix, data in MAKE.items():
            with self.subTest(suffix):
                path = self.file("a" + suffix, data)
                window = self.open(path)
                self.assertFalse(window.modified())
                area = self.select(window, "conte")
                QTest.keyClicks(area, "poeme")
                self.select(window, "poeme")
                window.toggle(2)
                self.assertTrue(window.modified())
                self.assertTrue(window.save())
                again = self.open(path)
                self.assertIn("un poeme", again.text.toPlainText())
                found = [s for _, segs in again.text.content() for s in segs if "poeme" in s.text]
                self.assertEqual(found[0].fmt, (suffix != ".docx", False, True))  # DOCX: coloured, not bold
                kept = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("copie-*")]
                self.assertEqual(kept, [data])
                # a second save, and undoing back to what was opened
                while window.text.document().isUndoAvailable():
                    window.text.undo()
                self.assertTrue(window.modified())
                self.assertTrue(window.save())
                self.assertEqual(path.read_bytes(), data)

    def test_typing_cannot_remove_structure(self):
        window = self.open(self.file("a.docx", MAKE[".docx"]))
        area, before = window.text, window.text.content()
        area.moveCursor(QTextCursor.Start)
        area.moveCursor(QTextCursor.NextBlock)
        QTest.keyClick(area, Qt.Key_Backspace)  # would join two paragraphs
        area.selectAll()
        QTest.keyClick(area, Qt.Key_Delete)
        area.cut()
        area.insert("x")
        self.select(window, "⟦image", 3)  # part of a protected object
        QTest.keyClick(area, Qt.Key_Delete)
        QTest.keyClicks(area, "x")
        self.assertEqual(area.content(), before)
        self.assertIn("protégés", window.status.text())

    def test_enter_and_paste_and_text_beside_an_object(self):
        path = self.file("a.docx", MAKE[".docx"])
        window = self.open(path)
        area = window.text
        cursor = area.document().find("⟧")
        cursor.clearSelection()
        area.setTextCursor(cursor)
        QTest.keyClicks(area, " fin")
        QTest.keyClick(area, Qt.Key_Return)
        area.insert("deux\ntrois")
        self.assertTrue(window.save())
        self.assertEqual(texts(richdoc.load(path).model)[1:4],
                         ["Lire un conte⟦image ou objet⟧ fin", "deux", "trois⟦élément⟧"])

    def test_conflict_recovery_and_save_as(self):
        path = self.file("a.odt", MAKE[".odt"])
        window = self.open(path)
        self.select(window, "conte").insert("poeme")
        window.keep_draft()
        self.answers = ["yes"]
        second = self.open(path)
        second.recover()
        self.assertIn("un poeme", second.text.toPlainText())
        self.assertTrue(second.modified())
        other = odt(ODT_BODY.replace("Plan", "Autre"))
        path.write_bytes(other)
        self.answers = ["cancel"]
        self.assertFalse(second.save())
        self.assertEqual(path.read_bytes(), other)
        target = self.folder / "copie"
        with mock.patch.object(editor.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(second.save_as())
        self.assertEqual(second.path, (self.folder / "copie.odt").resolve())
        self.assertIn("un poeme", "".join(texts(richdoc.load(second.path).model)))
        self.answers = ["reload"]
        self.assertFalse(window.save())
        self.assertIn("Autre", window.text.toPlainText())
        self.assertFalse(window.modified())


if __name__ == "__main__":
    unittest.main()
