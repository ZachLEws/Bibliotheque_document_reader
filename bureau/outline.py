"""The classes, functions, methods and headings of a code or markup file, with their lines.
The text is only parsed, never run. No Qt.

Python is read by its own parser and HTML by the standard library's. Markdown, LaTeX and the
languages with braces are read here, which is less exact: what could not be followed is said."""
# Path from repository root: bureau/outline.py
import ast
import re
import warnings
from bisect import bisect_right
from collections import namedtuple
from html.parser import HTMLParser

from . import todos
from .i18n import tr

LIMIT = 500_000  # characters: more would freeze the window
SYMBOLS = 2000
HEADER = 1000  # characters read before a brace

# depth: 0 at the top; line: from 1
Symbol = namedtuple("Symbol", "depth kind name line")
# symbols is None when the language has no outline; note says what is missing, "" if nothing
Outline = namedtuple("Outline", "symbols note")

# language: the extension whose comment and string syntax it has
BRACES = {"javascript": ".js", "jsx": ".jsx", "typescript": ".ts", "tsx": ".tsx", "java": ".java", "kotlin": ".kt",
          "c": ".c", "cpp": ".cpp", "csharp": ".cs", "go": ".go", "rust": ".rs", "swift": ".swift",
          "scala": ".scala", "php": ".php", "shell": ".sh", "powershell": ".ps1"}
SCRIPTS = frozenset(("javascript", "jsx", "typescript", "tsx"))


def supported(language):
    return language in BRACES or language in ("python", "markdown", "html", "tex")


def outline(text, language):
    """The outline of a text whose lines end with "\\n"."""
    if not supported(language):
        return Outline(None, "")
    notes = []
    if len(text) > LIMIT:
        text = text[:text.rfind("\n", 0, LIMIT) + 1]
        notes.append(tr("fichier trop long, seul le début est analysé"))
    text = text.removeprefix("\ufeff")
    try:
        if language in BRACES:
            symbols = _braces(text, language, notes)
        else:
            symbols = {"python": _python, "markdown": _markdown, "html": _html, "tex": _tex}[language](text, notes)
    except Exception:  # a parser must never stop the preview
        symbols = []
        notes.append(tr("l’analyse a échoué"))
    if len(symbols) > SYMBOLS:
        symbols = symbols[:SYMBOLS]
        notes.append(tr("seuls les {0} premiers éléments sont listés").format(SYMBOLS))
    return Outline(symbols, tr("Plan incomplet : ") + " ; ".join(notes) + "." if notes else "")


def _headings(found):
    """[(level, name, line)] as symbols: a heading is inside the last one of a smaller level."""
    symbols, open_levels = [], []
    for level, name, line in found:
        while open_levels and open_levels[-1] >= level:
            open_levels.pop()
        symbols.append(Symbol(len(open_levels), "titre", name, line))
        open_levels.append(level)
    return symbols


# ---------------------------------------------------------------- Python

def _python(text, notes):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        line = getattr(error, "lineno", None)
        notes.append(tr("erreur de syntaxe") + (tr(" à la ligne {0}").format(line) if line else "") + tr(", lecture approximative"))
        return _python_lines(text)
    symbols = []
    stack = [(node, 0, False) for node in reversed(tree.body)]  # node, depth, directly in a class
    while stack:
        node, depth, in_class = stack.pop()
        inside = depth
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            is_class = isinstance(node, ast.ClassDef)
            symbols.append(Symbol(depth, "classe" if is_class else "méthode" if in_class else "fonction",
                                  node.name, node.lineno))
            inside, in_class = depth + 1, is_class
        # statements only: definitions can't be inside an expression
        children = [x for x in ast.iter_child_nodes(node) if not isinstance(x, ast.expr)]
        stack += [(child, inside, in_class) for child in reversed(children)]
    return symbols


def _python_lines(text):
    """def and class lines, nested by their indentation, for a file Python can't parse."""
    text = re.sub(todos.TRIPLE, lambda m: "\n" * m[0].count("\n"), text)
    symbols, open_blocks = [], []  # (indentation, is a class)
    for number, line in enumerate(text.split("\n"), 1):
        found = re.match(r"([ \t]*)(?:async[ \t]+)?(def|class)[ \t]+(\w+)", line)
        if not found:
            continue
        indent = len(found[1].expandtabs())
        while open_blocks and open_blocks[-1][0] >= indent:
            open_blocks.pop()
        is_class = found[2] == "class"
        kind = "classe" if is_class else "méthode" if open_blocks and open_blocks[-1][1] else "fonction"
        symbols.append(Symbol(len(open_blocks), kind, found[3], number))
        open_blocks.append((indent, is_class))
    return symbols


# ---------------------------------------------------------------- markup

def _markdown(text, notes):
    lines = text.split("\n")
    start = 0
    if lines[0].strip() == "---":  # front matter
        start = next((n + 1 for n in range(1, len(lines)) if lines[n].strip() in ("---", "...")), 0)
    found, fence, comment, paragraph = [], "", False, None
    for number in range(start, len(lines)):
        line = lines[number]
        if fence:
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = ""
            continue
        if comment:
            comment = "-->" not in line
            continue
        if opening := re.match(r" {0,3}(`{3,}|~{3,})", line):
            fence, paragraph = opening[1], None
        elif line.lstrip().startswith("<!--"):
            comment, paragraph = "-->" not in line, None
        elif heading := re.match(r" {0,3}(#{1,6})(?:[ \t]+(.*))?$", line):
            name = re.sub(r"(?:^|[ \t]+)#+$", "", (heading[2] or "").strip())
            if name:
                found.append((len(heading[1]), name, number + 1))
            paragraph = None
        elif paragraph and re.match(r" {0,3}(=+|-+)[ \t]*$", line):  # the line above was a heading
            found.append((1 if "=" in line else 2, paragraph[0], paragraph[1]))
            paragraph = None
        elif not line.strip() or re.match(r" {4}|\t| {0,3}(?:[-*+>|]|\d+[.)])(?:[ \t]|$)", line):
            paragraph = None
        else:
            paragraph = paragraph or (line.strip(), number + 1)
    return _headings(found)


class _Headings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.open = [], None  # open: [level, texts, line]

    def handle_starttag(self, tag, attrs):
        if re.fullmatch("h[1-6]", tag):
            self.finish()
            self.open = [int(tag[1]), [], self.getpos()[0]]

    def handle_endtag(self, tag):
        if re.fullmatch("h[1-6]", tag):
            self.finish()

    def handle_data(self, data):
        if self.open:
            self.open[1].append(data)

    def finish(self):
        if self.open:
            level, texts, line = self.open
            self.found.append((level, " ".join("".join(texts).split())[:200] or tr("(sans texte)"), line))
            self.open = None


def _html(text, notes):
    parser = _Headings()
    parser.feed(text)
    parser.close()
    if parser.open:
        notes.append(tr("titre non fermé à la ligne {0}").format(parser.open[2]))
        parser.finish()
    return _headings(parser.found)


def _tex(text, notes):
    levels = ("part", "chapter", "section", "subsection", "subsubsection")
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        line = re.sub(r"(?<!\\)%.*", "", line)
        for match in re.finditer(r"\\(" + "|".join(levels) + r")\*?(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", line):
            found.append((levels.index(match[1]), match[2].strip(), number))
    return _headings(found)


# ---------------------------------------------------------------- languages with braces

# a / where a value is expected starts a regular expression, which may hold braces and quotes
REGEX = r"(?P<before>(?:^|[=(,:\[!&|?;{}]|\breturn)[ \t]*)(?P<r>/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/)"
NAME = r"[A-Za-z_$][\w$]*"
CLASS = re.compile(r"(?<![\w.$])(class|interface|trait|namespace|module|object|record|protocol|extension)[ \t\n]+"
                   r"(?!(?:extends|implements)\b)([A-Za-z_$][\w$]*(?:(?:\.|::|\\)[\w$]+)*)(?![\w$]|\s*[>,=])")
STRUCT = re.compile(r"(?<![\w.$])(?:struct|union|enum(?:\s+class)?)\s+(\w+)\s*(?:<[^<>]*>)?\s*(?::[^(){}]*)?"
                    r"(?:where\b[^(){}]*)?$")
GO_TYPE = re.compile(r"\btype\s+(\w+)(?:\[[^\]]*\])?\s+(?:struct|interface)\s*$")
IMPL = re.compile(r"(?<![\w.])impl\b(?:\s*<(?:[^<>]|<[^<>]*>)*>)?\s*([^{}]+?)\s*(?:\bwhere\b[^{}]*)?$")
KEYWORD_FUNCTION = re.compile(r"(?<![\w.$])(?:function\b\s*\*?|func\b|fn\b|fun\b|def\b)\s*&?\s*"
                              r"(?:\([^()]*\)\s*)?(?:<[^()]*>\s*)?(?:[\w<>?]+\.)?([A-Za-z_$][\w$]*)")
SHELL_FUNCTION = re.compile(r"(?i)(?:^|\s)(?:(?:function|filter)\s+([\w:.-]+)(?:\s*\([^{}]*\))?|([\w:.-]+)\s*\(\s*\))\s*$")
ASSIGNED = re.compile(rf"({NAME})\s*(?::[^=;(){{}}]+)?[=:]\s*(?:async\s+)?(?:function\b\s*\*?\s*\([^()]*\)|"
                      rf"(?:(?:<[^<>()]*>\s*)?\((?:[^()]|\([^()]*\))*\)(?:\s*:\s*[^=;{{}}]+)?|{NAME})\s*=>)\s*$")
ARROW = re.compile(rf"(?<![\w.$])(?:const|let|var)\s+({NAME})\s*(?::[^=;]+)?=\s*(?:async\s+)?"
                   rf"(?:\([^()]*\)(?:\s*:\s*[^=;{{}}]+)?|{NAME})\s*=>")
CALLED = re.compile(r"(?<![\w$@.])(~?[A-Za-z_$][\w$]*)\s*(?:<[^<>()]*>)?\s*\(")
AFTER_ARGUMENTS = re.compile(r"\s*(?:(?:const|noexcept|override|final|async)\b\s*)*"
                             r"(?:(?:throws\b|where\b|->|:)[^=;]*)?")
NOT_NAMES = frozenset("if for foreach while switch catch else do return function using lock synchronized fixed when "
                      "match elif until sizeof typeof new await throw with guard unless and or not".split())
C_LIKE = frozenset(("c", "cpp", "java", "csharp"))


def _mask(text, language):
    """The text with comments, strings and preprocessor lines blanked, so that every brace
    left is one of the code. Lines and positions stay."""
    def blank(value):
        return re.sub(r"[^\n]", " ", value)

    pattern = todos.SYNTAX[BRACES[language]].pattern
    if language in SCRIPTS:
        pattern += "|" + REGEX
    if language in ("c", "cpp", "csharp"):
        pattern = r"(?P<d>^[ \t]*#(?:[^\n]*\\\n)*[^\n]*)|" + pattern
    return re.sub(pattern, lambda m: m["before"] + blank(m["r"]) if m.lastgroup == "r" else blank(m[0]),
                  text, flags=re.MULTILINE | re.IGNORECASE)


def _named(header, language, in_class):
    """(kind, name, position) of what the block opened after this header defines, or None."""
    def function(match, group=1):
        return "méthode" if in_class else "fonction", match[group], match.start(group)

    if language in ("shell", "powershell"):
        if found := SHELL_FUNCTION.search(header):
            return function(found, 1 if found[1] else 2)
        if language == "shell":
            return None
    if found := CLASS.search(header):
        kind = {"interface": "interface", "protocol": "interface", "trait": "trait", "namespace": tr("espace de noms"),
                "module": "module", "extension": "extension"}.get(found[1], "classe")
        return kind, found[2], found.start(2)
    if language == "go" and (found := GO_TYPE.search(header)):
        return "type", found[1], found.start(1)
    if language == "rust" and (found := IMPL.search(header)):
        return "implémentation", " ".join(found[1].split()), found.start(1)
    if found := STRUCT.search(header):
        return "type", found[1], found.start(1)
    if (found := KEYWORD_FUNCTION.search(header)) and found[1] not in NOT_NAMES:
        return function(found)
    if found := ASSIGNED.search(header):
        return function(found)
    if language not in C_LIKE and language not in SCRIPTS:
        return None
    if language in SCRIPTS and header.rstrip().endswith("=>"):
        return None
    for found in CALLED.finditer(header):  # name(arguments) {
        if found[1] in NOT_NAMES or re.search(r"\bnew\s+$", header[:found.start()]):
            continue
        depth, end = 1, found.end()
        while end < len(header) and depth:
            depth += {"(": 1, ")": -1}.get(header[end], 0)
            end += 1
        if not depth and AFTER_ARGUMENTS.fullmatch(header, end):
            return function(found)
    return None


def _braces(text, language, notes):
    code = _mask(text, language)
    starts = [0, *(m.end() for m in re.finditer("\n", code))]
    symbols = []
    blocks = []  # (symbol or None, header start to restore, or None for a block of code)
    depth, start, extra = 0, 0, 0

    def add(kind, name, position):
        symbols.append(Symbol(depth, kind, name, bisect_right(starts, position)))

    for mark in re.finditer(r"[{};]", code):
        sign, position = mark[0], mark.start()
        begin = max(start, position - HEADER)
        header = code[begin:position]
        if sign == "{":
            before = header.rstrip()[-1:]
            if before and before in "(,=[:?" and not (before == ":" and CLASS.search(header)):
                blocks.append((None, start))  # an object or a pattern: the statement goes on after it
            else:
                in_class = bool(blocks) and any(
                    b[0] in ("classe", "interface", "trait", "implémentation", "extension")
                    for b in blocks[-1:])
                found = _named(header, language, in_class)
                if found:
                    add(found[0], found[1], begin + found[2])
                    depth += 1
                blocks.append((found[0] if found else None, None))
            start = position + 1
        elif sign == "}":
            if not blocks:
                extra += 1
                start = position + 1
                continue
            kind, restore = blocks.pop()
            depth -= kind is not None
            start = position + 1 if restore is None else restore
        else:
            if language in SCRIPTS:
                for found in ARROW.finditer(header):
                    if "{" not in code[begin + found.end():position]:
                        add("fonction", found[1], begin + found.start(1))
            if header.count("(") <= header.count(")"):  # not the ; of for (;;)
                start = position + 1
    if blocks or extra:
        notes.append(tr("accolades non équilibrées, l’imbrication peut être fausse"))
    return symbols
