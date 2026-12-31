"""Reading and writing the text files edited in the application. No Qt.

A file keeps its encoding and line endings, is replaced in one step, and is never
overwritten without a copy of what it held. Inside the editor, lines end with "\\n"."""
# Path from repository root: bureau/textfile.py
import codecs
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import filetypes, highlight
from .indexing import PACKED, PLAIN
from .i18n import tr

EDIT_LIMIT = 2 * 1024 ** 2  # bytes: a larger file is for a real editor
KEPT = 10  # backup copies of one file
NEWLINE = re.compile(r"\r\n|\r|\n")
NAMES = frozenset((*filetypes.MANIFESTS, *filetypes.READMES, *highlight.BY_NAME))
NEWLINE_NAMES = {"\r\n": "CRLF (Windows)", "\n": "LF", "\r": "CR"}
ENCODING_NAMES = {"utf-8": "UTF-8", "utf-8-sig": tr("UTF-8 avec BOM"), "utf-16-le": "UTF-16 LE",
                  "utf-16-be": "UTF-16 BE", "cp1252": "Windows-1252"}
BOMS = {"utf-8-sig": codecs.BOM_UTF8, "utf-16-le": codecs.BOM_UTF16_LE, "utf-16-be": codecs.BOM_UTF16_BE}


class NotEditable(Exception):
    """Why a file is only previewed. The message is shown to the user."""


def editable(path):
    """True if the name says this is a text file the application can edit. The content is
    checked when the file is opened."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in PACKED:
        return False
    if suffix in PLAIN or suffix in (".sln", ".csproj") or path.name.lower() in NAMES:
        return True
    if suffix:
        return False
    try:  # a script without extension
        if getattr(os.stat(path), "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            return False
        with open(path, "rb") as file:
            return file.read(2) == b"#!"
    except OSError:
        return False


def digest(data):
    return hashlib.sha256(data).hexdigest()


class TextFile:
    """What a file held when it was last read or written."""
    def __init__(self, path, text, encoding, newline, lines, data):
        self.path, self.text, self.encoding, self.newline = Path(path), text, encoding, newline
        self.lines = lines  # [(line, ending)] when the file mixes line endings, else None
        self.digest = digest(data)

    @property
    def mixed(self):
        return self.lines is not None

    def encode(self, text, encoding=None):
        """The bytes to write. Raises UnicodeEncodeError if the encoding cannot hold the text."""
        encoding = encoding or self.encoding
        if self.lines is None:
            text = text.replace("\n", self.newline)
        else:  # unchanged lines keep their own ending, new ones take the usual one
            new = text.split("\n")
            endings = [self.newline] * (len(new) - 1) + [""]
            matcher = SequenceMatcher(None, [line for line, _ in self.lines], new, autojunk=False)
            for a, b, size in matcher.get_matching_blocks():
                for n in range(size):
                    if b + n < len(new) - 1:
                        endings[b + n] = self.lines[a + n][1] or self.newline
            text = "".join(line + ending for line, ending in zip(new, endings))
        return BOMS.get(encoding, b"") + text.encode("utf-8" if encoding == "utf-8-sig" else encoding)


def decode(data):
    """(text, encoding), only if writing the text back gives the same bytes."""
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        raise NotEditable(tr("L’encodage UTF-32 n’est pas pris en charge."))
    for encoding, bom in BOMS.items():
        if data.startswith(bom):
            tries, body = [encoding], data[len(bom):]
            break
    else:
        if b"\0" in data:
            raise NotEditable(tr("Ce fichier semble binaire."))
        tries, body = ["utf-8", "cp1252"], data
    for encoding in tries:
        try:
            codec = "utf-8" if encoding == "utf-8-sig" else encoding
            text = body.decode(codec)
        except UnicodeDecodeError:
            continue
        if text.encode(codec) == body:
            return text, encoding
    raise NotEditable(tr("L’encodage de ce fichier n’est pas reconnu : le modifier risquerait de l’abîmer."))


def read_bytes(path):
    """The content of the file, None if it no longer exists."""
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def load(path):
    path = Path(path)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise NotEditable(tr("Ce n’est pas un fichier."))
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise NotEditable(tr("Ce fichier est en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if info.st_size > EDIT_LIMIT:
            raise NotEditable(tr("Ce fichier dépasse {0} Mo : modifie-le avec une application externe.").format(EDIT_LIMIT // 1024 ** 2))
        data = path.read_bytes()
    except OSError as error:
        raise NotEditable(tr("Lecture impossible.\n{0}").format(error)) from error
    text, encoding = decode(data)
    if "\u2028" in text or "\u2029" in text:
        raise NotEditable(tr("Ce fichier contient des séparateurs de ligne Unicode que l’éditeur ne sait pas conserver."))
    endings = NEWLINE.findall(text)
    newline = max(dict.fromkeys(endings), key=endings.count) if endings else os.linesep
    lines = None
    if len(set(endings)) > 1:
        lines = list(zip(NEWLINE.split(text), [*endings, ""]))
    return TextFile(path, NEWLINE.sub("\n", text), encoding, newline, lines, data)


# ---------------------------------------------------------------- writing

def _replace(temp, target):
    """Put temp in place of target in one step."""
    if sys.platform == "win32" and os.path.exists(target):
        import ctypes
        # unlike os.replace, keeps the creation date (the library sorts on it), attributes and permissions
        if ctypes.windll.kernel32.ReplaceFileW(str(target), str(temp), None, 2, None, None):
            return
    os.replace(temp, target)  # also reports why when ReplaceFileW could not


def write_atomic(path, data):
    """Readers see the old content or the new one, never a part of it. A link stays a link."""
    target = Path(os.path.realpath(path))
    if target.exists() and not os.access(target, os.W_OK):
        raise PermissionError(tr("Fichier en lecture seule : {0}").format(target))
    handle, temp = tempfile.mkstemp(prefix=".bibliotheque-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if target.exists():
            shutil.copymode(target, temp)
        else:  # mkstemp makes private files; a new file takes the usual permissions
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(temp, 0o666 & ~mask)
        _replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


# ---------------------------------------------------------------- copies

def folder_for(root, path):
    """Where the backups and the recovery copy of one file are kept, outside the library."""
    path = Path(os.path.realpath(path))
    name = hashlib.sha256(os.path.normcase(str(path)).encode("utf-8", "replace")).hexdigest()[:12]
    return Path(root) / f"{path.stem[:40]}-{name}"


def backup(root, path, data, label="copie"):
    """Keep what a file held. Returns the copy."""
    folder = folder_for(root, path)
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / f"{label}-{datetime.now():%Y%m%d-%H%M%S-%f}-{Path(path).name}"
    copy.write_bytes(data)
    for old in sorted(folder.glob(f"{label}-*"))[:-KEPT]:
        old.unlink(missing_ok=True)
    return copy


def draft_file(root, path):
    return folder_for(root, path) / f"recuperation-{Path(path).name}"


def save_draft(root, path, text, base):
    """The unsaved text, so that it survives a crash. base is the digest of the file it came from."""
    copy = draft_file(root, path)
    copy.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(copy, text.encode("utf-8", "replace"))
    write_atomic(copy.parent / "recuperation.json", json.dumps({"base": base}).encode())


def load_draft(root, path):
    """(text, base) left by an editor that did not close properly, or None."""
    copy = draft_file(root, path)
    try:
        text = copy.read_bytes().decode("utf-8")
        base = json.loads((copy.parent / "recuperation.json").read_text(encoding="utf-8"))["base"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return text, base


def drop_draft(root, path):
    copy = draft_file(root, path)
    for file in (copy, copy.parent / "recuperation.json"):
        try:
            file.unlink(missing_ok=True)
        except OSError:
            pass


# ---------------------------------------------------------------- indentation

def indent_unit(text, language):
    """One level of indentation, as the file already does it, else as its language usually does."""
    if language in ("make", "go"):
        return "\t"
    widths, tabs, spaces = [], 0, 0
    for line in text.split("\n")[:2000]:
        if line.startswith("\t"):
            tabs += 1
        elif line.startswith(" ") and line.strip() and not line.lstrip().startswith("*"):
            spaces += 1
            widths.append(len(line) - len(line.lstrip(" ")))
    if tabs > spaces:
        return "\t"
    width = min((w for w in widths if w > 1), default=0)
    if not width:
        width = 2 if language in ("json", "yaml", "html", "xml", "css", "scss", "javascript", "typescript",
                                  "jsx", "tsx", "vue", "svelte", "markdown") else 4
    return " " * min(width, 8)


def next_indent(line, column, unit, language):
    """The indentation of a new line started at this column of line."""
    before = line[:column]
    indent = before[:len(before) - len(before.lstrip(" \t"))]
    end = before.rstrip()
    if language not in (highlight.TEXT, "markdown") and (
            end.endswith(("{", "[", "(")) or language in ("python", "yaml") and end.endswith(":")):
        indent += unit
    return indent
