import io
import os
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from bureau import actions, editor, richdoc, slideeditor, slides, textfile
from test_editor import Folder
from test_sheets import package, part

P = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
     'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
NOTES_LABEL = "Notes du présentateur"


def shape(kind, paragraphs):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Forme"/><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:x look="1"/></p:spPr><p:txBody><a:bodyPr/>{paragraphs}</p:txBody></p:sp>')


BODY = ('<a:p><a:pPr lvl="1"/><a:r><a:rPr lang="fr"/><a:t>Lire </a:t></a:r><a:r><a:rPr b="1"/><a:t>un conte</a:t></a:r></a:p>'
        '<a:p><a:r><a:t>Page </a:t></a:r><a:fld id="x" type="slidenum"><a:t>2</a:t></a:fld></a:p>')
PICTURE = '<p:pic><a:blip r:embed="img"/></p:pic><p:graphicFrame><a:graphicData uri="http://x/chart"/></p:graphicFrame>'


def pptx(sections="", **extra):
    def slide(shapes, after=""):
        return f'<p:sld {P}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld>{after}</p:sld>'

    def relations(*items):
        return "<Relationships>" + "".join(f'<Relationship Id="{i}" Type="http://x/{t}" Target="{to}"/>'
                                           for i, t, to in items) + "</Relationships>"
    titles = ["Le conte", "Images", "Fin"]
    parts = {
        "ppt/presentation.xml": f'<p:presentation {P}><p:sldIdLst>' + "".join(
            f'<p:sldId id="{256 + n}" r:id="r{n}"/>' for n in range(3)) + f'</p:sldIdLst>{sections}</p:presentation>',
        "ppt/_rels/presentation.xml.rels": relations(*((f"r{n}", "slide", f"slides/slide{n}.xml") for n in range(3))),
        "ppt/slides/slide0.xml": slide(shape("title", f'<a:p><a:r><a:t>{titles[0]}</a:t></a:r></a:p>')
                                       + shape("body", BODY), "<p:transition/>"),
        "ppt/slides/slide1.xml": slide(shape("title", f'<a:p><a:r><a:t>{titles[1]}</a:t></a:r></a:p>') + PICTURE),
        "ppt/slides/slide2.xml": slide(shape("title", '<a:p><a:endParaRPr sz="4000"/></a:p>')),
        "ppt/slides/_rels/slide0.xml.rels": relations(("n", "notesSlide", "../notesSlides/notesSlide1.xml")),
        "ppt/notesSlides/notesSlide1.xml": f'<p:notes {P}><p:cSld><p:spTree>'
        + shape("body", "<a:p><a:r><a:t>Parler lentement</a:t></a:r></a:p>") + "</p:spTree></p:cSld></p:notes>",
        "ppt/theme/theme1.xml": "<theme/>", "ppt/media/image1.png": "png", **extra}
    return package(parts)


ODF = "urn:oasis:names:tc:opendocument:xmlns:"


def odp():
    names = "".join(f' xmlns:{n}="{ODF}{u}:1.0"' for n, u in (
        ("office", "office"), ("text", "text"), ("draw", "drawing"), ("presentation", "presentation"), ("table", "table")))

    def frame(kind, content):
        return f'<draw:frame presentation:class="{kind}" draw:style-name="gr1"><draw:text-box>{content}</draw:text-box></draw:frame>'
    item = '<text:list-item><text:p text:style-name="P1">{}</text:p></text:list-item>'
    pages = [
        frame("title", "<text:p>Le conte</text:p>")
        + frame("outline", "<text:list>" + item.format('Lire <text:span text:style-name="T1">un conte</text:span>')
                + item.format("Page <text:page-number>2</text:page-number>") + "</text:list>")
        + "<presentation:notes>" + frame("notes", "<text:p>Parler lentement</text:p>") + "</presentation:notes>",
        frame("title", "<text:p>Images</text:p>") + '<draw:frame><draw:image href="Pictures/a.png"/></draw:frame>',
        frame("title", "<text:p/>")]
    body = "".join(f'<draw:page draw:name="page{n}" draw:master-page-name="M">{p}</draw:page>' for n, p in enumerate(pages))
    content = (f'<office:document-content{names}><office:body><office:presentation>{body}'
               '</office:presentation></office:body></office:document-content>')
    return package({"mimetype": "application/vnd.oasis.opendocument.presentation", "content.xml": content,
                    "styles.xml": "<styles/>", "Pictures/a.png": "png"})


def read(suffix, data):
    return slides.parse(suffix, data)


def box(deck, slide, containing):
    return next(n for n, b in enumerate(deck.slides[slide].boxes) if containing in b.text)


def changed_parts(old, new):
    with zipfile.ZipFile(io.BytesIO(old)) as a, zipfile.ZipFile(io.BytesIO(new)) as b:
        assert a.namelist() == b.namelist()
        return [n for n in a.namelist() if a.read(n) != b.read(n)]


class DeckTests(unittest.TestCase):
    def test_slides_text_and_notes_are_read(self):
        for suffix, data in ((".pptx", pptx()), (".odp", odp())):
            with self.subTest(suffix):
                deck = read(suffix, data)
                self.assertEqual([s.title for s in deck.slides[:2]], ["Le conte", "Images"])
                self.assertEqual([b.text for b in deck.slides[0].boxes],
                                 ["Le conte", "Lire un conte\nPage 2", "Parler lentement"]
                                 if suffix == ".pptx" else
                                 ["Le conte", "Lire un conte\nPage ⟦champ : 2⟧", "Parler lentement"])
                self.assertEqual(deck.slides[0].boxes[-1].label, NOTES_LABEL)
                self.assertIn("des images", deck.slides[1].kept)

    def test_text_edits_keep_formatting_and_every_other_part(self):
        for suffix, data in ((".pptx", pptx()), (".odp", odp())):
            with self.subTest(suffix):
                deck = read(suffix, data)
                number = box(deck, 0, "Lire")
                text = deck.slides[0].boxes[number].text
                new = text.replace("un conte", "une <fable>  & é") + "\nDessiner"
                new = new.replace("Lire ", "Dire ", 1)
                made = deck.set(0, number, new)
                self.assertEqual(read(suffix, made).slides[0].boxes[number].text, new)
                main = "ppt/slides/slide0.xml" if suffix == ".pptx" else "content.xml"
                self.assertEqual(changed_parts(data, made), [main])
                xml = part(made, main)
                kept = ('<a:rPr b="1"/>', '<a:x look="1"/>', '<a:pPr lvl="1"/>', 'type="slidenum"') \
                    if suffix == ".pptx" else ('text:style-name="T1"', 'draw:style-name="gr1"', "<text:page-number>2")
                for mark in kept:
                    self.assertIn(mark, xml)
                if suffix == ".odp":  # the new line is a bullet of its own
                    self.assertEqual(xml.count("<text:list-item>"), 3)
                notes = box(deck, 0, "Parler")
                made = deck.set(0, notes, "Très lentement\nPuis attendre")
                self.assertEqual(read(suffix, made).slides[0].boxes[notes].text, "Très lentement\nPuis attendre")

    def test_empty_shapes_line_breaks_and_removed_lines(self):
        for suffix, data in ((".pptx", pptx()), (".odp", odp())):
            with self.subTest(suffix):
                deck = read(suffix, data)
                if suffix == ".pptx":  # ODP keeps no paragraph in an empty placeholder
                    made = read(suffix, deck.set(2, 0, "Merci\u2028à tous"))
                    self.assertEqual(made.slides[2].boxes[0].text, "Merci\u2028à tous")
                    self.assertIn('<a:rPr sz="4000"/>', part(made.data, "ppt/slides/slide2.xml"))
                number = box(deck, 0, "Lire")
                second = deck.slides[0].boxes[number].text.split("\n")[1]
                self.assertRaises(textfile.NotEditable, deck.set, 0, number, "Lire un conte")  # the line has a field
                self.assertRaises(textfile.NotEditable, deck.set, 0, number, "Lire un conte\nPage 3")
                made = read(suffix, deck.set(0, number, second))
                self.assertEqual(made.slides[0].boxes[number].text, second) if suffix == ".odp" else None

    def test_slides_move_with_their_images_and_notes(self):
        for suffix, data in ((".pptx", pptx()), (".odp", odp())):
            with self.subTest(suffix):
                deck = read(suffix, data)
                made = deck.move(0, 2)
                after = read(suffix, made)
                self.assertEqual(after.outline(), [deck.outline()[n] for n in (1, 2, 0)])
                self.assertEqual(changed_parts(data, made),
                                 ["ppt/presentation.xml" if suffix == ".pptx" else "content.xml"])
                self.assertEqual(read(suffix, after.move(2, 0)).outline(), deck.outline())

    def test_what_cannot_be_preserved(self):
        deck = read(".pptx", pptx('<p:extLst><p14:sectionLst xmlns:p14="x"/></p:extLst>'))
        self.assertIn("sections", deck.fixed)
        self.assertRaises(textfile.NotEditable, deck.move, 0, 1)
        for suffix, data in ((".pptx", pptx(**{"ppt/vbaProject.bin": "x"})), (".pptx", b"\xd0\xcf\x11\xe0" + bytes(99)),
                             (".pptx", pptx(**{"_xmlsignatures/a.xml": "x"})), (".odp", pptx()), (".ppt", b"x")):
            with self.subTest(suffix), self.assertRaises(textfile.NotEditable):
                read(suffix, data)
        self.assertIn("Lecture seule", richdoc.read_only_reason("a.ppt"))


class SlideEditorTests(Folder):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        for target, name, value in ((editor, "ask", lambda *_: "yes"), (editor, "backup_root", lambda: self.copies)):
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

    def test_type_move_undo_save_and_recover(self):
        for suffix, data in ((".pptx", pptx()), (".odp", odp())):
            with self.subTest(suffix):
                path = self.file("a" + suffix, data)
                window = self.open(path)
                view = window.text
                self.assertIsInstance(window, slideeditor.SlideEditor)
                view.boxes[0].moveCursor(QTextCursor.Start)
                view.boxes[0].insertPlainText("Titre : ")
                self.assertTrue(window.modified())  # even before the pause that applies it
                view.move_slide(1)
                self.assertEqual(view.current, 1)
                self.assertEqual(view.list.item(1).text(), "2. Titre : Le conte")
                view.undo()
                view.undo()
                self.assertFalse(window.modified())
                view.redo()
                view.redo()
                window.keep_draft()
                other = self.open(path)
                other.recover()
                self.assertEqual(other.text.book.slides[1].title, "Titre : Le conte")
                self.assertTrue(window.save())
                self.assertEqual([s.title for s in slides.load(path).book.slides][:2], ["Images", "Titre : Le conte"])
                kept = [x.read_bytes() for x in textfile.folder_for(self.copies, path).glob("copie-*")]
                self.assertEqual(kept, [data])

    def test_a_refused_change_is_shown_and_put_back(self):
        window = self.open(self.file("a.pptx", pptx()))
        view = window.text
        view.boxes[1].setPlainText("Lire un conte")
        view.commit()
        self.assertEqual(view.boxes[1].raw(), "Lire un conte\nPage 2")
        self.assertIn("protégé", window.status.text())
        self.assertFalse(window.modified())


if __name__ == "__main__":
    unittest.main()
