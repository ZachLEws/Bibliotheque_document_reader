"""Spreadsheets (XLSX, ODS, CSV, TSV) as sheets of cells. No Qt.

A book is the bytes of a file. Every change returns the bytes of a new file, in which only
what had to change did: the editor undoes, recovers and saves those bytes."""
# Path from repository root: bureau/sheets.py
import base64
import io
import os
import re
import stat
import zipfile
from pathlib import Path

from . import filetypes, textfile
from .formulas import Shift, moved
from .textfile import NotEditable, digest
from .i18n import tr

SUFFIXES = (".xlsx", ".ods", ".csv", ".tsv")
LEGACY = (".xls",)  # binary format: cannot be rewritten safely
FILE_LIMIT, PART_LIMIT = 20 * 1024 ** 2, 8 * 1024 ** 2
ROWS, COLUMNS, CELLS = 20_000, 500, 100_000  # more is for a real spreadsheet program
NUMBER = re.compile(r"[+-]?(0|[1-9]\d*)([.,]\d+)?([eE][+-]?\d+)?")


def editable(path):
    return Path(path).suffix.lower() in SUFFIXES


def number(text):
    """The number typed, as a file writes it, or None. « 007 » and long codes stay text."""
    text = text.strip()
    if NUMBER.fullmatch(text) and sum(c.isdigit() for c in text) <= 15:
        return text.replace(",", ".").lstrip("+")


class Sheet:
    def __init__(self, name):
        self.name, self.cells = name, {}  # {(row, column): what the cell holds, as typed}
        self.results = {}  # {(row, column): last value computed for a formula}
        self.locked = {}  # {(row, column): why it can't be changed}
        self.readonly = ""  # why no cell can be changed
        self.fixed = ""  # why rows and columns can't be added or removed

    def size(self):
        """(rows, columns) in use."""
        keys = [*self.cells, *self.locked]
        return (max((r for r, _ in keys), default=-1) + 1, max((c for _, c in keys), default=-1) + 1)


class Book:
    """Subclasses read their format and write one change."""
    formulas = True

    def __init__(self, data):
        self.data, self.sheets, self.warnings = data, [], []

    def check_size(self):
        if sum(len(s.cells) for s in self.sheets) > CELLS or any(
                r > ROWS or c > COLUMNS for r, c in (s.size() for s in self.sheets)):
            raise NotEditable(tr("Ce classeur est trop grand pour être modifié ici."))

    def apply(self, index, edits, change):
        raise NotImplementedError

    def set(self, index, edits):
        """The file with {(row, column): text} in a sheet."""
        sheet = self.sheets[index]
        edits = {at: text for at, text in edits.items() if text != sheet.cells.get(at, "")}
        if not edits:
            return self.data
        if sheet.readonly:
            raise NotEditable(sheet.readonly)
        for at, text in edits.items():
            if at in sheet.locked:
                raise NotEditable(sheet.locked[at])
            if at[0] >= ROWS or at[1] >= COLUMNS:
                raise NotEditable(tr("Cette cellule est hors des limites de l’éditeur."))
            if any(c < " " and c not in "\t\n\r" for c in text) or len(text) > 32767:
                raise NotEditable(tr("Cette valeur contient trop de texte ou des caractères interdits."))
        return self.checked(self.apply(index, edits, None), index, edits, None)

    def reshape(self, index, axis, at, count):
        """The file with count rows (axis 0) or columns (1) inserted before at, or removed if
        count is negative."""
        sheet, change = self.sheets[index], Shift(axis, at, count)
        if sheet.readonly or sheet.fixed:
            raise NotEditable(sheet.readonly or sheet.fixed)
        if count > 0 and sheet.size()[axis] + count > (ROWS, COLUMNS)[axis]:
            raise NotEditable(tr("La feuille deviendrait trop grande pour cet éditeur."))
        return self.checked(self.apply(index, {}, change), index, {}, change)

    def checked(self, data, index, edits, change):
        """Read the new file back: every other cell must still be there, unchanged."""
        try:
            after = type(self).reread(self, data)
        except NotEditable:
            after = None
        if after is None or [s.name for s in after.sheets] != [s.name for s in self.sheets]:
            raise NotEditable(tr("Ce changement abîmerait le classeur : il n’est pas fait."))
        for n, (old, new) in enumerate(zip(self.sheets, after.sheets)):
            expected = {}
            for (row, column), text in old.cells.items():
                at = [row, column]
                if change and n == index:
                    at[change.axis] = moved(at[change.axis], change)
                    if at[change.axis] is None:
                        continue
                expected[tuple(at)] = text
            found = dict(new.cells)
            if n == index:
                for at, text in edits.items():
                    if bool(text) != (at in found):
                        raise NotEditable(tr("Ce changement ne peut pas être écrit : il n’est pas fait."))
                    expected.pop(at, None)
                    found.pop(at, None)
            # formulas may be rewritten when cells move; values may not change
            plain = lambda cells: {at: "=" if self.formulas and t.startswith("=") else t for at, t in cells.items()}
            if plain(found) != plain(expected):
                raise NotEditable(tr("Ce changement ne garderait pas les autres cellules : il n’est pas fait."))
        return data

    def reread(self, data):
        return type(self)(data)


# ---------------------------------------------------------------- CSV and TSV

class Delimited(Book):
    """Rows keep their own text: only a changed row is written again, and within it only the
    changed fields."""
    formulas = False

    def __init__(self, data, delimiter=None, encoding=None):
        super().__init__(data)
        if len(data) > textfile.EDIT_LIMIT:
            raise NotEditable(tr("Ce fichier est trop grand pour être modifié ici."))
        text, self.encoding = textfile.decode(data)
        self.delimiter = delimiter or guess(text)
        d = re.escape(self.delimiter)
        field = re.compile(rf'("(?:[^"]|"")*"(?:(?!{d})[^\r\n])*|(?:(?!{d})[^\r\n"])(?:(?!{d})[^\r\n])*|)'
                           rf"({d}|\r\n|\r|\n|$)")
        self.rows, row, at = [], [], 0  # [([raw field], line ending)]
        while at < len(text):
            found = field.match(text, at)
            if not found:
                raise NotEditable(tr("Un guillemet n’est pas fermé dans ce fichier : modifie-le comme texte."))
            row.append(found[1])
            at = found.end()
            if found[2] != self.delimiter:
                self.rows.append((row, found[2]))
                row = []
            elif at == len(text):
                self.rows.append(([*row, ""], ""))
                row = []
        endings = [end for _, end in self.rows if end]
        self.newline = max(dict.fromkeys(endings), key=endings.count) if endings else os.linesep
        sheet = Sheet(tr("Données"))
        for r, (fields, _) in enumerate(self.rows):
            for c, raw in enumerate(fields):
                value = unquoted(raw)
                if value:
                    sheet.cells[r, c] = value
        self.sheets = [sheet]
        self.check_size()

    def size(self):
        return len(self.rows), max((len(r) for r, _ in self.rows), default=0)

    def reread(self, data):
        return Delimited(data, self.delimiter)

    def quoted(self, value, before=""):
        if before.startswith('"') or self.delimiter in value or any(c in value for c in '"\r\n'):
            return '"' + value.replace('"', '""') + '"'
        return value

    def apply(self, index, edits, change):
        rows = [[list(fields), end] for fields, end in self.rows]
        width = self.size()[1]
        for (r, c), value in edits.items():
            while len(rows) <= r:
                if rows and not rows[-1][1]:
                    rows[-1][1] = self.newline
                rows.append([[""] * max(width, 1), self.newline if rows and self.data.endswith((b"\n", b"\r")) else ""])
            fields = rows[r][0]
            fields += [""] * (c + 1 - len(fields))
            fields[c] = self.quoted(value, fields[c])
        if change and change.axis == 0:
            if change.count > 0:
                if change.at >= len(rows) and rows and not rows[-1][1]:
                    rows[-1][1] = self.newline
                rows[change.at:change.at] = [[[""] * max(width, 1), self.newline] for _ in range(change.count)]
            else:
                del rows[change.at:change.at - change.count]
        elif change:
            for fields, _ in rows:
                if change.at < len(fields) or change.count > 0 and change.at == len(fields):
                    if change.count > 0:
                        fields[change.at:change.at] = [""] * change.count
                    else:
                        del fields[change.at:change.at - change.count]
        text = "".join(self.delimiter.join(fields) + end for fields, end in rows)
        try:
            return textfile.BOMS.get(self.encoding, b"") + text.encode(
                "utf-8" if self.encoding == "utf-8-sig" else self.encoding)
        except UnicodeEncodeError as error:
            raise NotEditable(tr("Ce caractère n’existe pas en {0}, l’encodage de ce fichier.").format(textfile.ENCODING_NAMES[self.encoding])) from error


def unquoted(raw):
    if not raw.startswith('"'):
        return raw
    found = re.match(r'"((?:[^"]|"")*)"', raw)
    return found[1].replace('""', '"') + raw[found.end():]


def guess(text):
    """The separator found most regularly in the first lines, outside quotes."""
    lines = [re.sub(r'"[^"]*"', "", line) for line in text[:20000].splitlines()[:20] if line]
    counts = {d: [line.count(d) for line in lines] for d in (",", ";", "\t", "|")}
    return max(counts, key=lambda d: (sum(1 for n in counts[d] if n and n == counts[d][0]), sum(counts[d])))


# ---------------------------------------------------------------- ZIP

def parts_of(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if len(set(names)) != len(names):
                raise NotEditable(tr("Ce classeur contient des fichiers en double."))
            if sum(i.file_size for i in archive.infolist()) > 4 * FILE_LIMIT or any(
                    i.file_size > PART_LIMIT and i.filename.endswith(".xml") for i in archive.infolist()):
                raise NotEditable(tr("Ce classeur est trop grand pour être modifié ici."))
            return {name: archive.read(name) for name in names}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise NotEditable(tr("Ce classeur est protégé par un mot de passe ou endommagé.")) from error


def repacked(data, changed):
    """The same archive with these parts replaced, or removed where the content is None."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        new.comment = old.comment
        for info in old.infolist():
            content = changed[info.filename] if info.filename in changed else old.read(info)
            if content is not None:
                new.writestr(info, content)
    return out.getvalue()


# ---------------------------------------------------------------- opening

class Workbook:
    """What the editor keeps of the file it opened, like textfile.TextFile."""
    encoding, mixed = None, False

    def __init__(self, path, data, book):
        self.path, self.book, self.digest = Path(path), book, digest(data)
        self.text = base64.b64encode(data).decode("ascii")


def parse(suffix, data):
    from .ods_format import Ods
    from .xlsx_format import Xlsx
    suffix = suffix.lower()
    try:
        if suffix == ".xlsx":
            return Xlsx(data)
        if suffix == ".ods":
            return Ods(data)
        if suffix in (".csv", ".tsv"):
            return Delimited(data, "\t" if suffix == ".tsv" else None)
    except NotEditable:
        raise
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError, OverflowError) as error:
        raise NotEditable(tr("La structure de ce classeur n’est pas reconnue.")) from error
    raise NotEditable(tr("Ce format n’est pas modifiable ici."))


def load(path):
    path = Path(path)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise NotEditable(tr("Ce n’est pas un fichier."))
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise NotEditable(tr("Ce fichier est en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if info.st_size > FILE_LIMIT:
            raise NotEditable(tr("Ce classeur dépasse {0} Mo.").format(FILE_LIMIT // 1024 ** 2))
        data = path.read_bytes()
    except OSError as error:
        raise NotEditable(tr("Lecture impossible.\n{0}").format(error)) from error
    return Workbook(path, data, parse(path.suffix, data))
