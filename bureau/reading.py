"""The text of a document for the reading view, and where each file was left. No Qt.

Nothing here writes to a document or sends its text anywhere."""
# Path from repository root: bureau/reading.py
import json
import os
import re
from pathlib import Path

import pymupdf

from . import filetypes, richdoc, textfile
from .indexing import EXTRACTED, TEXT_LIMIT, damaged, file_text, has_text, tesseract_status
from .paths import ligatures
from .i18n import tr

POSITIONS, KEPT = "reading_positions", 500
SENTENCE = 400  # characters spoken at once, at most
END = re.compile(r"[.!?…]+[\"'»”)\]]*(?=\s)|\n")
ITEM = re.compile(r"\s*(?:[•▪◦‣●*–—-]|\d{1,3}[.)]|[a-zA-Z]\))\s")  # a line that starts a list item


class Unreadable(Exception):
    """Why a document has nothing to read. The message is shown to the user."""


def supported(path, kind):
    """True if the reading view can try this entry."""
    if kind == filetypes.PDF:
        return True
    if kind in (filetypes.PROJECT, "image"):
        return False
    return has_text(path) or textfile.editable(path)


class Text:
    """A text document: one page."""
    pages = 1

    def __init__(self, text, markdown=False, note=""):
        self.text, self.markdown, self.note = text, markdown, note

    def page(self, number):
        return self.text

    def close(self):
        pass


def reflow(block):
    """The lines of one paragraph joined, keeping those that start a list item."""
    out = ""
    for line in block.split("\n"):
        line = line.strip()
        if line:
            out += ("\n" if ITEM.match(line) else " ") + line if out else line
    return out


class Pdf:
    """A PDF held in memory, read one page at a time. ocr(number) gives the text recognised
    while the library indexed a scanned page, "" if there is none."""
    markdown = False

    def __init__(self, data, ocr=lambda number: ""):
        self.ocr, self.cache, self.note = ocr, {}, ""
        try:
            self.pdf = pymupdf.open(stream=data, filetype="pdf")
            locked, self.pages = self.pdf.needs_pass, 0 if self.pdf.needs_pass else len(self.pdf)
        except Exception as error:
            raise Unreadable(tr("Ce PDF est illisible ou endommagé.\n{0}").format(error)) from error
        if locked:
            self.close()
            raise Unreadable(tr("Ce PDF est protégé par un mot de passe."))
        if not any(self.page(n) for n in range(self.pages)):
            scanned = any(self.images(n) for n in range(self.pages))
            self.close()
            if not scanned:
                raise Unreadable(tr("Ce PDF ne contient aucun texte à lire."))
            raise Unreadable(
                tr("Ce PDF est numérisé : ses pages sont des images et aucun texte reconnu (OCR) n’est "
                        "disponible.\n\nActive « Reconnaître le texte des PDF numérisés (OCR) » dans les paramètres, "
                        "puis attends la fin de l’indexation. {0}\nL’aperçu et l’ouverture habituelle restent "
                        "disponibles.").format(tesseract_status()))

    def images(self, number):
        try:
            return bool(self.pdf[number].get_images())
        except Exception:
            return False

    def page(self, number):
        """The text of a page, "" if it has none."""
        if number not in self.cache:
            try:
                flags = pymupdf.TEXTFLAGS_BLOCKS | pymupdf.TEXT_DEHYPHENATE
                blocks = [x[4] for x in self.pdf[number].get_text("blocks", flags=flags) if x[6] == 0]
            except Exception:
                blocks = []
            if not "".join(blocks).strip() and self.images(number):
                blocks = re.split(r"\n\s*\n", self.ocr(number))
            self.cache[number] = ligatures("\n\n".join(filter(None, map(reflow, blocks))))
        return self.cache[number]

    def close(self):
        if not self.pdf.is_closed:
            self.pdf.close()


def load(path, kind, ocr=lambda number: ""):
    """A Pdf or a Text. Raises Unreadable."""
    path = Path(path)
    if not supported(path, kind):
        raise Unreadable(tr("Ce format n’est pas pris en charge par le mode lecture. "
                         "Utilise « Ouvrir » ou « Aperçu rapide »."))
    try:
        info = os.stat(path)
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise Unreadable(tr("Fichier en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if kind == filetypes.PDF:
            return Pdf(path.read_bytes(), ocr)
    except OSError as error:
        raise Unreadable(tr("Lecture impossible.\n{0}").format(error)) from error
    suffix = path.suffix.lower()
    text = file_text(path)
    if not text.strip():
        if damaged(path):
            raise Unreadable(tr("Ce document est endommagé ou protégé par un mot de passe."))
        if suffix == ".rtf" and info.st_size > richdoc.FILE_LIMIT:
            raise Unreadable(tr("Ce document RTF est trop volumineux pour le mode lecture."))
        raise Unreadable(tr("Fichier vide, binaire ou illisible : aucun texte à lire."))
    cut = len(text) >= TEXT_LIMIT or suffix not in EXTRACTED and info.st_size > TEXT_LIMIT
    note = tr("Document trop long : seuls les {0} 000 premiers caractères au plus sont affichés.").format(TEXT_LIMIT // 1000) \
        if cut else ""
    return Text(re.sub(r"\r\n?|\u2028|\u2029", "\n", text), suffix in (".md", ".markdown"), note)


def sentences(text):
    """(start, end) of what is spoken one after the other. Parts without a letter or a digit
    are left out, long ones are cut between words."""
    ends = [found.end() for found in END.finditer(text)] + [len(text)]
    out, start = [], 0
    for end in ends:
        while end - start > SENTENCE:
            cut = text.rfind(" ", start + 1, start + SENTENCE)
            cut = cut if cut > start else start + SENTENCE
            out.append((start, cut))
            start = cut
        out.append((start, end))
        start = end
    return [(a, b) for a, b in out if any(c.isalnum() for c in text[a:b])]


# ---------------------------------------------------------------- where each file was left

def _read(settings):
    try:
        saved = json.loads(settings.value(POSITIONS, "{}"))
    except (ValueError, TypeError):
        return {}
    return saved if isinstance(saved, dict) else {}


def position(settings, key):
    """(page, character) where this file was left, (0, 0) if never read."""
    try:
        page, at = _read(settings)[key]
        return max(0, int(page)), max(0, int(at))
    except (KeyError, ValueError, TypeError):
        return 0, 0


def remember(settings, key, page, at):
    saved = _read(settings)
    saved.pop(key, None)  # the latest read is last
    saved[key] = [page, at]
    settings.setValue(POSITIONS, json.dumps(dict(list(saved.items())[-KEPT:])))


def follow(settings, rename):
    """Keep the positions of renamed or moved files. rename(key) gives the new key."""
    saved = _read(settings)
    if saved:
        settings.setValue(POSITIONS, json.dumps({rename(key): value for key, value in saved.items()}))
