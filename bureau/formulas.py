"""Cell references: names, moving formulas when rows or columns change, and the formula
syntax of OpenDocument. No Qt."""
# Path from repository root: bureau/formulas.py
import re
from collections import namedtuple
from .i18n import tr

MAX = (1_048_576, 16_384)  # rows, columns
# axis 0: rows, 1: columns. count > 0 inserts before at, count < 0 removes from at. From 0.
Shift = namedtuple("Shift", "axis at count")

SHEET = r"(?:'(?:[^']|'')+'|[^\W\d][\w.]*)"
CELL = r"\$?[A-Za-z]{1,3}\$?\d+"
TOKEN = re.compile(rf'(?P<string>"(?:[^"]|"")*")|(?<![\w.$\'])(?P<prefix>{SHEET}(?::{SHEET})?!)?'
                   rf"(?P<ref>{CELL}(?::{CELL})?|\$?[A-Za-z]{{1,3}}:\$?[A-Za-z]{{1,3}}|\$?\d+:\$?\d+)(?![\w(!])")
PART = re.compile(r"(\$?)([A-Za-z]*)(\$?)(\d*)")


def column_name(n):
    out = ""
    n += 1
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def column_number(name):
    n = 0
    for c in name.upper():
        n = n * 26 + ord(c) - 64
    return n - 1


def cell_name(row, column):
    return f"{column_name(column)}{row + 1}"


def position(name):
    """(row, column) of « B3 »."""
    found = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)", name)
    return int(found[2]) - 1, column_number(found[1])


def moved(index, change):
    """Where a row or column goes, None if it is removed."""
    if index < change.at:
        return index
    if change.count < 0 and index < change.at - change.count:
        return None
    return index + change.count


def split(part):
    """[column fixed?, column or None, row fixed?, row or None]"""
    found = PART.fullmatch(part)
    fixed_column, column, fixed_row, row = found.groups()
    if not column:  # « $3 »: the sign belongs to the row
        fixed_row, fixed_column = fixed_column or fixed_row, ""
    return [fixed_column, column_number(column) if column else None, fixed_row, int(row) - 1 if row else None]


def joined(part):
    fixed_column, column, fixed_row, row = part
    return (fixed_column + column_name(column) if column is not None else "") + (
        fixed_row + str(row + 1) if row is not None else "")


def is_ref(ref):
    return all((p[1] is None or p[1] < MAX[1]) and (p[3] is None or p[3] < MAX[0]) for p in map(split, ref.split(":")))


def shift_ref(ref, change):
    """A reference or range after the change, None if everything in it is removed."""
    parts = [split(p) for p in ref.split(":")]
    index = 3 if change.axis == 0 else 1
    if parts[0][index] is None:
        return ref
    values = [p[index] for p in parts]
    if change.count > 0:
        values = [v + change.count if v >= change.at else v for v in values]
    else:
        end = change.at - change.count  # first one kept after the removed ones
        first, last = values[0], values[-1]
        if first >= change.at and last < end:
            return None
        first = change.at if change.at <= first < end else moved(first, change)
        last = change.at - 1 if change.at <= last < end else moved(last, change)
        values = [first] if len(parts) == 1 else [first, last]
    for part, value in zip(parts, values):
        part[index] = min(value, MAX[change.axis] - 1)
    return ":".join(map(joined, parts))


def sheet_of(prefix, current):
    if not prefix:
        return current
    name = prefix[:-1]
    return name[1:-1].replace("''", "'") if name.startswith("'") else name


def each_ref(formula, change_ref):
    """The formula with every reference replaced by change_ref(prefix, ref)."""
    def one(found):
        if found["string"] or not is_ref(found["ref"]):
            return found[0]
        return change_ref(found["prefix"] or "", found["ref"])
    return TOKEN.sub(one, formula)


def shift(formula, current, target, change):
    """A formula written in sheet current, after the change made in sheet target."""
    def one(prefix, ref):
        if sheet_of(prefix, current).casefold() != target.casefold():
            return prefix + ref
        made = shift_ref(ref, change)
        return prefix + made if made else "#REF!"
    return each_ref(formula, one)


def offset(formula, rows, columns):
    """A formula copied this far: what has no « $ » follows."""
    def one(prefix, ref):
        parts = [split(p) for p in ref.split(":")]
        for part in parts:
            if not part[0] and part[1] is not None:
                part[1] += columns
            if not part[2] and part[3] is not None:
                part[3] += rows
            if part[1] is not None and not 0 <= part[1] < MAX[1] or part[3] is not None and not 0 <= part[3] < MAX[0]:
                return "#REF!"
        return prefix + ":".join(map(joined, parts))
    return each_ref(formula, one)


def problem(formula):
    """Why a typed formula (without « = ») would damage the workbook, or None."""
    bare = re.sub(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'', "0", formula).strip()
    if '"' in bare or "'" in bare:
        return tr("Un guillemet n’est pas fermé.")
    if ";" in bare and "{" not in bare:
        return tr("Sépare les arguments par des virgules et utilise les noms anglais (SUM, IF, AVERAGE…).")
    depth = 0
    for c in bare:
        depth += (c == "(") - (c == ")")
        if depth < 0:
            break
    if depth:
        return tr("Les parenthèses ne correspondent pas.")
    if not bare or bare[-1] in "+-*/^&=<>,(:" or bare[0] in "*/^&=<>,):" or re.search(r"[*/^&]\s*[*/^&=)]|,\s*[*/^&]", bare):
        return tr("Cette formule est incomplète.")


# ---------------------------------------------------------------- OpenDocument

ODF_REF = re.compile(r"(\$?(?:'(?:[^']|'')*'|[^.\[\]':]*))\.(\$?[A-Z]*\$?\d*)")
ODF_TOKEN = re.compile(r'"(?:[^"]|"")*"|\[(?P<ref>[^\]]*)\]|#REF!|;|[{}~!]')


class Unreadable(ValueError):
    pass


def from_odf(formula):
    """« of:=SUM([.A1:.A3];2) » as « =SUM(A1:A3,2) ». Unreadable if it can't come back the same."""
    if not formula.startswith("of:="):
        raise Unreadable(formula)

    def one(found):
        if found["ref"] is None:
            if found[0] in "{}~!":
                raise Unreadable(formula)
            return "," if found[0] == ";" else found[0]
        parts = [ODF_REF.fullmatch(p) for p in re.split(r":(?=(?:[^']*'[^']*')*[^']*$)", found["ref"])]
        if not all(parts) or len(parts) > 2 or len(parts) == 2 and parts[1][1]:
            raise Unreadable(formula)
        sheet = parts[0][1].removeprefix("$")
        return (sheet + "!" if sheet else "") + ":".join(p[2] for p in parts)
    return "=" + ODF_TOKEN.sub(one, formula[4:])


def to_odf(formula):
    """The reverse, for a formula starting with « = »."""
    def ref(prefix, found):
        sheet = "$" + prefix[:-1] if prefix else ""
        ends = found.upper().split(":")
        return "[" + sheet + "." + ":.".join(ends) + "]"
    out, at = [], 0
    for found in re.finditer(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'!', formula[1:]):
        if found[0].startswith('"'):
            out += [each_ref(formula[1:][at:found.start()], ref).replace(",", ";"), found[0]]
            at = found.end()
    out.append(each_ref(formula[1:][at:], ref).replace(",", ";"))
    return "of:=" + "".join(out)
