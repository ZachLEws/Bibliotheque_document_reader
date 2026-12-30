"""Which language a text is written in, and which parts of it to colour. No Qt.

Pygments does the work when it is installed; otherwise a small highlighter knows comments,
strings, numbers, keywords and markup. A span is (start, end, category)."""
# Path from repository root: bureau/highlight.py
import json
import re
from pathlib import Path

TEXT = "text"

# language: (Pygments lexer, extensions)
LANGUAGES = {
    "python": ("python", "py pyw"), "javascript": ("javascript", "js mjs cjs"), "jsx": ("jsx", "jsx"),
    "typescript": ("typescript", "ts"), "tsx": ("tsx", "tsx"), "java": ("java", "java"), "kotlin": ("kotlin", "kt"),
    "c": ("c", "c h"), "cpp": ("cpp", "cpp hpp cc"), "csharp": ("csharp", "cs"), "go": ("go", "go"),
    "rust": ("rust", "rs"), "ruby": ("ruby", "rb"), "php": ("php", "php"), "swift": ("swift", "swift"),
    "scala": ("scala", "scala"), "lua": ("lua", "lua"), "r": ("r", "r"), "sql": ("sql", "sql"),
    "shell": ("bash", "sh bash zsh"), "powershell": ("powershell", "ps1"), "batch": ("batch", "bat cmd"),
    "vbscript": ("vbscript", "vbs"), "html": ("html", "html htm"), "css": ("css", "css"), "scss": ("scss", "scss"),
    "less": ("less", "less"), "vue": ("vue", "vue"), "svelte": ("html", "svelte"), "xml": ("xml", "xml svg csproj"),
    "json": ("json", "json jsonc ipynb"), "yaml": ("yaml", "yaml yml"), "toml": ("toml", "toml"),
    "ini": ("ini", "ini cfg conf"), "markdown": ("markdown", "md markdown"), "rst": ("rst", "rst"),
    "tex": ("tex", "tex"), "docker": ("docker", ""), "make": ("make", "mk"),
    TEXT: (None, "txt log csv tsv"),
}
BY_EXTENSION = {"." + e: name for name, (_, extensions) in LANGUAGES.items() for e in extensions.split()}
BY_NAME = {"dockerfile": "docker", "makefile": "make", "gemfile": "ruby", "pipfile": "toml"}
INTERPRETERS = {"python": "python", "pypy": "python", "node": "javascript", "deno": "typescript", "bash": "shell",
                "sh": "shell", "zsh": "shell", "dash": "shell", "ksh": "shell", "ruby": "ruby", "php": "php",
                "lua": "lua", "pwsh": "powershell", "rscript": "r"}

# The colours of the Dark+ and Light+ themes of VS Code
THEMES = {
    "dark": {"background": "#1e1e1e", "foreground": "#d4d4d4", "line": "#2a2d2e", "selection": "#264f78",
             "numbers": "#858585", "current_number": "#c6c6c6", "match": "#623315",
             "comment": "#6a9955", "string": "#ce9178", "escape": "#d7ba7d", "number": "#b5cea8",
             "keyword": "#569cd6", "control": "#c586c0", "type": "#4ec9b0", "function": "#dcdcaa",
             "variable": "#9cdcfe", "tag": "#569cd6"},
    "light": {"background": "#ffffff", "foreground": "#000000", "line": "#f0f0f0", "selection": "#add6ff",
              "numbers": "#237893", "current_number": "#0b216f", "match": "#f8c9ab",
              "comment": "#008000", "string": "#a31515", "escape": "#ee0000", "number": "#098658",
              "keyword": "#0000ff", "control": "#af00db", "type": "#267f99", "function": "#795e26",
              "variable": "#001080", "tag": "#800000"},
}
CONTROL = frozenset("if else elif for foreach while do switch case default break continue return yield try except "
                    "catch finally raise throw import from include require using export await with as then fi done "
                    "esac goto match when".split())


def _shebang(text):
    if not text.startswith("#!"):
        return None
    words = text[2:].split("\n", 1)[0].split()
    if words and Path(words[0]).name == "env":
        words = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
    if not words:
        return None
    return INTERPRETERS.get(re.sub(r"[\d.]+$", "", Path(words[0]).name.lower()))


def language_of(name, text=""):
    """The language from the file's name, else from its first line or its content."""
    path = Path(str(name))
    found = BY_NAME.get(path.name.lower()) or BY_EXTENSION.get(path.suffix.lower())
    if found:
        return found
    found = _shebang(text)
    if found:
        return found
    start = text[:200].lstrip().lower()
    if start.startswith("<?php"):
        return "php"
    if start.startswith("<?xml"):
        return "xml"
    if start.startswith(("<!doctype html", "<html")):
        return "html"
    if start.startswith(("{", "[")):
        try:
            json.loads(text)
            return "json"
        except (ValueError, RecursionError):
            pass
    return TEXT


# ---------------------------------------------------------------- with Pygments

def _pygments_spans(text, language):
    """Raises ImportError or another error if Pygments can't do this language."""
    from pygments.lexers import get_lexer_by_name
    from pygments.token import Comment, Keyword, Name, Number, Operator, String
    lexer = get_lexer_by_name(LANGUAGES[language][0])
    kinds = ((Comment.Preproc, "control"), (Comment, "comment"), (String.Escape, "escape"), (String, "string"),
             (Number, "number"), (Keyword.Type, "type"), (Keyword.Namespace, "control"), (Keyword, "keyword"),
             (Operator.Word, "keyword"), (Name.Builtin.Pseudo, "variable"), (Name.Class, "type"),
             (Name.Namespace, "type"), (Name.Exception, "type"), (Name.Function, "function"),
             (Name.Decorator, "function"), (Name.Builtin, "function"), (Name.Tag, "tag"),
             (Name.Attribute, "variable"), (Name.Variable, "variable"), (Name.Property, "variable"))
    spans = []
    for start, token, value in lexer.get_tokens_unprocessed(text):
        category = next((name for kind, name in kinds if token in kind), None)
        if category == "keyword" and value.strip() in CONTROL:
            category = "control"
        elif category is None and token in Name and text[start + len(value):start + len(value) + 1] == "(":
            category = "function"
        if category and value.strip():
            spans.append((start, start + len(value), category))
    return spans


# ---------------------------------------------------------------- without Pygments

KEYWORDS = frozenset(
    "and as assert async await break case catch class const continue def default del do elif else enum except export "
    "extends false False final finally fn for foreach from func function go goto if implements import in interface is "
    "lambda let match mod mut namespace new nil None nonlocal not null or package pass private protected public pub "
    "raise return self static struct super switch then this throw trait true True try type typeof use using var void "
    "while with yield fi done esac echo local then SELECT FROM WHERE INSERT UPDATE DELETE CREATE TABLE JOIN ON "
    "ORDER GROUP BY AND OR NOT NULL select from where insert update delete create table join order group".split())
STRING = r'"(?:\\.|[^"\\\n])*"?'
SINGLE = r"'(?:\\.|[^'\\\n])*'?"
HASH = r"(?<![\w$&{])#[^\n]*"
SLASH = r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"
COMMENTS = {
    **dict.fromkeys(("javascript", "jsx", "typescript", "tsx", "java", "kotlin", "c", "cpp", "csharp", "go", "rust",
                     "swift", "scala", "scss", "less", "json"), SLASH),
    **dict.fromkeys(("python", "ruby", "shell", "r", "yaml", "toml", "docker", "make"), HASH),
    "powershell": r"<#[\s\S]*?(?:#>|\Z)|" + HASH, "php": SLASH + "|" + HASH, "css": r"/\*[\s\S]*?(?:\*/|\Z)",
    "sql": r"--[^\n]*|/\*[\s\S]*?(?:\*/|\Z)", "lua": r"--[^\n]*", "ini": r"(?m:^[ \t]*[;#][^\n]*)",
    "tex": r"(?<!\\)%[^\n]*", "batch": r"(?im:^[ \t]*(?:rem\b|::)[^\n]*)", "vbscript": r"'[^\n]*",
}
MARKUP = frozenset(("html", "xml", "vue", "svelte"))
KEYED = frozenset(("json", "yaml", "toml", "ini", "css", "scss", "less"))  # "name:" or "name ="


def _pattern(language):
    if language in MARKUP:
        return (r"(?P<comment><!--[\s\S]*?(?:-->|\Z))|(?P<tag></?[A-Za-z][\w:.-]*|/?>)"
                rf"|(?P<variable>[\w:.@-]+(?==[\"']))|(?P<string>(?<==)(?:{STRING}|{SINGLE}))")
    if language == "markdown":
        return (r"(?P<string>```[\s\S]*?(?:```|\Z)|`[^`\n]*`)|(?P<keyword>(?m:^#{1,6}[ \t][^\n]*))"
                r"|(?P<function>\[[^\]\n]*\]\([^)\n]*\))")
    parts = []
    if language in COMMENTS:
        parts.append(f"(?P<comment>{COMMENTS[language]})")
    if language == "python":
        parts.insert(0, r"(?P<docstring>\"\"\"[\s\S]*?(?:\"\"\"|\Z)|'''[\s\S]*?(?:'''|\Z))")
    if language in KEYED:
        parts.append(r"(?P<variable>(?m:^[ \t]*(?:-[ \t]+)?)?(?:\"[^\"\n]*\"|(?<![\w-])[A-Za-z_][\w.-]*)(?=[ \t]*[:=]))")
    single = r"'(?:\\.|[^'\\\n])'" if language == "rust" else SINGLE  # 'a alone is a lifetime
    quotes = [STRING, single] + ([r"`(?:\\.|[^`\\])*`?"] if language in ("javascript", "jsx", "typescript", "tsx",
                                                                         "go") else [])
    parts += [f"(?P<string>{'|'.join(quotes)})", r"(?P<number>\b(?:0[xX][\da-fA-F]+|\d+(?:\.\d+)?)\b)",
              r"(?P<decorator>(?<![\w.])@[A-Za-z_][\w.]*)", r"(?P<word>[A-Za-z_]\w*)"]
    return "|".join(parts)


def _fallback_spans(text, language):
    spans = []
    for match in re.finditer(_pattern(language), text):
        category, value = match.lastgroup, match[0]
        if category == "word":
            if value in KEYWORDS:
                category = "control" if value in CONTROL else "keyword"
            elif text[match.end():match.end() + 1] == "(":
                category = "function"
            elif value[0].isupper() and not value.isupper():
                category = "type"
            else:
                continue
        category = {"docstring": "string", "decorator": "function"}.get(category, category)
        spans.append((match.start(), match.end(), category))
    return spans


def spans(text, language):
    """The parts to colour, in order. Plain text has none."""
    if language not in LANGUAGES or language == TEXT:
        return []
    try:
        return _pygments_spans(text, language)
    except Exception:  # not installed, or a version without this lexer
        return _fallback_spans(text, language)
