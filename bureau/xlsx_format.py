"""XLSX for sheets. Cells keep their bytes and style; only the edited ones are written."""
# Path from repository root: bureau/xlsx_format.py
import posixpath
import re
from datetime import datetime, timedelta

from . import formulas
from .richdoc import escape, parse_xml, spliced
from .sheets import Book, Sheet, number, parts_of, repacked
from .textfile import NotEditable
from .i18n import tr

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ERRORS = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A")
DATE_FORMATS = {14: "date", 15: "date", 16: "date", 17: "date", 18: "time", 19: "time", 20: "time", 21: "time",
                22: "datetime", 45: "time", 46: "time", 47: "time", 9: "percent", 10: "percent"}
ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d)(?::(\d\d))?)?")
ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


def unescape(text):
    def one(found):
        name = found[1]
        if name.startswith("#"):
            return chr(int(name[2:], 16) if name[1] in "xX" else int(name[1:]))
        return ENTITIES[name]
    return re.sub(r"&(#[xX]?[0-9a-fA-F]+|amp|lt|gt|quot|apos);", one, text)


def inner(source, node):
    return unescape(source[node.open_end:node.close_start].decode("utf-8").replace("\r\n", "\n"))


def attribute(tag, name, value):
    """The start tag with this attribute set, or removed when value is None."""
    tag = re.sub(rb"\s" + name.encode() + rb"""=("[^"]*"|'[^']*')""", b"", tag)
    if value is None:
        return tag
    end = -2 if tag.endswith(b"/>") else -1
    return tag[:end].rstrip() + f' {name}="{escape(str(value))}"'.encode("utf-8") + tag[end:]


def rich_text(source, node):
    """The text of a shared or inline string, without the phonetic guides."""
    out = []
    for child in node.children:
        if child.name == "t":
            out.append(inner(source, child))
        elif child.name == "r":
            out += [inner(source, t) for t in child.children if t.name == "t"]
    return "".join(out)


class Page:
    """One worksheet: its XML and where its cells are."""
    def __init__(self, part, source, root):
        self.part, self.source, self.root = part, source, root
        self.data = root.child("sheetData")
        self.rows, self.nodes, self.shared, self.arrays = {}, {}, {}, []


class Xlsx(Book):
    def __init__(self, data):
        super().__init__(data)
        self.parts = parts = parts_of(data)
        if any(n.startswith("_xmlsignatures/") for n in parts):
            raise NotEditable(tr("Ce classeur est signé : le modifier annulerait la signature."))
        if "xl/workbook.xml" not in parts:
            raise NotEditable(tr("Ce fichier n’est pas un classeur XLSX."))
        if any(n.endswith("vbaProject.bin") for n in parts):
            raise NotEditable(tr("Ce classeur contient des macros."))
        self.workbook = parse_xml(parts["xl/workbook.xml"])
        if self.workbook.name != "workbook" or self.workbook.get("xmlns") != MAIN:
            raise NotEditable(tr("Cette variante du format XLSX n’est pas prise en charge."))
        if self.workbook.child("workbookProtection") is not None:
            self.warnings.append(tr("La structure du classeur est protégée ; les cellules restent modifiables."))
        settings = self.workbook.child("workbookPr")
        self.epoch = datetime(1904, 1, 1) if settings is not None and settings.get("date1904") in ("1", "true") \
            else datetime(1899, 12, 30)
        rels = parse_xml(parts["xl/_rels/workbook.xml.rels"])
        targets = {r.get("Id"): posixpath.normpath(posixpath.join("xl", r.get("Target"))) if not r.get("Target").startswith("/")
                   else r.get("Target")[1:] for r in rels.children}
        self.strings = []
        if "xl/sharedStrings.xml" in parts:
            source = parts["xl/sharedStrings.xml"]
            self.strings = [rich_text(source, si) for si in parse_xml(source).children if si.name == "si"]
        self.read_styles()
        everywhere = ""
        if any(n.startswith(("xl/charts/", "xl/chartsheets/", "xl/pivotTables/", "xl/pivotCache/")) for n in parts):
            everywhere = tr("des graphiques ou des tableaux croisés")
        self.pages = []
        for node in self.workbook.child("sheets").children:
            part = targets[node.get("r:id")]
            source = parts[part]
            root = parse_xml(source)
            if root.name != "worksheet":
                raise NotEditable(tr("Ce classeur contient des feuilles que l’éditeur ne sait pas lire."))
            if root.get("xmlns") != MAIN:
                raise NotEditable(tr("Cette variante du format XLSX n’est pas prise en charge."))
            sheet, page = Sheet(unescape(node.get("name"))), Page(part, source, root)
            self.sheets.append(sheet)
            self.pages.append(page)
            self.read_page(sheet, page)
            present = {c.name for c in root.children}
            blocking = [label for names, label in (
                (("tableParts",), tr("des tableaux structurés")), (("drawing", "legacyDrawing", "picture"), tr("des images, formes ou commentaires")),
                (("extLst",), tr("des extensions d’Excel")), (("rowBreaks", "colBreaks"), tr("des sauts de page")),
                (("oleObjects", "controls"), tr("des objets")), (("customSheetViews", "scenarios", "dataConsolidate"), tr("des vues ou scénarios")))
                if present & set(names)]
            if page.arrays:
                blocking.append(tr("des formules matricielles"))
            if everywhere:
                blocking.append(everywhere)
            if blocking:
                sheet.fixed = (tr("Lignes et colonnes fixes : cette feuille contient ") + ", ".join(blocking)
                               + tr(", qui ne suivraient pas. Ajoute-les dans ton tableur."))
            if "sheetProtection" in present:
                sheet.readonly = tr("Cette feuille est protégée.")
        names = self.workbook.child("definedNames")
        texts = [inner(parts["xl/workbook.xml"], n) for n in (names.children if names else [])]
        texts += [t for s in self.sheets for t in s.cells.values() if t.startswith("=")]
        if any(re.search(r"(?:'[^']*:[^']*'|[\w.]+:[\w.]+)!", t) for t in texts):
            for sheet in self.sheets:
                sheet.fixed = sheet.fixed or tr("Lignes et colonnes fixes : des formules couvrent plusieurs feuilles.")
        self.check_size()

    # ------------------------------------------------------------ reading

    def read_styles(self):
        """The kind of each cell style: date, time, datetime, percent or None."""
        self.kinds = []
        source = self.parts.get("xl/styles.xml")
        if not source:
            return
        root = parse_xml(source)
        custom = {}
        formats = root.child("numFmts")
        for f in formats.children if formats else []:
            code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", unescape(f.get("formatCode", ""))).lower()
            date, time = bool(re.search("[yd]", code)), bool(re.search("[hs]", code))
            custom[f.get("numFmtId")] = "percent" if "%" in code else "datetime" if date and time else \
                "date" if date or "mmm" in code else "time" if time else None
        styles = root.child("cellXfs")
        for xf in styles.children if styles else []:
            key = xf.get("numFmtId", "0")
            self.kinds.append(custom[key] if key in custom else DATE_FORMATS.get(int(key)))

    def kind(self, node):
        n = int(node.get("s", "0")) if node is not None else 0
        return self.kinds[n] if n < len(self.kinds) else None

    def shown(self, raw, kind):
        """A stored number as the user types it."""
        if kind == "percent":
            return format(round(float(raw) * 100, 10), "g") + "%"
        if kind:
            moment = self.epoch + timedelta(seconds=round(float(raw) * 86400))
            if kind == "time" and float(raw) < 1:
                return f"{moment:%H:%M:%S}"
            if moment.hour or moment.minute or moment.second:
                return f"{moment:%Y-%m-%d %H:%M:%S}"
            return f"{moment:%Y-%m-%d}"
        return raw

    def read_page(self, sheet, page):
        for row in page.data.children:
            if row.name != "row" or not row.get("r"):
                raise NotEditable(tr("Cette feuille n’a pas la structure attendue."))
            r = int(row.get("r")) - 1
            page.rows[r] = row
            for cell in row.children:
                if cell.name != "c" or not cell.get("r"):
                    raise NotEditable(tr("Cette feuille n’a pas la structure attendue."))
                at = formulas.position(cell.get("r"))
                page.nodes[at] = cell
                f = cell.child("f")
                if f is not None and f.get("t") == "shared" and f.get("ref"):
                    page.shared[f.get("si")] = (at, inner(page.source, f))
                if f is not None and f.get("t") in ("array", "dataTable"):
                    page.arrays.append(f.get("ref") or cell.get("r"))
        for at, cell in page.nodes.items():
            f, v = cell.child("f"), cell.child("v")
            raw = inner(page.source, v) if v is not None else ""
            kind = cell.get("t", "n")
            if kind == "s" and raw:
                value = self.strings[int(raw)]
            elif kind == "inlineStr":
                value = rich_text(page.source, cell.child("is")) if cell.child("is") else ""
            elif kind == "b":
                value = "TRUE" if raw == "1" else "FALSE"
            elif kind == "n" and raw:
                value = self.shown(raw, self.kind(cell))
            else:
                value = raw
            if f is None:
                if value:
                    text_like = kind in ("s", "inlineStr", "str")
                    if text_like and (value.startswith(("=", "'")) or number(value) is not None):
                        value = "'" + value  # keeps it text if typed again
                    sheet.cells[at] = value
                continue
            formula = inner(page.source, f)
            if f.get("t") == "shared" and not formula:
                (row, column), master = page.shared[f.get("si")]
                formula = formulas.offset(master, at[0] - row, at[1] - column)
            sheet.cells[at] = "=" + (formula or "…")
            sheet.results[at] = value
        for ref in page.arrays:
            first, _, last = ref.partition(":")
            (r1, c1), (r2, c2) = formulas.position(first), formulas.position(last or first)
            for r in range(r1, min(r2, r1 + 2000) + 1):
                for c in range(c1, min(c2, c1 + 200) + 1):
                    sheet.locked[r, c] = tr("Cette cellule fait partie d’une formule matricielle.")
        merges = page.root.child("mergeCells")
        for merge in merges.children if merges else []:
            first, _, last = merge.get("ref").partition(":")
            (r1, c1), (r2, c2) = formulas.position(first), formulas.position(last or first)
            for r in range(r1, min(r2, r1 + 500) + 1):
                for c in range(c1, min(c2, c1 + 100) + 1):
                    if (r, c) != (r1, c1):
                        sheet.locked[r, c] = tr("Cellule fusionnée avec {0}.").format(first)

    # ------------------------------------------------------------ writing

    def written(self, name, style, text, kind):
        """The XML of a cell holding what was typed."""
        attrs = f'<c r="{name}"' + (f' s="{style}"' if style else "")
        value = number(text)
        if not text:
            return f"{attrs}/>" if style else ""
        if text.startswith("=") and len(text) > 1:
            reason = formulas.problem(text[1:])
            if reason:
                raise NotEditable(reason)
            return f"{attrs}><f>{escape(text[1:])}</f></c>"
        if text.upper() in ERRORS:
            return f'{attrs} t="e"><v>{escape(text.upper())}</v></c>'
        if text.upper() in ("TRUE", "FALSE", "VRAI", "FAUX"):
            return f'{attrs} t="b"><v>{int(text.upper() in ("TRUE", "VRAI"))}</v></c>'
        if value is not None:
            return f"{attrs}><v>{value}</v></c>"
        if kind == "percent" and text.endswith("%") and number(text[:-1]) is not None:
            return f"{attrs}><v>{float(number(text[:-1])) / 100!r}</v></c>"
        if kind in ("date", "datetime", "time"):
            found = ISO.fullmatch(text.strip())
            clock = re.fullmatch(r"(\d\d?):(\d\d)(?::(\d\d))?", text.strip())
            if found:
                moment = datetime(*(int(x or 0) for x in found.groups()))
                return f"{attrs}><v>{(moment - self.epoch).total_seconds() / 86400:.10g}</v></c>"
            if clock and kind == "time":
                h, m, s = (int(x or 0) for x in clock.groups())
                return f"{attrs}><v>{(h * 3600 + m * 60 + s) / 86400:.10g}</v></c>"
        if text.startswith("'"):
            text = text[1:]
        return f'{attrs} t="inlineStr"><is><t xml:space="preserve">{escape(text).replace(chr(13), "")}</t></is></c>'

    def with_formula(self, page, node, name, formula):
        """The cell, renamed, with this formula and without its old result."""
        start = attribute(attribute(page.source[node.start:node.open_end], "r", name), "t", None)
        f = node.child("f")
        tag = page.source[f.start:f.open_end]
        if tag.endswith(b"/>"):
            tag = tag[:-2] + b">"
        for extra in ("t", "si", "ref") if f.get("t") == "shared" else ():
            tag = attribute(tag, extra, None)
        if f.get("t") == "array":
            tag = attribute(tag, "ref", self.moved_ref)
        return start + tag + escape(formula).encode("utf-8") + b"</f></c>"

    def apply(self, index, edits, change):
        target = self.sheets[index].name
        has_formulas = any(t.startswith("=") for s in self.sheets for t in s.cells.values()) \
            or any(t.startswith("=") for t in edits.values())
        changed = {}
        for n, (sheet, page) in enumerate(zip(self.sheets, self.pages)):
            mine = n == index
            if not (mine or has_formulas):
                continue
            patches = self.rebuild(sheet, page, edits if mine else {}, change if mine else None,
                                   (sheet.name, target, change) if change else None)
            if mine and change:
                patches += self.moved_marks(page, sheet.name, change)
            elif change:
                patches += self.moved_formulas(page, sheet.name, target, change)
            if mine and edits:
                patches += self.resized(page, edits)
            made = spliced(page.source, patches)
            if made != page.source:
                changed[page.part] = made
        changed.update(self.workbook_changes(target, change, has_formulas))
        return repacked(self.data, changed)

    def rebuild(self, sheet, page, edits, change, shifting):
        """A patch of sheetData holding the cells after the change."""
        cells = {}  # {(row, column): bytes}
        masters = {si for si, (at, _) in page.shared.items() if at in edits or change}
        self.moved_ref = None
        for at, node in page.nodes.items():
            to = list(at)
            if change:
                to[change.axis] = formulas.moved(to[change.axis], change)
                if to[change.axis] is None:
                    continue
            to, name = tuple(to), formulas.cell_name(*to)
            if at in edits:
                continue
            f = node.child("f")
            raw = page.source[node.start:node.end]
            if f is None:
                cells[to] = raw if to == at else attribute(page.source[node.start:node.open_end], "r", name) \
                    + page.source[node.open_end:node.end]
                continue
            formula = sheet.cells[at][1:]
            made = formulas.shift(formula, *shifting) if shifting else formula
            if f.get("t") == "array" and f.get("ref"):
                self.moved_ref = formulas.shift_ref(f.get("ref"), change) if change else f.get("ref")
            if f.get("t") == "dataTable":
                cells[to] = raw
                continue
            if f.get("t") == "shared" and f.get("si") not in masters:
                cells[to] = without_value(page, node)  # neither it nor its master moves
                continue
            cells[to] = self.with_formula(page, node, name, made)
        for at, text in edits.items():
            node = page.nodes.get(at)
            style = node.get("s") if node is not None else self.column_style(page, at)
            made = self.written(formulas.cell_name(*at), style, text, self.kind(node))
            if made:
                cells[at] = made.encode("utf-8")
        rows = {}
        for at in sorted(cells):
            rows.setdefault(at[0], []).append(cells[at])
        starts = {}
        for r, row in page.rows.items():
            to = formulas.moved(r, change) if change and change.axis == 0 else r
            if to is not None:
                tag = page.source[row.start:row.open_end]
                tag = tag[:-2] + b">" if tag.endswith(b"/>") else tag
                starts[to] = attribute(attribute(tag, "r", to + 1), "spans", None)
        body = b"".join(starts.get(r, f'<row r="{r + 1}">'.encode()) + b"".join(rows.get(r, ())) + b"</row>"
                        for r in sorted(set(starts) | set(rows)))
        data = page.data
        tag = page.source[data.start:data.open_end]
        tag = tag[:-2] + b">" if tag.endswith(b"/>") else tag
        return [(data.start, data.end, tag + body + b"</sheetData>")]

    def column_style(self, page, at):
        row = page.rows.get(at[0])
        if row is not None and row.get("customFormat") in ("1", "true"):
            return row.get("s")
        columns = page.root.child("cols")
        for col in columns.children if columns else []:
            if int(col.get("min")) <= at[1] + 1 <= int(col.get("max")):
                return col.get("style")

    def resized(self, page, edits):
        """The declared size of the sheet, grown to hold new cells."""
        node = page.root.child("dimension")
        if node is None:
            return []
        points = [formulas.position(x) for x in node.get("ref").split(":")]
        points += [at for at, text in edits.items() if text]
        rows, columns = [r for r, _ in points], [c for _, c in points]
        ref = formulas.cell_name(min(rows), min(columns)) + ":" + formulas.cell_name(max(rows), max(columns))
        return [(node.start, node.open_end, attribute(page.source[node.start:node.open_end], "ref", ref))]

    def moved_marks(self, page, name, change):
        """Everything besides the cells that points at rows and columns."""
        source, patches = page.source, []

        def walk(node):
            """(bytes of the element after the change, or None if it goes)"""
            if node.name == "sheetData":
                return None
            tag, edits = source[node.start:node.open_end], []
            if node.name == "col" and change.axis == 1:
                made = formulas.shift_ref(":".join(formulas.column_name(int(node.get(x)) - 1) for x in ("min", "max")), change)
                if made is None:
                    return b""
                first, last = made.split(":")
                tag = attribute(attribute(tag, "min", formulas.column_number(first) + 1), "max",
                                formulas.column_number(last) + 1)
            for key in ("ref", "sqref", "activeCell", "topLeftCell"):
                if node.get(key) is not None:
                    made = [formulas.shift_ref(x, change) for x in node.get(key).split()]
                    made = " ".join(x for x in made if x)
                    if not made:
                        if key in ("activeCell", "topLeftCell") or node.name == "selection":
                            made = "A1"
                        elif node.name == "dimension":
                            made = "A1"
                        else:
                            return b""
                    tag = attribute(tag, key, made)
            if node.name in ("formula", "formula1", "formula2"):
                return tag + escape(formulas.shift(inner(source, node), name, name, change)).encode("utf-8") \
                    + source[node.close_start:node.end]
            if not node.children:
                return tag + source[node.open_end:node.end]
            out, at, kept = [tag], node.open_end, 0
            for child in node.children:
                made = walk(child)
                made = source[child.start:child.end] if made is None else made
                kept += bool(made)
                out += [source[at:child.start], made]
                at = child.end
            out.append(source[at:node.end])
            if not kept and node.name in ("cols", "mergeCells", "hyperlinks", "dataValidations", "conditionalFormatting"):
                return b""
            made = b"".join(out)
            if node.name in ("mergeCells", "dataValidations"):
                made = attribute(tag, "count", kept) + made[len(tag):]
            return made

        for child in page.root.children:
            made = walk(child)
            if made is not None and made != source[child.start:child.end]:
                patches.append((child.start, child.end, made))
        return patches

    def moved_formulas(self, page, name, target, change):
        """Conditions and validations of another sheet that point into the changed one."""
        patches = []
        for node in page.root.all():
            if node.name in ("formula", "formula1", "formula2"):
                old = inner(page.source, node)
                made = formulas.shift(old, name, target, change)
                if made != old:
                    patches.append((node.open_end, node.close_start, escape(made).encode("utf-8")))
        return patches

    def workbook_changes(self, target, change, has_formulas):
        source, patches, changed = self.parts["xl/workbook.xml"], [], {}
        names = self.workbook.child("definedNames")
        if change and names is not None:
            for node in names.children:
                old = inner(source, node)
                local = node.get("localSheetId")
                made = formulas.shift(old, self.sheets[int(local)].name if local else "", target, change)
                if made != old:
                    patches.append((node.open_end, node.close_start, escape(made).encode("utf-8")))
        if has_formulas:  # results are computed again when the file is opened
            calc = self.workbook.child("calcPr")
            if calc is not None:
                patches.append((calc.start, calc.open_end,
                                attribute(source[calc.start:calc.open_end], "fullCalcOnLoad", "1")))
            else:
                after = self.workbook.child("definedNames") or self.workbook.child("sheets")
                patches.append((after.end, after.end, b'<calcPr fullCalcOnLoad="1"/>'))
            if "xl/calcChain.xml" in self.parts:  # the order of computation, rebuilt by Excel
                changed["xl/calcChain.xml"] = None
                for part, pattern in (("xl/_rels/workbook.xml.rels", rb"<Relationship\s[^>]*calcChain\.xml[^>]*/>"),
                                      ("[Content_Types].xml", rb"<Override\s[^>]*calcChain\.xml[^>]*/>")):
                    changed[part] = re.sub(pattern, b"", self.parts[part])
        if patches:
            changed["xl/workbook.xml"] = spliced(source, patches)
        return changed


def without_value(page, node):
    """The cell without its cached result."""
    f = node.child("f")
    return attribute(page.source[node.start:node.open_end], "t", None) + page.source[f.start:f.end] + b"</c>"
