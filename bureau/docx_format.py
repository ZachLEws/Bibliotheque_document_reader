"""DOCX for richdoc: paragraphs of word/document.xml, run by run."""
# Path from repository root: bureau/docx_format.py
import re

from .richdoc import BREAK, PLAIN, Paragraph, Slot, Zipped, escape, label, parse_xml
from .textfile import NotEditable
from .i18n import tr

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
# invisible marks between runs: they stay where they are
MARKS = frozenset("w:" + x for x in (
    "pPr proofErr bookmarkStart bookmarkEnd commentRangeStart commentRangeEnd permStart permEnd "
    "moveFromRangeStart moveFromRangeEnd moveToRangeStart moveToRangeEnd").split())
SILENT = frozenset(("w:rPr", "w:commentReference", "w:annotationRef", "w:lastRenderedPageBreak"))
# order of the properties of a run, as the schema wants it
ORDER = ("rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid "
         "vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs "
         "em lang eastAsianLayout specVanish oMath rPrChange").split()


def on(node):
    return node.get("w:val") not in ("0", "false", "off", "none")


def toggles(rpr, base):
    """base, changed by what these run properties say."""
    if rpr is None:
        return base
    out = list(base)
    for n, name in enumerate(("w:b", "w:i", "w:u")):
        node = rpr.child(name)
        if node is not None:
            out[n] = on(node)
    return tuple(out)


class Docx(Zipped):
    part = "word/document.xml"

    def analyse(self, archive):
        if any(n.startswith("_xmlsignatures/") for n in self.names):
            raise NotEditable(tr("Ce document est signé : le modifier annulerait la signature."))
        settings = self.read(archive, "word/settings.xml")
        if settings:
            for node in parse_xml(settings).all():
                if node.name == "w:trackRevisions" and on(node):
                    raise NotEditable(tr("Le suivi des modifications est activé dans ce document."))
                if node.name == "w:documentProtection" and node.get("w:enforcement") in ("1", "true", "on"):
                    raise NotEditable(tr("Ce document est protégé contre les modifications."))
        root = parse_xml(self.source)
        if root.name != "w:document" or root.get("xmlns:w") != W:
            raise NotEditable(tr("Cette variante du format DOCX n’est pas prise en charge."))
        self.read_styles(self.read(archive, "word/styles.xml"))
        self.depth, self.tables = 0, 0  # depth: of fields open across paragraphs
        self.blocks(root.child("w:body"), "")

    # ------------------------------------------------ styles

    def read_styles(self, data):
        self.styles, self.default, self.base = {}, None, PLAIN
        if not data:
            return
        root = parse_xml(data)
        for node in root.all():
            if node.name == "w:rPrDefault":
                self.base = toggles(node.child("w:rPr"), PLAIN)
            elif node.name == "w:style":
                name = node.child("w:name")
                based = node.child("w:basedOn")
                self.styles[node.get("w:styleId")] = (
                    name.get("w:val", "") if name else "", based.get("w:val") if based else None, node.child("w:rPr"))
                if node.get("w:type") == "paragraph" and node.get("w:default") in ("1", "true"):
                    self.default = node.get("w:styleId")

    def styled(self, key, base, seen=()):
        if key not in self.styles or key in seen:
            return base
        _, parent, rpr = self.styles[key]
        return toggles(rpr, self.styled(parent, base, (*seen, key)))

    # ------------------------------------------------ the body

    def blocks(self, node, where):
        for child in node.children:
            if child.name == "w:p":
                self.paragraph(child, where)
            elif child.name == "w:tbl":
                self.tables += 1
                table, row = self.tables, 0
                for line in (c for c in child.children if c.name == "w:tr"):
                    row, column = row + 1, 0
                    for tc in (c for c in line.children if c.name == "w:tc"):
                        column += 1
                        self.blocks(tc, tr("Tableau {0} · ligne {1}, colonne {2}").format(table, row, column))
            elif child.name in ("w:sdt", "w:customXml"):
                if any(c.name == "w:dataBinding" for c in child.all()):
                    continue  # Word would overwrite it from its data: left alone, not shown
                self.blocks(child.child("w:sdtContent") if child.name == "w:sdt" else child, where)

    def words(self, node):
        """The visible text inside an element."""
        out = []
        for c in node.all():
            if c.name in ("w:t", "w:delText", "m:t"):
                out.append(self.source[c.open_end:c.close_start].decode("utf-8"))
            elif c.name in ("w:tab", "w:br"):
                out.append(" ")
        return re.sub(r"&(amp|lt|gt|quot|apos);", lambda m: {"amp": "&", "lt": "<", "gt": ">", "quot": '"',
                                                            "apos": "'"}[m[1]], "".join(out))

    def kind(self, node):
        names = {c.name for c in node.all()}
        for wanted, kind in ((("w:drawing", "w:pict", "w:object"), tr("image ou objet")),
                             (("w:footnoteReference", "w:endnoteReference"), "note"), (("w:del",), tr("supprimé")),
                             (("w:ins",), tr("ajouté")), (("w:sdt",), tr("contrôle")), (("m:oMath",), tr("équation"))):
            if names & set(wanted) or node.name in wanted:
                return kind
        breaks = [c for c in node.all() if c.name == "w:br" and c.get("w:type") in ("page", "column")]
        return tr("saut de page") if breaks else tr("élément")

    def paragraph(self, node, where):
        ppr = node.child("w:pPr")
        chosen = ppr.child("w:pStyle") if ppr is not None else None
        style = chosen.get("w:val") if chosen is not None else self.default
        name = self.styles.get(style, ("",))[0]
        heading = re.match(r"heading (\d)", name.lower())
        heading = int(heading[1]) if heading else 1 if name.lower() == "title" else 0
        base = self.styled(style, self.base)
        cut = ppr is None or not any(ppr.child(x) is not None for x in ("w:sectPr", "w:pageBreakBefore", "w:pPrChange"))
        start = self.source[node.start:node.open_end]
        start = re.sub(rb"""\s+w14:(?:paraId|textId)=("[^"]*"|'[^']*')""", b"", start)  # unique in a document
        opened = start[:-2] + b">" if start.endswith(b"/>") else start
        properties = self.source[ppr.start:ppr.end] if ppr is not None else b""
        made = Paragraph(style=name, heading=heading, where=where, split=cut, opened=opened + properties)

        fields = sum(1 if c.get("w:fldCharType") == "begin" else -1 if c.get("w:fldCharType") == "end" else 0
                     for c in node.all() if c.name == "w:fldChar")
        inside, self.depth = self.depth > 0, self.depth + fields
        if inside or self.depth > 0:  # a field over several paragraphs, such as a table of contents
            content = [c for c in node.children if c.name != "w:pPr"]
            if content and self.words(node):
                made.slots.append(Slot(content[0].start, content[-1].end, "object", label(self.words(node), "champ")))
            made.split = False
        else:
            self.runs(node, made, base, ())
        if not made.slots:
            if node.open_end == node.end:  # <w:p/>
                made.slots.append(Slot(node.start, node.end, "empty", fmt=base, rpr=b"", prefix=opened,
                                       suffix=b"</w:p>", containers=()))
            else:
                made.slots.append(Slot(node.close_start, node.close_start, "empty", fmt=base, rpr=b"", containers=()))
        self.paragraphs.append(made)

    def runs(self, node, paragraph, base, containers):
        field, level = None, 0
        for child in node.children:
            types = [c.get("w:fldCharType") for c in child.all() if c.name == "w:fldChar"]
            if level or "begin" in types:  # a whole field is one protected object
                field = field or [child, []]
                field[1].append(self.words(child))
                level += types.count("begin") - types.count("end")
                if level <= 0:
                    paragraph.slots.append(Slot(field[0].start, child.end, "object",
                                                label("".join(field[1]), "champ"), containers=containers, rpr=b""))
                    field, level = None, 0
                continue
            if child.name in MARKS:
                continue
            if child.name == "w:hyperlink" and not containers and child.open_end != child.end:
                opened = self.source[child.start:child.open_end]
                self.runs(child, paragraph, base, ((opened, b"</w:hyperlink>"),))
            elif child.name == "w:r":
                self.run(child, paragraph, base, containers)
            else:
                paragraph.slots.append(Slot(child.start, child.end, "object", label(self.words(child), self.kind(child)),
                                            containers=containers, rpr=b""))

    def run(self, node, paragraph, base, containers):
        text, plain = [], True
        rpr = node.child("w:rPr")
        for c in node.children:
            if c.name == "w:t":
                text.append(self.words(c))
            elif c.name == "w:tab":
                text.append("\t")
            elif c.name == "w:br" and set(c.attrs) <= {"w:type"} and c.get("w:type") in (None, "textWrapping"):
                text.append(BREAK)
            elif c.name not in SILENT:
                plain = False
        fmt = toggles(rpr, self.styled(rpr.child("w:rStyle").get("w:val"), base)
                      if rpr is not None and rpr.child("w:rStyle") is not None else base)
        properties = self.source[rpr.start:rpr.end] if rpr is not None else b""
        if not plain:
            paragraph.slots.append(Slot(node.start, node.end, "object", label(self.words(node), self.kind(node)),
                                        containers=containers, rpr=b""))
        elif text and "".join(text):
            paragraph.slots.append(Slot(node.start, node.end, "text", "".join(text), fmt, rpr=properties,
                                        rprnode=rpr, containers=containers))

    # ------------------------------------------------ writing

    def properties(self, slot, fmt):
        """The run properties of the slot, with the bold, italic and underline asked for."""
        old = slot.data.get("rpr", b"")
        if fmt == slot.fmt:
            return old
        rpr = slot.data.get("rprnode")
        parts = [(c.name[2:] if c.name.startswith("w:") else c.name, self.source[c.start:c.end])
                 for c in (rpr.children if rpr is not None else [])]
        for names, want, had, yes, no in zip(
                (("b", "bCs"), ("i", "iCs"), ("u",)), fmt, slot.fmt,
                (b"<w:b/><w:bCs/>", b"<w:i/><w:iCs/>", b'<w:u w:val="single"/>'),
                (b'<w:b w:val="0"/><w:bCs w:val="0"/>', b'<w:i w:val="0"/><w:iCs w:val="0"/>', b'<w:u w:val="none"/>')):
            if want != had:
                parts = [p for p in parts if p[0] not in names]
                parts.append((names[0], yes if want else no))
        parts.sort(key=lambda p: ORDER.index(p[0]) if p[0] in ORDER else len(ORDER) - 2)
        return b"<w:rPr>" + b"".join(p[1] for p in parts) + b"</w:rPr>"

    def render(self, paragraph, slot, text, fmt):
        body = []
        for part in re.split("([\t\u2028])", text):
            if part == "\t":
                body.append("<w:tab/>")
            elif part == BREAK:
                body.append("<w:br/>")
            elif part:
                body.append(f'<w:t xml:space="preserve">{escape(part)}</w:t>')
        return b"<w:r>" + self.properties(slot, fmt) + "".join(body).encode("utf-8") + b"</w:r>"

    def separator(self, paragraph, slot):
        containers = slot.data.get("containers", ())
        return (b"".join(close for _, close in reversed(containers)) + b"</w:p>" + paragraph.data["opened"]
                + b"".join(opened for opened, _ in containers))
