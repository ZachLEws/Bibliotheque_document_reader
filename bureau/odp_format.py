"""ODP for slides. The text of a paragraph is read and written as in ODT documents."""
# Path from repository root: bureau/odp_format.py
import re

from . import richdoc
from .odt_format import Odt, unescape
from .richdoc import PLAIN, parse_xml, spliced
from .sheets import parts_of, repacked
from .slides import Box, Deck, Paragraph, Run, Slide
from .textfile import NotEditable
from .i18n import tr

CLASSES = {"title": tr("Titre"), "subtitle": "Sous-titre", "outline": tr("Plan"), "notes": tr("Notes du présentateur"),
           "footer": tr("Pied de page"), "date-time": "Date", "page-number": tr("Numéro")}


class Odp(Deck):
    # white space, line breaks, spans and fields work exactly as in a text document
    chunks, characters, words = Odt.chunks, Odt.characters, Odt.words

    def __init__(self, data):
        super().__init__(data)
        parts = parts_of(data)
        if parts.get("mimetype", b"").strip() != b"application/vnd.oasis.opendocument.presentation":
            raise NotEditable(tr("Ce fichier n’est pas une présentation OpenDocument."))
        if "META-INF/documentsignatures.xml" in parts:
            raise NotEditable(tr("Cette présentation est signée : la modifier annulerait la signature."))
        if b"encryption-data" in parts.get("META-INF/manifest.xml", b""):
            raise NotEditable(tr("Cette présentation est protégée par un mot de passe."))
        if any(n.startswith("Basic/") and b"script:module " in parts[n] for n in parts if n.endswith(".xml")):
            raise NotEditable(tr("Cette présentation contient des macros."))
        self.source = self.sources["content.xml"] = parts["content.xml"]
        root = parse_xml(self.source)
        if any(root.get("xmlns:" + name) != f"urn:oasis:names:tc:opendocument:xmlns:{uri}:1.0" for name, uri in
               (("office", "office"), ("text", "text"), ("draw", "drawing"), ("presentation", "presentation"))):
            raise NotEditable(tr("Cette variante du format ODP n’est pas prise en charge."))
        body = root.child("office:body").child("office:presentation")
        self.pages = [n for n in body.children if n.name == "draw:page"]
        for page in self.pages:
            boxes, kept, notes = [], [], []
            for node in page.children:
                if node.name == "presentation:notes":
                    self.walk(node, notes, [])
                elif node.name.startswith("anim:"):
                    kept.append(tr("transitions ou animations"))
                else:
                    self.shape(node, boxes, kept)
            boxes += [b for b in notes if b.label == tr("Notes du présentateur")]
            self.slides.append(Slide("content.xml", boxes, list(dict.fromkeys(kept))))

    def walk(self, node, boxes, kept):
        for child in node.children:
            self.shape(child, boxes, kept)

    def shape(self, node, boxes, kept):
        if node.name == "draw:g":
            return self.walk(node, boxes, kept)
        if not node.name.startswith("draw:"):
            return
        label = CLASSES.get(node.get("presentation:class"), node.get("draw:name") or tr("Forme"))
        if node.name != "draw:frame":
            return self.text_box(node, label, boxes)
        for child in node.children:
            if child.name == "draw:text-box":
                self.text_box(child, label, boxes)
            elif child.name == "table:table":
                for r, row in enumerate((n for n in child.all() if n.name == "table:table-row"), 1):
                    for c, cell in enumerate((n for n in row.children if n.name == "table:table-cell"), 1):
                        self.text_box(cell, tr("Tableau · ligne {0}, colonne {1}").format(r, c), boxes)
                return  # the picture beside a table is its copy for other programs
            elif child.name.startswith("draw:object"):
                kept.append(tr("un graphique ou un objet"))
                return
            elif child.name == "draw:image":
                kept.append(tr("des images"))
                return
            elif child.name == "draw:plugin":
                kept.append(tr("un son ou une vidéo"))
                return

    def text_box(self, node, label, boxes):
        paragraphs = []

        def collect(holder, chain):
            for child in holder.children:
                if child.name in ("text:p", "text:h"):
                    paragraphs.append(self.paragraph(child, [*chain, holder]))
                elif child.name in ("text:list", "text:list-item", "text:list-header"):
                    collect(child, [*chain, holder])
        collect(node, [])
        if paragraphs:
            boxes.append(Box(label, paragraphs))

    def paragraph(self, node, holders):
        unit = node
        for holder in reversed(holders):  # a list item goes with its paragraph, a list with its only item
            if holder.name not in ("text:list", "text:list-item", "text:list-header") or len(holder.children) != 1:
                break
            unit = holder
        made = richdoc.Paragraph()
        self.space = True
        if node.open_end != node.end:
            self.chunks(node, made, PLAIN, ())
        runs = [Run(s.start, s.end, s.text, "text" if s.kind == "text" else "field", slot=s) for s in made.slots]
        return Paragraph(node, runs, unit)

    def styled(self, family, name, base):
        return base  # formatting is not edited here

    def render(self, paragraph, run, text):
        return Odt.render(self, None, run.data["slot"], text, run.data["slot"].fmt) if text else b""

    def plain(self, text):
        return Odt.render(self, None, richdoc.Slot(0, 0), text, PLAIN)

    def opened(self, node):
        start = self.source[node.start:node.open_end]
        start = re.sub(rb"""\s+(?:xml:id|text:id)=("[^"]*"|'[^']*')""", b"", start)
        return start[:-2] + b">" if start.endswith(b"/>") else start

    def fresh(self, paragraph, text):
        node = paragraph.node
        if node.open_end == node.end:  # <text:p/>
            return node.start, node.end, self.opened(node) + self.plain(text) + b"</" + node.name.encode() + b">"
        return node.close_start, node.close_start, self.plain(text)

    def copy(self, paragraph, text):
        node, unit = paragraph.node, paragraph.unit
        # formatted like the last words of the paragraph: the spans around them are opened again
        slot = next((r.data["slot"] for r in reversed(paragraph.runs) if r.kind == "text"), None)
        containers = slot.data.get("containers", ()) if slot else ()
        made = (self.opened(node) + b"".join(opened for opened, _ in containers) + self.plain(text)
                + b"".join(closed for _, closed in reversed(containers)) + b"</" + node.name.encode() + b">")
        before = self.source[unit.start:node.start]
        before = re.sub(rb"""\s+xml:id=("[^"]*"|'[^']*')""", b"", before)
        return before + made + self.source[node.end:unit.end]

    def reorder(self, order):
        patches = [(page.start, page.end, self.source[self.pages[n].start:self.pages[n].end])
                   for page, n in zip(self.pages, order)]
        return repacked(self.data, {"content.xml": spliced(self.source, patches)})
