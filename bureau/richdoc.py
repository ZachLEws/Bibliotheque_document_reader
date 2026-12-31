"""Word-processing documents (DOCX, ODT, RTF) as paragraphs of formatted text. No Qt.

Saving changes only the bytes of the text that was edited: styles, tables, pictures and
everything the editor does not show stay exactly as they were. What cannot be edited is a
protected object, and what cannot be preserved is not opened at all."""
# Path from repository root: bureau/richdoc.py
import base64
import io
import os
import re
import stat
import zipfile
from collections import namedtuple
from pathlib import Path
from xml.parsers import expat

from . import filetypes
from .textfile import NotEditable, digest
from .i18n import tr

SUFFIXES = (".docx", ".odt", ".rtf")
LEGACY = (".doc",)  # binary format: cannot be rewritten safely
FILE_LIMIT, PART_LIMIT, PARAGRAPHS = 30 * 1024 ** 2, 4 * 1024 ** 2, 4000
BREAK = "\u2028"  # a line break inside a paragraph
PLAIN = (False, False, False)  # bold, italic, underline

# A piece of a paragraph as the editor holds it. slot: where it came from (a hint for new
# text); obj: the slot of a protected object, None for text.
Seg = namedtuple("Seg", "slot obj text fmt")


class Slot:
    """A range of the source: editable text, a protected object, or the place where an empty
    paragraph receives text."""
    def __init__(self, start, end, kind="text", text="", fmt=PLAIN, **data):
        self.start, self.end, self.kind, self.text, self.fmt, self.data = start, end, kind, text, fmt, data


class Paragraph:
    def __init__(self, slots=None, style="", heading=0, where="", split=True, **data):
        self.slots, self.style, self.heading, self.where = slots or [], style, heading, where
        self.split, self.data = split, data  # split: Enter may cut this paragraph in two


def editable(path):
    return Path(path).suffix.lower() in SUFFIXES


def read_only_reason(path):
    """Why « Modifier le texte » is not offered for this format."""
    suffix = Path(path).suffix.lower()
    if suffix in (*LEGACY, ".xls", ".ppt", ".pps"):
        return (tr("Lecture seule : l’ancien format {0} ne peut pas être modifié sans risque. Utilise « "
                "Ouvrir » pour le modifier avec une application externe.").format(suffix))
    return tr("Aperçu seulement : ce format se modifie avec une application externe.")


def label(text, kind=tr("élément")):
    """How a protected object is shown."""
    text = " ".join(text.split())
    return f"⟦{kind} : {text[:200]}⟧" if text else f"⟦{kind}⟧"


class Model:
    """A document opened for editing. Subclasses read and write one format."""
    def __init__(self, data):
        self.data, self.paragraphs, self.patches = data, [], []

    def initial(self):
        """[(paragraph number, [Seg])], one for each paragraph, as read."""
        return [(n, [Seg(j, j if s.kind == "object" else None, s.text, s.fmt)
                     for j, s in enumerate(p.slots) if s.kind != "empty"])
                for n, p in enumerate(self.paragraphs)]

    # ------------------------------------------------ what a format provides

    def render(self, paragraph, slot, text, fmt):
        raise NotImplementedError

    def separator(self, paragraph, slot):
        """What ends the paragraph in the middle of a slot and starts the next one."""
        raise NotImplementedError

    def pack(self, patches):
        """The bytes of the file, with these [(start, end, bytes)] applied to its text part."""
        raise NotImplementedError

    def wrap(self, slot, body):
        return slot.data.get("prefix", b"") + body + slot.data.get("suffix", b"")

    # ------------------------------------------------ writing

    def serialize(self, content):
        """The file holding this content. Raises NotEditable rather than write a doubtful file."""
        self.check(content)
        original, grouped = self.initial(), {}
        for number, segs in content:
            grouped.setdefault(number, []).append(segs)
        patches = []
        for number, segs in original:
            if signature(grouped[number]) != signature([segs]):
                patches += self.patch(self.paragraphs[number], grouped[number])
        if not patches:
            return self.data
        made = self.pack(patches)
        expected = signature(segs for _, segs in content)
        try:
            found = signature(segs for _, segs in type(self)(made).initial())
        except NotEditable:
            found = None
        if found != expected:
            raise NotEditable(tr("Le résultat ne correspondrait pas à ce qui est affiché : rien n’est écrit. "
                              "Fais ce changement avec une application externe."))
        return made

    def check(self, content):
        """Every paragraph and protected object is still there, once and in order."""
        numbers = [number for number, _ in content]
        if numbers != sorted(numbers) or set(numbers) != set(range(len(self.paragraphs))):
            raise NotEditable(tr("Des paragraphes du document ont été supprimés ou déplacés."))
        found = [(number, seg.obj, seg.text) for number, segs in content for seg in segs if seg.obj is not None]
        wanted = [(number, j, s.text) for number, p in enumerate(self.paragraphs)
                  for j, s in enumerate(p.slots) if s.kind == "object"]
        if found != wanted:
            raise NotEditable(tr("Un élément protégé du document a été modifié."))
        for number, p in enumerate(self.paragraphs):
            if not p.split and numbers.count(number) > 1:
                raise NotEditable(tr("Ce paragraphe ne peut pas être coupé en deux."))

    def patch(self, paragraph, blocks):
        slots = paragraph.slots
        pieces = [[] for _ in slots]
        objects = [j for j, s in enumerate(slots) if s.kind == "object"]
        last = 0
        for n, segs in enumerate(blocks):
            if n:
                pieces[last].append(None)  # the paragraph is cut here
            for seg in segs:
                if seg.obj is not None:
                    last = seg.obj
                    pieces[last].append(seg)
                    objects.remove(last)
                    continue
                # new text goes where it was typed, but never past an object still to come
                upper = objects[0] if objects else len(slots) - 1
                wanted = last if seg.slot is None else seg.slot
                last = max(last, min(wanted, upper))
                pieces[last].append(seg)
        patches = []
        for slot, made in zip(slots, pieces):
            made = merged(made)
            if slot.kind == "text" and len(made) == 1 and made[0] is not None and made[0][2:] == (slot.text, slot.fmt):
                continue
            if slot.kind == "object" and len(made) == 1 and made[0] is not None and made[0].obj is not None:
                continue
            if slot.kind == "empty" and not made:
                continue
            body = b"".join(self.separator(paragraph, slot) if seg is None else
                            self.data_of(slot) if seg.obj is not None else
                            self.render(paragraph, slot, seg.text, seg.fmt) for seg in made)
            patches.append((slot.start, slot.end, self.wrap(slot, body)))
        return patches

    def data_of(self, slot):
        return self.source[slot.start:slot.end]


def merged(pieces):
    """Neighbouring text with the same formatting, as one piece."""
    out = []
    for seg in pieces:
        if seg is not None and seg.obj is None:
            if not seg.text:
                continue
            if out and out[-1] is not None and out[-1].obj is None and out[-1].fmt == seg.fmt:
                out[-1] = out[-1]._replace(text=out[-1].text + seg.text)
                continue
        out.append(seg)
    return out


def signature(blocks):
    """What the reader sees, whatever the way it is cut into runs."""
    return [[(seg.obj is not None, seg.text, None if seg.obj is not None else seg.fmt) for seg in merged(segs)]
            for segs in blocks]


def spliced(data, patches):
    out, at = [], 0
    for start, end, new in sorted(patches, key=lambda p: (p[0], p[1])):
        if start < at:
            raise NotEditable(tr("Structure de document inattendue : rien n’est écrit."))
        out += [data[at:start], new]
        at = end
    return b"".join(out) + data[at:]


# ---------------------------------------------------------------- XML in a ZIP

class Node:
    """An element with its place in the bytes of its part."""
    def __init__(self, name, attrs, start):
        self.name, self.attrs, self.start, self.children = name, attrs, start, []
        self.open_end = self.close_start = self.end = start

    def get(self, name, default=None):
        return self.attrs.get(name, default)

    def child(self, name):
        return next((c for c in self.children if c.name == name), None)

    def all(self):
        yield self
        for c in self.children:
            yield from c.all()


def tag_end(data, start):
    """Just after the « > » of the tag beginning at start, which may be quoted in a value."""
    found = re.compile(rb"""<(?:[^>"']|"[^"]*"|'[^']*')*>""").match(data, start)
    return found.end()


def parse_xml(data):
    parser, root, stack = expat.ParserCreate(), [], []

    def start(name, attrs):
        node = Node(name, attrs, parser.CurrentByteIndex)
        node.open_end = tag_end(data, node.start)
        (stack[-1].children if stack else root).append(node)
        stack.append(node)

    def end(name):
        node = stack.pop()
        if data[node.open_end - 2:node.open_end] == b"/>":
            node.close_start = node.end = node.open_end
        else:
            node.close_start = parser.CurrentByteIndex
            node.end = data.index(b">", node.close_start) + 1

    def refuse(*_):
        raise NotEditable(tr("Ce document contient des déclarations XML inhabituelles."))
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.StartDoctypeDeclHandler = refuse
    declared = re.match(rb"""(?:\xef\xbb\xbf)?<\?xml[^>]*encoding=["']([^"']+)""", data)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or declared and declared[1].lower() != b"utf-8":
        raise NotEditable(tr("Seuls les documents encodés en UTF-8 sont modifiables."))
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise NotEditable(tr("Ce document est endommagé.")) from error
    return root[0]


def escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


class Zipped(Model):
    part = ""  # the XML holding the text

    def __init__(self, data):
        super().__init__(data)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.names = archive.namelist()
                if len(set(self.names)) != len(self.names):
                    raise NotEditable(tr("Ce document contient des fichiers en double."))
                self.source = self.read(archive, self.part)
                if self.source is None:
                    raise NotEditable(tr("Ce fichier n’est pas un document de ce format."))
                self.analyse(archive)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
            raise NotEditable(tr("Ce document est protégé par un mot de passe ou endommagé.")) from error
        if len(self.paragraphs) > PARAGRAPHS:
            raise NotEditable(tr("Ce document est trop long pour être modifié ici."))

    def read(self, archive, name):
        if name not in archive.namelist():
            return None
        if archive.getinfo(name).file_size > PART_LIMIT:
            raise NotEditable(tr("Ce document est trop long pour être modifié ici."))
        return archive.read(name)

    def analyse(self, archive):
        raise NotImplementedError

    def pack(self, patches):
        """The same archive: every other file keeps its content, order and compression."""
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.data)) as old, zipfile.ZipFile(out, "w") as new:
            new.comment = old.comment
            for info in old.infolist():
                new.writestr(info, spliced(self.source, patches) if info.filename == self.part else old.read(info))
        return out.getvalue()


# ---------------------------------------------------------------- opening

class Document:
    """What the editor keeps of the file it opened, like textfile.TextFile. text is the whole
    file in base 64, which is also the form of the recovery copy."""
    encoding, mixed = None, False

    def __init__(self, path, data, model):
        self.path, self.model, self.digest = Path(path), model, digest(data)
        self.text = base64.b64encode(data).decode("ascii")


def parse(suffix, data):
    from .docx_format import Docx
    from .odt_format import Odt
    from .rtf_format import Rtf
    kind = {".docx": Docx, ".odt": Odt, ".rtf": Rtf}.get(suffix.lower())
    if kind is None:
        raise NotEditable(tr("Ce format n’est pas modifiable ici."))
    try:
        return kind(data)
    except NotEditable:
        raise
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError, OSError) as error:
        raise NotEditable(tr("La structure de ce document n’est pas reconnue.")) from error


def load(path):
    path = Path(path)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise NotEditable(tr("Ce n’est pas un fichier."))
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise NotEditable(tr("Ce fichier est en ligne seulement : ouvre-le d’abord pour le télécharger."))
        if info.st_size > FILE_LIMIT:
            raise NotEditable(tr("Ce document dépasse {0} Mo.").format(FILE_LIMIT // 1024 ** 2))
        data = path.read_bytes()
    except OSError as error:
        raise NotEditable(tr("Lecture impossible.\n{0}").format(error)) from error
    return Document(path, data, parse(path.suffix, data))
