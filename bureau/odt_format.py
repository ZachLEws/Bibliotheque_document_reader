"""ODT for richdoc: the paragraphs and headings of content.xml, text chunk by text chunk."""
# Path from repository root: bureau/odt_format.py
import re

from .richdoc import BREAK, PLAIN, Paragraph, Slot, Zipped, escape, label, parse_xml
from .textfile import NotEditable
from .i18n import tr

NAMESPACES = {name: f"urn:oasis:names:tc:opendocument:xmlns:{uri}:1.0" for name, uri in
              (("office", "office"), ("text", "text"), ("table", "table"), ("style", "style"),
               ("fo", "xsl-fo-compatible"))}
SPECIAL = frozenset(("text:s", "text:tab", "text:line-break"))
MARKS = frozenset("text:" + x for x in (
    "soft-page-break bookmark bookmark-start bookmark-end reference-mark reference-mark-start reference-mark-end "
    "toc-mark toc-mark-start toc-mark-end alphabetical-index-mark alphabetical-index-mark-start "
    "alphabetical-index-mark-end user-index-mark user-index-mark-start user-index-mark-end").split())
ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
# (position in the format, attribute, value when on, the other attributes it needs)
PROPERTIES = (('fo:font-weight', "bold", "normal"), ('fo:font-style', "italic", "normal"),
              ('style:text-underline-style', "solid", "none"))


def unescape(text):
    def one(found):
        name = found[1]
        if name.startswith("#"):
            return chr(int(name[2:], 16) if name[1] in "xX" else int(name[1:]))
        return ENTITIES[name]
    return re.sub(r"&(#[xX]?[0-9a-fA-F]+|amp|lt|gt|quot|apos);", one, text)


class Odt(Zipped):
    part = "content.xml"

    def analyse(self, archive):
        if "META-INF/documentsignatures.xml" in self.names:
            raise NotEditable(tr("Ce document est signé : le modifier annulerait la signature."))
        mimetype = archive.read("mimetype") if "mimetype" in self.names else b""
        if mimetype.strip() != b"application/vnd.oasis.opendocument.text":
            raise NotEditable(tr("Ce fichier n’est pas un document texte OpenDocument."))
        manifest = self.read(archive, "META-INF/manifest.xml") or b""
        if b"encryption-data" in manifest:
            raise NotEditable(tr("Ce document est protégé par un mot de passe."))
        root = parse_xml(self.source)
        if root.name != "office:document-content" or any(
                root.get("xmlns:" + name) != uri for name, uri in NAMESPACES.items()):
            raise NotEditable(tr("Cette variante du format ODT n’est pas prise en charge."))
        if any(n.name == "text:changed-region" for n in root.all()):
            raise NotEditable(tr("Ce document contient des modifications suivies."))
        self.styles = {}  # name: (display name, parent, {bold, italic, underline}, starts a page)
        styles = self.read(archive, "styles.xml")
        for tree in ([parse_xml(styles)] if styles else []) + [root]:
            self.read_styles(tree)
        self.automatic = root.child("office:automatic-styles")
        self.added = {}  # (changes): name of an automatic style to add
        self.body = root.child("office:body")
        text = self.body.child("office:text")
        self.tables = 0
        self.blocks(text, "")

    # ------------------------------------------------ styles

    def read_styles(self, tree):
        for node in tree.all():
            if node.name not in ("style:style", "style:default-style"):
                continue
            properties = node.child("style:text-properties")
            found = {}
            if properties is not None:
                for n, (attribute, yes, no) in enumerate(PROPERTIES):
                    value = properties.get(attribute)
                    if value is not None:
                        found[n] = value != "none" if n == 2 else value == yes
            breaks = node.child("style:paragraph-properties")
            page = bool(node.get("style:master-page-name")) or breaks is not None and any(
                breaks.get(x, "auto") != "auto" for x in ("fo:break-before", "fo:break-after"))
            family = node.get("style:family")
            key = (family, node.get("style:name") if node.name == "style:style" else None)
            self.styles[key] = (node.get("style:display-name") or node.get("style:name", ""),
                                node.get("style:parent-style-name"), found, page)

    def chain(self, family, name, seen=()):
        """The styles from the root to this one."""
        if (family, name) not in self.styles or name in seen:
            return []
        style = self.styles[family, name]
        parents = self.chain(family, style[1], (*seen, name)) if name is not None else []
        if name is not None and not parents and (family, None) in self.styles:
            parents = [self.styles[family, None]]
        return [*parents, style]

    def styled(self, family, name, base):
        out = list(base)
        for style in self.chain(family, name):
            for n, value in style[2].items():
                out[n] = value
        return tuple(out)

    # ------------------------------------------------ the body

    def blocks(self, node, where):
        for child in node.children:
            if child.name in ("text:p", "text:h"):
                self.paragraph(child, where)
            elif child.name == "table:table":
                self.tables += 1
                table, row = self.tables, 0
                for line in (c for c in child.all() if c.name == "table:table-row"):
                    row, column = row + 1, 0
                    for cell in line.children:
                        if cell.name in ("table:table-cell", "table:covered-table-cell"):
                            column += 1
                            if cell.name == "table:table-cell":
                                self.blocks(cell, tr("Tableau {0} · ligne {1}, colonne {2}").format(table, row, column))
            elif child.name in ("text:list", "text:list-item", "text:list-header", "text:section", "text:numbered-paragraph"):
                if child.get("text:protected") not in ("true", "1"):
                    self.blocks(child, where)

    def paragraph(self, node, where):
        style = node.get("text:style-name")
        base = self.styled("paragraph", style, PLAIN)
        chain = self.chain("paragraph", style)
        heading = int(node.get("text:outline-level", "1")) if node.name == "text:h" else 0
        named = chain[-1] if chain else None
        name = named[0] if named else ""
        if named and re.fullmatch(r"P\d+", name) and named[1]:  # automatic style: show its parent
            name = self.styles.get(("paragraph", named[1]), (named[1],))[0]
        start = self.source[node.start:node.open_end]
        start = re.sub(rb"""\s+(?:xml:id|text:id)=("[^"]*"|'[^']*')""", b"", start)
        opened = start[:-2] + b">" if start.endswith(b"/>") else start
        closed = b"</" + node.name.encode() + b">"
        made = Paragraph(style=name, heading=heading, where=where, split=not any(s[3] for s in chain),
                         opened=opened, closed=closed)
        if node.open_end == node.end:
            made.slots.append(Slot(node.start, node.end, "empty", fmt=base, prefix=opened, suffix=closed,
                                   containers=()))
        else:
            self.space = True  # white space at the start of a paragraph is ignored
            self.chunks(node, made, base, ())
            if not made.slots:
                made.slots.append(Slot(node.close_start, node.close_start, "empty", fmt=base, containers=()))
        self.paragraphs.append(made)

    def characters(self, start, end):
        """The text between two tags, white space collapsed as the format says."""
        raw = self.source[start:end]
        if b"<" in raw:  # a comment or CDATA section
            raise NotEditable(tr("Ce document contient du XML que l’éditeur ne sait pas conserver."))
        text = re.sub("[ \t\r\n]+", " ", raw.decode("utf-8"))
        if self.space:
            text = text.lstrip(" ")
        if text:
            self.space = text.endswith(" ")
        return unescape(text)

    def words(self, node):
        out = []

        def walk(n):
            at = n.open_end
            for c in n.children:
                out.append(unescape(self.source[at:c.start].decode("utf-8")))
                walk(c)
                at = c.end
            out.append(unescape(self.source[at:n.close_start].decode("utf-8")))
        walk(node)
        return "".join(out)

    def chunks(self, node, paragraph, fmt, containers):
        chunk, at = [None, None, []], node.open_end  # start, end, texts

        def add(start, end, text):
            if chunk[0] is None:
                chunk[0] = start
            chunk[1] = end
            chunk[2].append(text)

        def flush():
            if chunk[0] is not None and "".join(chunk[2]):
                paragraph.slots.append(Slot(chunk[0], chunk[1], "text", "".join(chunk[2]), fmt, containers=containers))
            chunk[:] = [None, None, []]

        for child in [*node.children, None]:
            end = child.start if child is not None else node.close_start
            if end > at:
                add(at, end, self.characters(at, end))
            if child is None:
                break
            at = child.end
            if child.name in SPECIAL:
                self.space = False
                add(child.start, child.end, " " * int(child.get("text:c", "1")) if child.name == "text:s"
                    else "\t" if child.name == "text:tab" else BREAK)
                continue
            flush()
            if child.name in MARKS:
                continue
            if child.name in ("text:span", "text:a") and child.open_end != child.end:
                inner = fmt if child.name == "text:a" else self.styled("text", child.get("text:style-name"), fmt)
                closed = b"</" + child.name.encode() + b">"
                self.chunks(child, paragraph, inner,
                            (*containers, (self.source[child.start:child.open_end], closed)))
            elif child.name not in ("text:span", "text:a"):
                self.space = False
                kind = (tr("image ou objet") if child.name.startswith("draw:") else "note" if child.name == "text:note"
                        else "commentaire" if child.name.startswith("office:annotation") else "champ")
                shown = "" if kind != "champ" else self.words(child)
                paragraph.slots.append(Slot(child.start, child.end, "object", label(shown, tr(kind)), containers=containers))
        flush()

    # ------------------------------------------------ writing

    def style_for(self, changes):
        """The name of an automatic text style making these changes."""
        if changes not in self.added:
            taken = {name for family, name in self.styles} | set(self.added.values())
            n = 1
            while f"Bib{n}" in taken:
                n += 1
            self.added[changes] = f"Bib{n}"
        return self.added[changes]

    def render(self, paragraph, slot, text, fmt):
        out, parts = [], re.split("([\t\u2028]| +)", text)
        for n, part in enumerate(parts):
            if part == "\t":
                out.append("<text:tab/>")
            elif part == BREAK:
                out.append("<text:line-break/>")
            elif part.startswith(" "):
                # one space between two words stays a space; any other must be spelled out
                if len(part) == 1 and parts[n - 1] and n + 1 < len(parts) and parts[n + 1]:
                    out.append(" ")
                else:
                    out.append(f'<text:s text:c="{len(part)}"/>' if len(part) > 1 else "<text:s/>")
            else:
                out.append(escape(part))
        body = "".join(out)
        changes = tuple((n, want) for n, (want, had) in enumerate(zip(fmt, slot.fmt)) if want != had)
        if changes:
            body = f'<text:span text:style-name="{self.style_for(changes)}">{body}</text:span>'
        return body.encode("utf-8")

    def separator(self, paragraph, slot):
        containers = slot.data.get("containers", ())
        return (b"".join(close for _, close in reversed(containers)) + paragraph.data["closed"]
                + paragraph.data["opened"] + b"".join(opened for opened, _ in containers))

    def pack(self, patches):
        if self.added:
            styles = []
            for changes, name in self.added.items():
                properties = []
                for n, want in changes:
                    attribute, yes, no = PROPERTIES[n]
                    properties.append(f'{attribute}="{yes if want else no}"')
                    if n == 2 and want:
                        properties.append('style:text-underline-width="auto" style:text-underline-color="font-color"')
                styles.append(f'<style:style style:name="{name}" style:family="text">'
                              f'<style:text-properties {" ".join(properties)}/></style:style>')
            made = "".join(styles).encode("utf-8")
            node = self.automatic
            wrapped = b"<office:automatic-styles>" + made + b"</office:automatic-styles>"
            if node is None:
                patches = [*patches, (self.body.start, self.body.start, wrapped)]
            elif node.open_end == node.end:
                patches = [*patches, (node.start, node.end, wrapped)]
            else:
                patches = [*patches, (node.close_start, node.close_start, made)]
        try:
            return super().pack(patches)
        finally:
            self.added = {}
