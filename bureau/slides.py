"""Presentations (PPTX, ODP): the text of their slides and notes, and the order of the slides.
No Qt.

A deck is the bytes of a file. Every change returns the bytes of a new file in which only the
edited paragraphs, or the order of the slides, differ."""
# Path from repository root: bureau/slides.py
import os
import stat
from difflib import SequenceMatcher
from pathlib import Path

from . import filetypes
from .richdoc import BREAK, spliced
from .sheets import Workbook, repacked
from .textfile import NotEditable
from .i18n import tr

SUFFIXES = (".pptx", ".odp")
LEGACY = (".ppt", ".pps")  # binary formats: cannot be rewritten safely
FILE_LIMIT, SLIDES = 60 * 1024 ** 2, 300
FIELD = tr("Ce champ (numéro, date…) est protégé : il est conservé tel quel.")


def editable(path):
    return Path(path).suffix.lower() in SUFFIXES


class Run:
    """A stretch of a paragraph. kind: « text », « break » (a line break) or « field »."""
    def __init__(self, start, end, text, kind="text", **data):
        self.start, self.end, self.text, self.kind, self.data = start, end, text, kind, data


class Paragraph:
    """node: the paragraph. unit: what to copy or remove with it (a list item, say)."""
    def __init__(self, node, runs, unit=None, **data):
        self.node, self.runs, self.unit, self.data = node, runs, unit or node, data

    @property
    def text(self):
        return "".join(run.text for run in self.runs)


class Box:
    """A place holding text on a slide: a shape, a cell of a table, the notes."""
    def __init__(self, label, paragraphs, locked=""):
        self.label, self.paragraphs, self.locked = label, paragraphs, locked

    @property
    def text(self):
        return "\n".join(p.text for p in self.paragraphs)


class Slide:
    def __init__(self, part, boxes, kept):
        self.part, self.boxes = part, boxes
        self.kept = kept  # what is on the slide and can't be edited here

    @property
    def title(self):
        return next((box.text.split("\n")[0].replace(BREAK, " ") for box in self.boxes
                     if box.text.strip() and box.label != tr("Notes du présentateur")), tr("(sans texte)"))


class Deck:
    """Subclasses read their format, and render runs."""
    def __init__(self, data):
        self.data, self.slides, self.warnings, self.fixed = data, [], [], ""  # fixed: why the order can't change
        self.sources = {}  # {part: bytes}

    def reread(self, data):
        return type(self)(data)

    def outline(self):
        return [[box.text for box in slide.boxes] for slide in self.slides]

    # ------------------------------------------------ what a format provides

    def render(self, paragraph, run, text):
        """The XML of this run holding text, b"" to remove it."""
        raise NotImplementedError

    def fresh(self, paragraph, text):
        """(start, end, XML) putting text in a paragraph without any run."""
        raise NotImplementedError

    def copy(self, paragraph, text):
        """A new paragraph holding text, formatted like this one."""
        raise NotImplementedError

    def reorder(self, order):
        raise NotImplementedError

    # ------------------------------------------------ changes

    def rewritten(self, paragraph, new):
        """The patches giving a paragraph this text. Each changed stretch is applied on its
        own, so the formatting of what is around it stays."""
        old = paragraph.text
        edits = [(i1, i2, new[j1:j2]) for tag, i1, i2, j1, j2 in
                 SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if tag != "equal"]
        if not edits:
            return []
        if not paragraph.runs:
            return [self.fresh(paragraph, new)]
        spans, at = [], 0
        for run in paragraph.runs:
            spans.append((at, at + len(run.text), run))
            at += len(run.text)
        texts = [span for span in spans if span[2].kind == "text"]
        given = {}  # {(run number, edit number): text typed there}
        for n, (i1, i2, inserted) in enumerate(edits):
            for a, b, run in spans:
                if run.kind == "field" and (max(a, i1) < min(b, i2) or inserted and a < i1 < b):
                    raise NotEditable(FIELD)
            if not inserted:
                continue
            # replacing takes the formatting of what is replaced; typing, of what is before
            target = next((s for a, b, s in texts if i2 > i1 and a <= i1 < b), None) \
                or next((s for a, b, s in texts if a <= i1 <= b), None) or (texts[0][2] if texts else None)
            if target is None:
                raise NotEditable(FIELD)
            given[id(target), n] = inserted
        patches = []
        for a, b, run in spans:
            if run.kind == "break" and any(i1 <= a and b <= i2 for i1, i2, _ in edits):
                patches.append((run.start, run.end, b""))
            if run.kind != "text":
                continue
            made, at = "", a
            for n, (i1, i2, _) in enumerate(edits):
                keep = max(at, min(i1, b))
                made += old[at:keep] + given.get((id(run), n), "")
                at = max(keep, min(i2, b))
            made += old[at:b]
            if made != run.text:
                patches.append((run.start, run.end, self.render(paragraph, run, made)))
        return patches

    def set(self, index, number, text):
        """The file with this text in box number of slide index, one line for each paragraph."""
        slide = self.slides[index]
        box = slide.boxes[number]
        if text == box.text:
            return self.data
        if box.locked:
            raise NotEditable(box.locked)
        text = "".join(c for c in text if c >= " " or c in "\t\n")
        old, new = [p.text for p in box.paragraphs], text.split("\n")
        source, patches = self.sources[slide.part], []
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired):
                patches += self.rewritten(box.paragraphs[i1 + k], new[j1 + k])
            for paragraph in box.paragraphs[i1 + paired:i2]:
                if any(run.kind == "field" for run in paragraph.runs):
                    raise NotEditable(FIELD)
                patches.append((paragraph.unit.start, paragraph.unit.end, b""))
            extra = new[j1 + paired:j2]
            if extra:
                after = i1 + paired - 1  # the new paragraphs follow this one
                model = box.paragraphs[max(after, 0)]
                at = model.unit.end if after >= 0 else model.unit.start
                patches.append((at, at, b"".join(self.copy(model, line) for line in extra)))
        made = repacked(self.data, {slide.part: spliced(source, patches)})
        expected = self.outline()
        expected[index][number] = text
        return self.checked(made, expected)

    def move(self, index, to):
        """The file with slide index moved to this place."""
        if self.fixed:
            raise NotEditable(self.fixed)
        if not 0 <= to < len(self.slides) or to == index:
            return self.data
        order = list(range(len(self.slides)))
        order.insert(to, order.pop(index))
        expected = [self.outline()[n] for n in order]
        return self.checked(self.reorder(order), expected)

    def checked(self, data, expected):
        """Read the new file back: it must show what was asked, and nothing else changed."""
        try:
            found = self.reread(data).outline()
        except NotEditable:
            found = None
        if found != expected:
            raise NotEditable(tr("Ce changement ne peut pas être écrit sans abîmer la présentation : il n’est pas fait."))
        return data


def parse(suffix, data):
    from .odp_format import Odp
    from .pptx_format import Pptx
    kind = {".pptx": Pptx, ".odp": Odp}.get(suffix.lower())
    if kind is None:
        raise NotEditable(tr("Ce format n’est pas modifiable ici."))
    try:
        deck = kind(data)
    except NotEditable:
        raise
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as error:
        raise NotEditable(tr("La structure de cette présentation n’est pas reconnue.")) from error
    if len(deck.slides) > SLIDES:
        raise NotEditable(tr("Cette présentation a trop de diapositives pour être modifiée ici."))
    if not deck.slides:
        raise NotEditable(tr("Cette présentation n’a pas de diapositive."))
    return deck


def load(path):
    path = Path(path)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise NotEditable(tr("Ce n’est pas un fichier."))
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise NotEditable(tr("Ce fichier est en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if info.st_size > FILE_LIMIT:
            raise NotEditable(tr("Cette présentation dépasse {0} Mo.").format(FILE_LIMIT // 1024 ** 2))
        data = path.read_bytes()
    except OSError as error:
        raise NotEditable(tr("Lecture impossible.\n{0}").format(error)) from error
    return Workbook(path, data, parse(path.suffix, data))
