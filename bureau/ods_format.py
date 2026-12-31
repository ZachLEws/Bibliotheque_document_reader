"""ODS for sheets. Rows and cells are stored with a repeat count: only those that change are
split and written again."""
# Path from repository root: bureau/ods_format.py
import re

from . import formulas
from .odt_format import unescape
from .richdoc import escape, parse_xml, spliced
from .sheets import Book, Sheet, number, parts_of, repacked
from .textfile import NotEditable
from .xlsx_format import attribute
from .i18n import tr

ROW_REPEAT, COLUMN_REPEAT = "table:number-rows-repeated", "table:number-columns-repeated"
ROW_GROUPS = ("table:table-header-rows", "table:table-rows", "table:table-row-group")
COLUMN_GROUPS = ("table:table-header-columns", "table:table-columns", "table:table-column-group")
CELLS = ("table:table-cell", "table:covered-table-cell")
VALUES = ("office:value-type", "office:value", "office:date-value", "office:time-value", "office:boolean-value",
          "office:string-value", "office:currency", "calcext:value-type", "table:formula")
MOST = (formulas.MAX[0], formulas.MAX[1])


def paragraphs(source, node):
    """The text of a cell."""
    def words(n):
        if n.name == "text:s":
            return " " * int(n.get("text:c", "1"))
        if n.name == "text:tab":
            return "\t"
        if n.name == "text:line-break":
            return "\n"
        if n.name == "office:annotation":
            return ""
        out, at = [], n.open_end
        for c in n.children:
            out += [unescape(source[at:c.start].decode("utf-8")), words(c)]
            at = c.end
        out.append(unescape(source[at:n.close_start].decode("utf-8")))
        return "".join(out)
    return "\n".join(words(c) for c in node.children if c.name == "text:p")


def under(node, names, groups):
    """[(element, its container)] among the children, going through groups."""
    for child in node.children:
        if child.name in names:
            yield child, node
        elif child.name in groups:
            yield from under(child, names, groups)


def repeated(tag, name, count):
    return attribute(tag, name, count if count > 1 else None)


class Table:
    def __init__(self, node, source):
        self.node = node
        self.rows, self.columns, self.merges = [], [], []  # rows: [(first, repeat, element, container)]
        at = 0
        for row, container in under(node, ("table:table-row",), ROW_GROUPS):
            repeat = int(row.get(ROW_REPEAT, "1"))
            self.rows.append((at, repeat, row, container))
            at += repeat
        at = 0
        for column, _ in under(node, ("table:table-column",), COLUMN_GROUPS):
            repeat = int(column.get(COLUMN_REPEAT, "1"))
            self.columns.append((at, repeat, column))
            at += repeat


def cells_of(row):
    """[(first column, repeat, element)]"""
    at = 0
    for cell in row.children:
        if cell.name in CELLS:
            repeat = int(cell.get(COLUMN_REPEAT, "1"))
            yield at, repeat, cell
            at += repeat


class Ods(Book):
    def __init__(self, data):
        super().__init__(data)
        self.parts = parts = parts_of(data)
        if parts.get("mimetype", b"").strip() != b"application/vnd.oasis.opendocument.spreadsheet":
            raise NotEditable(tr("Ce fichier n’est pas un classeur OpenDocument."))
        if "META-INF/documentsignatures.xml" in parts:
            raise NotEditable(tr("Ce classeur est signé : le modifier annulerait la signature."))
        if b"encryption-data" in parts.get("META-INF/manifest.xml", b""):
            raise NotEditable(tr("Ce classeur est protégé par un mot de passe."))
        if any(n.startswith("Basic/") and n.endswith(".xml") and b"script:module " in parts[n] for n in parts):
            raise NotEditable(tr("Ce classeur contient des macros."))
        self.source = parts["content.xml"]
        root = parse_xml(self.source)
        if any(root.get("xmlns:" + x) != f"urn:oasis:names:tc:opendocument:xmlns:{x}:1.0" for x in ("office", "table", "text")):
            raise NotEditable(tr("Cette variante du format ODS n’est pas prise en charge."))
        self.of = root.get("xmlns:of") is not None
        everything = list(root.all())
        names = {n.name for n in everything}
        if "table:tracked-changes" in names:
            raise NotEditable(tr("Ce classeur contient des modifications suivies."))
        blocking = [label for found, label in (
            (any(n.startswith(("draw:", "chart:")) for n in names), tr("des images ou des graphiques")),
            (names & {"table:named-range", "table:named-expression"}, tr("des plages nommées")),
            (names & {"table:database-range", "table:data-pilot-table"}, tr("des filtres ou tableaux croisés")),
            ("calcext:conditional-format" in names or any("[" in n.get("style:condition", "") for n in everything),
             tr("des mises en forme conditionnelles")),
            (any("[" in n.get("table:condition", "") for n in everything), tr("des listes de validation liées à des cellules")),
            (any(n.get("table:print-ranges") for n in everything), tr("des zones d’impression"))) if found]
        body = root.child("office:body").child("office:spreadsheet")
        self.tables = []
        for node in body.children:
            if node.name == "table:table":
                sheet = Sheet(unescape(node.get("table:name", "")))
                if node.get("table:protected") == "true":
                    sheet.readonly = tr("Cette feuille est protégée.")
                if blocking:
                    sheet.fixed = (tr("Lignes et colonnes fixes : ce classeur contient ") + ", ".join(blocking)
                                   + tr(", qui ne suivraient pas. Ajoute-les dans ton tableur."))
                table = Table(node, self.source)
                self.sheets.append(sheet)
                self.tables.append(table)
                self.read_table(sheet, table)
        self.check_size()

    def read_table(self, sheet, table):
        for first, repeat, row, _ in table.rows:
            for column, width, cell in cells_of(row):
                formula, kind = cell.get("table:formula"), cell.get("office:value-type")
                spans = (int(cell.get("table:number-rows-spanned", "1")), int(cell.get("table:number-columns-spanned", "1")))
                if spans != (1, 1):
                    table.merges.append((first, column, *spans))
                value = self.shown(cell, kind)
                covered = cell.name == "table:covered-table-cell"
                if not (value or formula or covered or spans != (1, 1)):
                    continue
                if repeat > 1000 or width > 1000:
                    if value or formula:
                        raise NotEditable(tr("Ce classeur est trop grand pour être modifié ici."))
                    continue
                for r in range(first, first + repeat):
                    for c in range(column, column + width):
                        if covered:
                            sheet.locked[r, c] = tr("Cellule fusionnée.")
                        if formula:
                            try:
                                sheet.cells[r, c] = formulas.from_odf(unescape(formula))
                            except formulas.Unreadable:
                                sheet.cells[r, c] = "=" + unescape(formula).partition("=")[2]
                                sheet.locked[r, c] = tr("Cette formule ne peut pas être modifiée ici.")
                                sheet.fixed = sheet.fixed or tr("Lignes et colonnes fixes : une formule ne pourrait pas suivre.")
                            sheet.results[r, c] = value
                        elif value:
                            sheet.cells[r, c] = value

    def shown(self, cell, kind):
        if kind == "percentage":
            return format(round(float(cell.get("office:value")) * 100, 10), "g") + "%"
        if kind in ("float", "currency"):
            return cell.get("office:value", "")
        if kind == "date":
            return cell.get("office:date-value", "").replace("T", " ")
        if kind == "time":
            found = re.fullmatch(r"PT(\d+)H(\d+)M(\d+)(?:\.\d+)?S", cell.get("office:time-value", ""))
            return "{:02}:{:02}:{:02}".format(*map(int, found.groups())) if found else cell.get("office:time-value", "")
        if kind == "boolean":
            return "TRUE" if cell.get("office:boolean-value") == "true" else "FALSE"
        value = paragraphs(self.source, cell)
        if value.startswith(("=", "'")) or number(value) is not None:
            value = "'" + value
        return value

    # ------------------------------------------------------------ writing

    def written(self, cell, text):
        """A cell holding what was typed, with the style of the one it replaces."""
        kind = cell.get("office:value-type") if cell is not None else None
        tag = self.source[cell.start:cell.open_end] if cell is not None else b"<table:table-cell>"
        tag = tag[:-2] + b">" if tag.endswith(b"/>") else tag
        tag = repeated(tag, COLUMN_REPEAT, 1)
        for name in VALUES:
            tag = attribute(tag, name, None)
        kept = b"".join(self.source[c.start:c.end] for c in cell.children if c.name != "text:p") if cell is not None else b""
        name = b"table:covered-table-cell" if tag.startswith(b"<table:covered") else b"table:table-cell"
        values, shown, found = {}, text, number(text)
        clock = re.fullmatch(r"(\d\d?):(\d\d)(?::(\d\d))?", text.strip())
        if text.startswith("=") and len(text) > 1:
            reason = formulas.problem(text[1:])
            if reason or not self.of:
                raise NotEditable(reason or tr("Ce classeur n’accepte pas de nouvelles formules ici."))
            values, shown = {"table:formula": formulas.to_odf(text)}, ""
        elif not text:
            pass
        elif text.upper() in ("TRUE", "FALSE", "VRAI", "FAUX"):
            true = text.upper() in ("TRUE", "VRAI")
            values = {"office:value-type": "boolean", "office:boolean-value": "true" if true else "false"}
            shown = "TRUE" if true else "FALSE"
        elif found is not None:
            money = cell is not None and kind == "currency"
            values = {"office:value-type": "currency" if money else "percentage" if kind == "percentage" else "float",
                      "office:value": found}
            if money and cell.get("office:currency"):
                values["office:currency"] = cell.get("office:currency")
            if kind == "percentage":  # « 15 » typed in a percentage cell means 15, not 15 %
                values["office:value-type"] = "float"
        elif text.endswith("%") and number(text[:-1]) is not None and kind == "percentage":
            values = {"office:value-type": "percentage", "office:value": repr(float(number(text[:-1])) / 100)}
        elif kind == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d(:\d\d)?)?", text.strip()):
            values = {"office:value-type": "date", "office:date-value": text.strip().replace(" ", "T")}
        elif kind == "time" and clock:
            values = {"office:value-type": "time",
                      "office:time-value": "PT{:02}H{:02}M{:02}S".format(*(int(x or 0) for x in clock.groups()))}
        else:
            shown = text.removeprefix("'")
            values = {"office:value-type": "string"}
        for key, value in values.items():
            tag = attribute(tag, key, value)
        lines = []
        for line in shown.replace("\r", "").split("\n") if shown else ():
            line = re.sub(r"^ | (?= )|(?<= ) | $", "<text:s/>", escape(line))
            lines.append("<text:p>" + line.replace("\t", "<text:tab/>") + "</text:p>")
        return tag + kept + "".join(lines).encode("utf-8") + b"</" + name + b">"

    def stale(self, cell, formula):
        """A formula cell, with this formula and without its old result."""
        tag = self.source[cell.start:cell.open_end]
        tag = tag[:-2] + b">" if tag.endswith(b"/>") else tag
        for name in VALUES[:-1]:
            tag = attribute(tag, name, None)
        tag = attribute(tag, "table:formula", formula)
        return tag + b"".join(self.source[c.start:c.end] for c in cell.children if c.name != "text:p") \
            + b"</" + cell.name.encode() + b">"

    def row_bytes(self, row, edits, change, recalc, shifting):
        """One table-row element (not repeated) with these cells."""
        runs = []  # [repeat, element, bytes or None]
        for _, width, cell in cells_of(row):
            made = None
            formula = cell.get("table:formula")
            if formula and recalc:
                text = unescape(formula)
                if shifting:
                    try:
                        readable = formulas.from_odf(text)
                        moved = "=" + formulas.shift(readable[1:], *shifting)
                        text = formulas.to_odf(moved) if moved != readable else text
                    except formulas.Unreadable:
                        pass
                made = self.stale(cell, text)
            runs.append([width, cell, made])

        def cut(column):
            """The index of the run starting at this column, splitting one if needed."""
            at = 0
            for n, (width, cell, made) in enumerate(runs):
                if at == column:
                    return n
                if at < column < at + width:
                    runs[n:n + 1] = [[column - at, cell, made], [at + width - column, cell, made]]
                    return n + 1
                at += width
            if at < column:
                runs.append([column - at, None, None])
            return len(runs)

        for column, text in sorted(edits.items()):
            n = cut(column)
            cut(column + 1)
            if n == len(runs):
                runs.append([1, None, None])
            runs[n] = [1, runs[n][1], self.written(runs[n][1], text)]
        if change:
            total = sum(run[0] for run in runs)
            if change.count > 0 and change.at < total:
                n = cut(change.at)
                runs.insert(n, [change.count, None, None])
                last = runs[-1]
                if last[2] is None and last[0] > change.count and total > 1000:  # the empty end of the sheet
                    last[0] -= change.count
            elif change.count < 0 and change.at < total:
                first = cut(change.at)
                del runs[first:cut(min(total, change.at - change.count))]
        out = []
        for width, cell, made in runs:
            if made is None:
                if cell is None:
                    made = repeated(b"<table:table-cell/>", COLUMN_REPEAT, width)
                else:
                    tag = repeated(self.source[cell.start:cell.open_end], COLUMN_REPEAT, width)
                    made = tag + self.source[cell.open_end:cell.end]
            elif width > 1:
                end = made.index(b">")
                made = repeated(made[:end + 1], COLUMN_REPEAT, width) + made[end + 1:]
            out.append(made)
        tag = repeated(self.source[row.start:row.open_end], ROW_REPEAT, 1)
        tag = tag[:-2] + b">" if tag.endswith(b"/>") else tag
        return tag + b"".join(out or [b"<table:table-cell/>"]) + b"</table:table-row>"

    def check_merges(self, table, change):
        for row, column, rows, columns in table.merges:
            start, size = (row, rows) if change.axis == 0 else (column, columns)
            end = start + size  # excluded
            if change.count > 0 and start < change.at < end or change.count < 0 and size > 1 \
                    and change.at < end and start < change.at - change.count:
                raise NotEditable(tr("Des cellules fusionnées sont à cet endroit : fais ce changement dans ton tableur."))

    def apply(self, index, edits, change):
        target = self.sheets[index].name
        has_formulas = any(t.startswith("=") for s in self.sheets for t in s.cells.values()) \
            or any(t.startswith("=") for t in edits.values())
        patches = []
        for n, (sheet, table) in enumerate(zip(self.sheets, self.tables)):
            mine = n == index
            if mine and change:
                self.check_merges(table, change)
            if not (mine or has_formulas):
                continue
            patches += self.rewrite(sheet, table, edits if mine else {}, change if mine else None, has_formulas,
                                    (sheet.name, target, change) if change else None)
        return repacked(self.data, {"content.xml": spliced(self.source, patches)})

    def rewrite(self, sheet, table, edits, change, recalc, shifting):
        by_row = {}
        for (row, column), text in edits.items():
            by_row.setdefault(row, {})[column] = text
        rows_change = change if change and change.axis == 0 else None
        columns_change = change if change and change.axis == 1 else None
        total = table.rows[-1][0] + table.rows[-1][1] if table.rows else 0
        inserted = b""
        if rows_change and change.count > 0:
            blank = b"<table:table-row><table:table-cell/></table:table-row>"
            inserted = blank * change.count
        patches, emptied = [], {}
        for first, repeat, row, container in table.rows:
            touched = columns_change or recalc and any(c.get("table:formula") for c in row.children)
            points = sorted(r - first for r in by_row if first <= r < first + repeat)
            keep = list(range(first, first + repeat))  # the rows of this element that stay
            removed = 0
            if rows_change and change.count < 0:
                removed = max(0, min(first + repeat, change.at - change.count) - max(first, change.at))
            here = rows_change and change.count > 0 and first <= change.at < first + repeat
            emptied.setdefault(id(container), [container, 0, 0])
            emptied[id(container)][1] += repeat
            emptied[id(container)][2] += removed
            # the empty end of the sheet gives back what is inserted: a sheet has a largest size
            gives = rows_change and change.count > 0 and row is table.rows[-1][2] and repeat > 1000
            if not (touched or points or removed or here or gives):
                continue
            plain = self.row_bytes(row, {}, columns_change, recalc, shifting)

            def stretch(count):
                if count <= 0:
                    return b""
                end = plain.index(b">")
                return repeated(plain[:end + 1], ROW_REPEAT, count) + plain[end + 1:]
            out, done = [], 0
            stops = sorted(set(points) | ({change.at - first} if here else set()))
            for offset in stops:
                out.append(stretch(offset - done))
                done = offset
                if here and offset == change.at - first:
                    out.append(inserted)
                if offset in points:
                    out.append(self.row_bytes(row, by_row.pop(first + offset), columns_change, recalc, shifting))
                    done += 1
            rest = repeat - done - removed
            if gives:
                rest -= change.count
            out.append(stretch(rest))
            patches.append((row.start, row.end, b"".join(out)))
        for container, size, removed in emptied.values():
            if size and size == removed:
                raise NotEditable(tr("Un groupe de lignes entier serait supprimé : fais ce changement dans ton tableur."))
        # rows below the last one written
        tail, at = [], total
        if rows_change and change.count > 0 and change.at >= total:
            tail.append(inserted)
        for r in sorted(by_row):
            if r > at:
                tail.append(repeated(b"<table:table-row>", ROW_REPEAT, r - at) + b"<table:table-cell/></table:table-row>")
            cells, column = [], 0
            for c, text in sorted(by_row[r].items()):
                if c > column:
                    cells.append(repeated(b"<table:table-cell/>", COLUMN_REPEAT, c - column))
                cells.append(self.written(None, text))
                column = c + 1
            tail.append(b"<table:table-row>" + b"".join(cells) + b"</table:table-row>")
            at = r + 1
        if tail:
            end = table.rows[-1][2].end if table.rows else table.node.close_start
            patches.append((end, end, b"".join(tail)))
        if columns_change:
            patches += self.moved_columns(table, change)
        return patches

    def moved_columns(self, table, change):
        patches = []
        for first, repeat, column in table.columns:
            gives = change.count > 0 and column is table.columns[-1][2] and repeat > 1000
            start_tag = self.source[column.start:column.open_end]
            rest = self.source[column.open_end:column.end]
            if change.count > 0 and first <= change.at < first + repeat:
                new = repeated(start_tag, COLUMN_REPEAT, change.count) + rest
                before, after = change.at - first, first + repeat - change.at
                if gives:
                    after -= change.count
                out = [repeated(start_tag, COLUMN_REPEAT, n) + rest for n in (before,) if n > 0]
                out.append(new)
                out += [repeated(start_tag, COLUMN_REPEAT, n) + rest for n in (after,) if n > 0]
                patches.append((column.start, column.end, b"".join(out)))
            elif gives:
                patches.append((column.start, column.end, repeated(start_tag, COLUMN_REPEAT, repeat - change.count) + rest))
            elif change.count < 0:
                removed = max(0, min(first + repeat, change.at - change.count) - max(first, change.at))
                if removed:
                    left = repeat - removed
                    patches.append((column.start, column.end,
                                    repeated(start_tag, COLUMN_REPEAT, left) + rest if left else b""))
        return patches
