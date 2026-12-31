"""RTF for richdoc: the text between the control words of the body."""
# Path from repository root: bureau/rtf_format.py
import re

from .richdoc import BREAK, PARAGRAPHS, PLAIN, Model, Paragraph, Slot, label, spliced
from .textfile import NotEditable
from .i18n import tr

TOKEN = re.compile(rb"(?P<open>\{)|(?P<close>\})|\\(?P<word>[a-zA-Z]+)(?P<number>-?\d+)? ?|\\'(?P<hex>[0-9a-fA-F]{2})"
                   rb"|\\(?P<symbol>[^a-zA-Z'])|(?P<newline>[\r\n]+)|(?P<text>[^\\{}\r\n]+)", re.DOTALL)
HIDDEN = frozenset(("fonttbl colortbl stylesheet info listtable listoverridetable revtbl rsidtbl generator filetbl "
                    "header headerl headerr headerf footer footerl footerr footerf ftnsep ftnsepc ftncn aftnsep "
                    "aftnsepc aftncn nonshppict xe tc listtext pntext pn").split())  # list labels are generated
OBJECTS = {"pict": "image", "object": "objet", "shp": "forme", "shpgrp": "forme", "field": "champ",
           "footnote": "note", "upr": "texte"}
CHARS = {"emdash": "—", "endash": "–", "bullet": "•", "lquote": "‘", "rquote": "’", "ldblquote": "“",
         "rdblquote": "”", "emspace": "\u2003", "enspace": "\u2002", "qmspace": "\u2005", "tab": "\t", "line": BREAK}
SYMBOLS = {"{": "{", "}": "}", "\\": "\\", "~": "\u00a0", "_": "\u2011", "-": "\u00ad"}
CHARSETS = {128: "cp932", 129: "cp949", 134: "cp936", 136: "cp950", 161: "cp1253", 162: "cp1254", 163: "cp1258",
            177: "cp1255", 178: "cp1256", 186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250", 77: "mac_roman"}
REFUSED = {"revised": tr("des modifications suivies"), "deleted": tr("des modifications suivies"),
           "revisions": tr("le suivi des modifications activé"), "formprot": tr("une protection"),
           "annotprot": tr("une protection"), "allprot": tr("une protection"), "readprot": tr("une protection")}


def tokens(data):
    """[(kind, value, number, start, end)]"""
    out, at = [], 0
    while at < len(data):
        found = TOKEN.match(data, at)
        if not found:
            raise NotEditable(tr("Ce document RTF est endommagé."))
        kind = found.lastgroup if found.lastgroup != "number" else "word"
        value = found[kind]
        number = int(found["number"]) if found["number"] else None
        end = found.end()
        if kind == "word" and value == b"bin":
            end += max(number or 0, 0)
        out.append((kind, value.decode("latin-1"), number, at, end))
        at = end
    return out


class Rtf(Model):
    def __init__(self, data):
        super().__init__(data)
        self.source = data
        if not data.startswith(b"{\\rtf"):
            raise NotEditable(tr("Ce fichier n’est pas un document RTF."))
        self.tokens = tokens(data)
        self.codepage, self.charsets, self.names = "cp1252", {}, {}
        self.header()
        self.body()

    # ------------------------------------------------ fonts and style names

    def header(self):
        depth, fonts, styles, font, style, name = 0, None, None, None, 0, []
        for kind, value, number, start, end in self.tokens:
            if kind == "open":
                depth += 1
                style, name = 0, []
                continue
            if kind == "close":
                if styles is not None and depth == styles + 1:
                    self.names[style] = "".join(name).split(";")[0].strip()
                depth -= 1
                fonts = None if fonts is not None and depth < fonts else fonts
                styles = None if styles is not None and depth < styles else styles
                continue
            if kind == "word":
                if value == "ansicpg" and number:
                    self.codepage = f"cp{number}"
                elif value == "mac" and depth == 1:
                    self.codepage = "mac_roman"
                elif value == "fonttbl":
                    fonts = depth
                elif value == "stylesheet":
                    styles = depth
                elif fonts is not None and value == "f":
                    font = number
                elif fonts is not None and value == "fcharset":
                    self.charsets[font] = number
                elif styles is not None and value == "s":
                    style = number
                elif styles is not None and value in ("cs", "ds", "ts"):
                    style = None
            elif kind == "text" and styles is not None and depth == styles + 1:
                name.append(value)

    def encoding(self, font):
        charset = self.charsets.get(font, 1)
        if charset == 2:
            return None  # symbols: their characters are not text
        return CHARSETS.get(charset, self.codepage)

    # ------------------------------------------------ the body

    def body(self):
        state = {"b": False, "i": False, "u": False, "uc": 1, "font": None}
        stack, ts, n = [], self.tokens, 0
        self.default_font = None
        paragraph = Paragraph()
        style, intable, row, cell, table, tabled = 0, False, 1, 1, 0, False  # tabled: the last paragraph was
        chunk = None  # [start, end, [bytes or str], fmt, font]
        depth, closing = 0, None

        def flush():
            nonlocal chunk
            if chunk:
                self.slot(paragraph, *chunk)
                chunk = None

        def add(start, end, item):
            nonlocal chunk
            if not chunk:
                chunk = [start, end, [], (state["b"], state["i"], state["u"]), state["font"]]
            chunk[1] = end
            chunk[2].append(item)

        def finish(at):
            nonlocal paragraph, row, cell, table, tabled
            flush()
            if not paragraph.slots:
                paragraph.slots.append(Slot(at, at, "empty", fmt=(state["b"], state["i"], state["u"])))
            paragraph.style = self.names.get(style, "")
            heading = re.match(r"heading (\d)", paragraph.style.lower())
            paragraph.heading = int(heading[1]) if heading else 0
            if intable:
                if not tabled:
                    table, row, cell = table + 1, 1, 1
                paragraph.where = tr("Tableau {0} · ligne {1}, colonne {2}").format(table, row, cell)
            tabled = intable
            self.paragraphs.append(paragraph)
            if len(self.paragraphs) > PARAGRAPHS:
                raise NotEditable(tr("Ce document est trop long pour être modifié ici."))
            paragraph = Paragraph()

        while n < len(ts):
            kind, value, number, start, end = ts[n]
            if kind == "open":
                flush()
                first = ts[n + 1] if n + 1 < len(ts) else ("", "", None, 0, 0)
                star = first[0] == "symbol" and first[1] == "*"
                word = ts[n + 2] if star and n + 2 < len(ts) else first
                name = word[1] if word[0] == "word" else ""
                if star and name == "shppict":
                    name = "pict"
                if name in OBJECTS or star or name in HIDDEN:
                    close = self.skip(n)
                    if name in OBJECTS:
                        shown = self.words(n, close) if name in ("field", "upr") else ""
                        paragraph.slots.append(Slot(start, ts[close][4], "object", label(shown, OBJECTS[name])))
                    n = close + 1
                    continue
                stack.append(dict(state))
                depth += 1
            elif kind == "close":
                flush()
                depth -= 1
                if depth <= 0:
                    closing = start
                    break
                state = stack.pop()
            elif kind == "text":
                add(start, end, ts[n][1].encode("latin-1"))
            elif kind == "hex":
                add(start, end, bytes.fromhex(value))
            elif kind == "symbol":
                if value in SYMBOLS:
                    add(start, end, SYMBOLS[value])
                elif value in "\r\n":
                    finish(start)  # an old way of writing \par
                else:
                    flush()
            elif kind == "word":
                if value in REFUSED and number != 0:
                    raise NotEditable(tr("Ce document contient {0}.").format(REFUSED[value]))
                if value == "u" and number is not None:
                    add(start, end, chr(number % 0x10000))
                    n = self.fallback(n, state["uc"], add)
                    continue
                if value in CHARS:
                    add(start, end, CHARS[value])
                elif value in ("par", "sect"):
                    finish(start)
                elif value in ("cell", "nestcell"):
                    intable = True
                    finish(start)
                    cell += 1
                elif value == "row":
                    flush()
                    row, cell = row + 1, 1
                elif value == "page":
                    flush()
                    paragraph.slots.append(Slot(start, end, "object", label("", tr("saut de page"))))
                else:
                    flush()
                    if value in ("b", "i"):
                        state[value] = number != 0
                    elif value == "ulnone":
                        state["u"] = False
                    elif value == "ul" or value in ("uld", "uldb", "ulw", "ulwave", "ulth", "uldash"):
                        state["u"] = number != 0
                    elif value == "plain":
                        state.update(b=False, i=False, u=False, font=self.default_font)
                    elif value == "f":
                        state["font"] = number
                    elif value == "deff":
                        self.default_font = state["font"] = number
                    elif value == "uc":
                        state["uc"] = number or 0
                    elif value == "pard":
                        style, intable = 0, False
                    elif value == "s":
                        style = number
                    elif value == "intbl":
                        intable = True
            n += 1
        if closing is None:
            raise NotEditable(tr("Ce document RTF est incomplet."))
        flush()
        if paragraph.slots or not self.paragraphs:
            finish(closing)

    def skip(self, n):
        """The index of the brace closing the group opened at token n."""
        depth = 0
        for k in range(n, len(self.tokens)):
            kind = self.tokens[k][0]
            depth += 1 if kind == "open" else -1 if kind == "close" else 0
            if kind == "word" and self.tokens[k][1] in ("revised", "deleted"):
                raise NotEditable(tr("Ce document contient des modifications suivies."))
            if not depth:
                return k
        raise NotEditable(tr("Ce document RTF est incomplet."))

    def words(self, first, last):
        """The text shown by a field."""
        out, showing = [], False
        for kind, value, number, *_ in self.tokens[first:last]:
            if kind == "word" and value == "fldrslt":
                showing = True
            elif showing and kind == "text":
                out.append(value)
            elif showing and kind == "hex":
                out.append(bytes.fromhex(value).decode(self.codepage, "replace"))
            elif showing and kind == "word" and value == "u" and number is not None:
                out.append(chr(number % 0x10000))
        return "".join(out)

    def fallback(self, n, count, add):
        """Skip the characters written after a \\u for older programs, keeping them in the chunk."""
        ts, n = self.tokens, n + 1
        while count > 0 and n < len(ts):
            kind, value, _, start, end = ts[n]
            if kind == "text":
                used = min(count, len(value))
                add(start, end, b"")
                if used < len(value):
                    add(start, end, value[used:].encode("latin-1"))
                count -= used
            elif kind in ("hex", "symbol"):
                add(start, end, b"")
                count -= 1
            elif kind != "newline":
                break
            n += 1
        return n

    def slot(self, paragraph, start, end, items, fmt, font):
        encoding, text, pending = self.encoding(font), [], b""
        try:
            for item in [*items, ""]:
                if isinstance(item, bytes):
                    pending += item
                    continue
                if pending:
                    if encoding is None:
                        raise LookupError
                    text.append(pending.decode(encoding))
                    pending = b""
                text.append(item)
            # the two halves of a character outside the basic plane
            text = "".join(text).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
        except (LookupError, UnicodeError):
            return paragraph.slots.append(Slot(start, end, "object", label("", "symboles")))
        if text:
            paragraph.slots.append(Slot(start, end, "text", text, fmt))

    # ------------------------------------------------ writing

    def render(self, paragraph, slot, text, fmt):
        words = "".join(word for word, want, had in zip(
            (("\\b", "\\i", "\\ul")), fmt, slot.fmt) if want != had and want)
        words += "".join(word for word, want, had in zip(
            ("\\b0", "\\i0", "\\ulnone"), fmt, slot.fmt) if want != had and not want)
        out = []
        for char in text:
            if char == "\t":
                out.append("\\tab ")
            elif char == BREAK:
                out.append("\\line ")
            elif char in "\\{}":
                out.append("\\" + char)
            elif char in ("\u00a0", "\u2011", "\u00ad"):
                out.append({"\u00a0": "\\~", "\u2011": "\\_", "\u00ad": "\\-"}[char])
            elif " " <= char <= "~":
                out.append(char)
            else:
                units = char.encode("utf-16-le", "replace")
                for k in range(0, len(units), 2):
                    out.append(f"\\u{int.from_bytes(units[k:k + 2], 'little', signed=True)}?")
        # a group: what it changes ends with it, and it cannot run into the word before
        return ("{\\uc1" + words + " " + "".join(out) + "}").encode("ascii")

    def separator(self, paragraph, slot):
        return b"{\\par }"

    def pack(self, patches):
        return spliced(self.data, patches)
