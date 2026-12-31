"""PPTX for slides."""
# Path from repository root: bureau/pptx_format.py
import posixpath
import re

from .richdoc import BREAK, escape, parse_xml, spliced
from .sheets import parts_of, repacked
from .slides import Box, Deck, Paragraph, Run, Slide
from .textfile import NotEditable
from .xlsx_format import inner
from .i18n import tr

MAIN = "http://schemas.openxmlformats.org/presentationml/2006/main"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
PLACEHOLDERS = {"title": tr("Titre"), "ctrTitle": tr("Titre"), "subTitle": "Sous-titre", "body": tr("Texte"), "ftr": tr("Pied de page"),
                "dt": "Date", "sldNum": tr("Numéro")}


def relations(parts, part):
    """{id: (type, part)} of the relationships of a part."""
    folder, name = posixpath.split(part)
    source = parts.get(posixpath.join(folder, "_rels", name + ".rels"))
    found = {}
    for node in parse_xml(source).children if source else []:
        target = node.get("Target", "")
        if node.get("TargetMode") != "External":
            target = target[1:] if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        found[node.get("Id")] = (node.get("Type", "").rsplit("/", 1)[-1], target)
    return found


class Pptx(Deck):
    def __init__(self, data):
        super().__init__(data)
        self.parts = parts = parts_of(data)
        if any(n.startswith("_xmlsignatures/") for n in parts):
            raise NotEditable(tr("Cette présentation est signée : la modifier annulerait la signature."))
        if any(n.endswith("vbaProject.bin") for n in parts):
            raise NotEditable(tr("Cette présentation contient des macros."))
        if "ppt/presentation.xml" not in parts:
            raise NotEditable(tr("Ce fichier n’est pas une présentation PPTX."))
        self.main = parts["ppt/presentation.xml"]
        root = parse_xml(self.main)
        if root.name != "p:presentation" or root.get("xmlns:p") != MAIN:
            raise NotEditable(tr("Cette variante du format PPTX n’est pas prise en charge."))
        rels = relations(parts, "ppt/presentation.xml")
        listed = root.child("p:sldIdLst")
        self.ids = [n for n in listed.children if n.name == "p:sldId"] if listed else []
        if any(n.name.endswith("sectionLst") for n in root.all()):
            self.fixed = tr("La présentation est divisée en sections : change l’ordre dans ton logiciel de présentation.")
        for node in self.ids:
            self.read_slide(rels[node.get("r:id")][1])

    def read_xml(self, part):
        source = self.parts[part]
        root = parse_xml(source)
        if root.get("xmlns:p") != MAIN or root.get("xmlns:a") != DRAWING:
            raise NotEditable(tr("Cette variante du format PPTX n’est pas prise en charge."))
        self.sources[part] = source
        return source, root

    def read_slide(self, part):
        source, root = self.read_xml(part)
        boxes, kept = [], []
        self.walk(source, root.child("p:cSld").child("p:spTree"), boxes, kept)
        if root.child("p:transition") is not None or root.child("p:timing") is not None \
                or any(n.name == "p:transition" for n in root.all()):
            kept.append(tr("transitions ou animations"))
        self.slides.append(Slide(part, boxes, list(dict.fromkeys(kept))))
        for kind, target in relations(self.parts, part).values():
            if kind == "notesSlide" and target in self.parts:
                self.read_notes(part, target)

    def read_notes(self, slide_part, part):
        """The notes live in a file of their own: they are shown as one more box of the slide."""
        source, root = self.read_xml(part)
        for shape in root.child("p:cSld").child("p:spTree").all():
            if shape.name == "p:sp" and any(n.name == "p:ph" and n.get("type") == "body" for n in shape.all()):
                body = shape.child("p:txBody")
                if body is not None:
                    box = self.box(source, body, tr("Notes du présentateur"))
                    box.part = part
                    self.slides[-1].boxes.append(box)
                    return

    def walk(self, source, tree, boxes, kept):
        for node in tree.children:
            if node.name == "p:grpSp":
                self.walk(source, node, boxes, kept)
            elif node.name == "p:sp":
                body = node.child("p:txBody")
                if body is None:
                    continue
                holder = next((n for n in node.all() if n.name == "p:ph"), None)
                named = next((n for n in node.all() if n.name == "p:cNvPr"), None)
                label = PLACEHOLDERS.get(holder.get("type", "body"), "") if holder is not None else ""
                boxes.append(self.box(source, body, label or (named.get("name", tr("Forme")) if named else tr("Forme"))))
            elif node.name == "p:graphicFrame":
                table = next((n for n in node.all() if n.name == "a:tbl"), None)
                if table is None:
                    used = next((n.get("uri", "") for n in node.all() if n.name == "a:graphicData"), "")
                    kept.append(tr("un graphique") if "chart" in used else tr("un graphique SmartArt") if "diagram" in used
                                else tr("un objet incorporé"))
                    continue
                for r, row in enumerate((n for n in table.children if n.name == "a:tr"), 1):
                    for c, cell in enumerate((n for n in row.children if n.name == "a:tc"), 1):
                        body = cell.child("a:txBody")
                        if body is not None and not (cell.get("hMerge") or cell.get("vMerge")):
                            boxes.append(self.box(source, body, tr("Tableau · ligne {0}, colonne {1}").format(r, c)))
            elif node.name == "p:pic":
                media = any(n.name in ("a:videoFile", "a:audioFile") for n in node.all())
                kept.append(tr("un son ou une vidéo") if media else tr("des images"))
            elif node.name == "mc:AlternateContent":
                kept.append(tr("du contenu avancé (équation, encre…)"))
            elif node.name in ("p:contentPart", "p:cxnSp"):
                if node.name == "p:contentPart":
                    kept.append(tr("de l’encre"))

    def box(self, source, body, label):
        paragraphs, locked = [], ""
        for node in body.children:
            if node.name != "a:p":
                continue
            runs = []
            for child in node.children:
                if child.name in ("a:r", "a:fld"):
                    t, rpr = child.child("a:t"), child.child("a:rPr")
                    runs.append(Run(child.start, child.end, inner(source, t) if t else "",
                                    "field" if child.name == "a:fld" else "text",
                                    rpr=source[rpr.start:rpr.end] if rpr else b""))
                elif child.name == "a:br":
                    runs.append(Run(child.start, child.end, BREAK, "break"))
                elif child.name not in ("a:pPr", "a:endParaRPr"):
                    locked = tr("Ce texte contient un élément (équation…) qui ne permet pas de le modifier ici.")
                    runs.append(Run(child.start, child.end, tr("⟦élément⟧"), "field"))
            paragraphs.append(Paragraph(node, runs, source=source))
        return Box(label, paragraphs, locked)

    def part_of(self, index, number):
        return getattr(self.slides[index].boxes[number], "part", self.slides[index].part)

    def set(self, index, number, text):
        slide = self.slides[index]
        part, own = self.part_of(index, number), slide.part
        slide.part = part  # the notes are in another file than the slide
        try:
            return super().set(index, number, text)
        finally:
            slide.part = own

    # ------------------------------------------------------------ writing

    def runs(self, rpr, text):
        out = []
        for n, piece in enumerate(text.split(BREAK)):
            if n:
                out.append(b"<a:br>" + rpr + b"</a:br>")
            if piece:
                out.append(b"<a:r>" + rpr + b"<a:t>" + escape(piece).encode("utf-8") + b"</a:t></a:r>")
        return b"".join(out)

    def render(self, paragraph, run, text):
        return self.runs(run.data["rpr"], text)

    def properties(self, paragraph):
        """The run properties for text added to this paragraph or one like it."""
        for run in reversed(paragraph.runs):
            if run.kind == "text":
                return run.data["rpr"]
        source = paragraph.data["source"]
        end = paragraph.node.child("a:endParaRPr")
        if end is None:
            return b""
        return re.sub(rb"^<a:endParaRPr|</a:endParaRPr>$", lambda m: b"</a:rPr>" if m[0].startswith(b"</") else b"<a:rPr",
                      source[end.start:end.end])

    def fresh(self, paragraph, text):
        node, source = paragraph.node, paragraph.data["source"]
        made = self.runs(self.properties(paragraph), text)
        if node.open_end == node.end:  # <a:p/>
            return node.start, node.end, b"<a:p>" + made + b"</a:p>"
        end = node.child("a:endParaRPr")
        at = end.start if end is not None else node.close_start
        return at, at, made

    def copy(self, paragraph, text):
        source, node = paragraph.data["source"], paragraph.node
        ppr = node.child("a:pPr")
        return (b"<a:p>" + (source[ppr.start:ppr.end] if ppr else b"")
                + self.runs(self.properties(paragraph), text) + b"</a:p>")

    def reorder(self, order):
        patches = [(node.start, node.end, self.main[self.ids[n].start:self.ids[n].end])
                   for node, n in zip(self.ids, order)]
        return repacked(self.data, {"ppt/presentation.xml": spliced(self.main, patches)})
