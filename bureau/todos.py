"""TODO and FIXME comments in the code files of projects. Files are only read. No Qt."""
# Path from repository root: bureau/todos.py
import codecs
import json
import os
import re
import threading
import time
from pathlib import Path

from . import filetypes
from .i18n import tr

SIZE_LIMIT = 1024 ** 2  # bytes: larger code files are generated or data
FILE_LIMIT = 20_000  # files listed in one project
EXCERPT = 160
# besides the folders the library always skips: more dependencies and build results
SKIPPED_FOLDERS = frozenset(("target", "vendor", "bower_components", "site-packages", "obj", "coverage", "pods"))
MARKER = re.compile(r"\b(TODO|FIXME)\b")
VERSION = 1  # of the saved results: raise it when the extraction changes

# Pieces of a comment syntax. Strings are matched so that what they hold is not a comment.
DOUBLE, SINGLE = r'"(?:\\.|[^"\\\n])*"', r"'(?:\\.|[^'\\\n])*'"
CHARACTER = r"'(?:\\.[^'\n]{0,8}|[^'\\\n])'"  # Rust writes lifetimes with a lone quote
TEMPLATE, TRIPLE = r"`(?:\\.|[^`\\])*`", r'"""[\s\S]*?(?:"""|\Z)|' + r"'''[\s\S]*?(?:'''|\Z)"
BLOCK, SLASH = r"/\*[\s\S]*?(?:\*/|\Z)", r"//[^\n]*"
HASH = r"(?<![^\s;(])#[^\n]*"  # not the # of $# or ${x#y}
MARKUP = r"<!--[\s\S]*?(?:-->|\Z)"


def _syntax(comments, strings=()):
    parts = [f"(?P<s>{'|'.join(strings)})"] if strings else []
    return re.compile("|".join([*parts, f"(?P<c>{'|'.join(comments)})"]), re.MULTILINE | re.IGNORECASE)


SYNTAX = {}
for _suffixes, _pattern in (
        ("py pyw", _syntax((r"#[^\n]*",), (TRIPLE, DOUBLE, SINGLE))),
        ("js mjs cjs ts jsx tsx", _syntax((BLOCK, SLASH), (DOUBLE, SINGLE, TEMPLATE))),
        ("java kt c h cpp hpp cc cs go swift scala jsonc", _syntax((BLOCK, SLASH), (DOUBLE, CHARACTER, TEMPLATE))),
        ("rs", _syntax((BLOCK, SLASH), (DOUBLE, CHARACTER))),
        ("php", _syntax((BLOCK, SLASH, r"#(?!\[)[^\n]*", MARKUP), (DOUBLE, SINGLE))),
        ("scss less", _syntax((BLOCK, r"(?<![:\w])//[^\n]*"), (DOUBLE, SINGLE))),
        ("css", _syntax((BLOCK,), (DOUBLE, SINGLE))),
        ("html htm xml vue svelte", _syntax((MARKUP, BLOCK, r"(?<![:\w\"'/])//[^\n]*"))),
        ("rb sh bash zsh r yaml yml toml", _syntax((HASH,), (DOUBLE, SINGLE))),
        ("ps1", _syntax((r"<#[\s\S]*?(?:#>|\Z)", HASH), (DOUBLE, SINGLE))),
        ("sql", _syntax((BLOCK, r"--[^\n]*"), (DOUBLE, SINGLE))),
        ("lua", _syntax((r"--\[\[[\s\S]*?(?:\]\]|\Z)", r"--[^\n]*"), (DOUBLE, SINGLE))),
        ("bat cmd", _syntax((r"^[ \t]*@?(?:rem\b|::)[^\n]*",))),
        ("vbs", _syntax((r"'[^\n]*",), (DOUBLE,))),
        ("ini cfg conf", _syntax((r"^[ \t]*[;#][^\n]*",))),
        ("tex", _syntax((r"(?<!\\)%[^\n]*",)))):
    SYNTAX.update({"." + suffix: _pattern for suffix in _suffixes.split()})


def supported(name):
    name = name.casefold()
    return os.path.splitext(name)[1] in SYNTAX and ".min." not in name


def decode(data):
    """The text of a source file, None if it is binary. An unknown encoding is read as
    Windows Latin, so that line numbers and the markers themselves survive."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16", "replace")
    elif b"\0" in data[:8192]:
        return None
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def comments(text, suffix):
    """[(line from 1, "TODO" or "FIXME", excerpt)] for the markers written in comments."""
    found, line, seen = [], 1, 0
    for piece in SYNTAX[suffix].finditer(text):
        comment = piece.group("c")
        if comment is None:
            continue
        for marker in MARKER.finditer(comment):
            start = piece.start() + marker.start()
            line += text.count("\n", seen, start)
            seen = start
            rest = comment[marker.start():].split("\n", 1)[0]
            rest = re.sub(r"\s*(\*/|-->|#>|\]\])\s*$", "", rest).strip()
            found.append((line, marker[1], rest[:EXCERPT]))
    return found


def project_files(folder, problems, cancelled=None):
    """{relative path: (mtime_ns, size, added, kind)} of the project's own files on this
    computer. Raises OSError if the folder can't be listed."""
    offline, count = set(), [0]

    def tick():
        count[0] += 1
    found = filetypes.scan(folder, lambda path, error: problems.append((str(path), "illisible")), detect=False,
                           closed=SKIPPED_FOLDERS, offline=offline, progress=tick,
                           cancelled=lambda: count[0] >= FILE_LIMIT or bool(cancelled and cancelled()))
    if count[0] >= FILE_LIMIT:
        problems.append((str(folder), tr("très grand projet : seuls {0} fichiers sont regardés").format(FILE_LIMIT)))
    for name in offline:
        problems.append((str(Path(folder) / name), tr("en ligne seulement")))
    return {name: values for name, values in found.items() if name not in offline}


class Scan:
    """The comments of several projects, read on a thread. Only new and changed files are read
    again: cache_file remembers what each file held."""
    def __init__(self, projects, cache_file):
        """projects: [(key, name, folder)]."""
        self.projects, self.cache_file = list(projects), Path(cache_file)
        self.items, self.problems, self.read, self.kept = [], [], 0, 0
        self.cancelled = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    @property
    def running(self):
        return self.thread.is_alive()

    def cancel(self):
        self.cancelled.set()

    def load(self):
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            return data["files"] if data["version"] == VERSION else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def run(self):
        cache = self.load()
        for key, name, folder in self.projects:
            if self.cancelled.is_set():
                return
            try:
                self.project(cache, key, name, Path(folder))
            except OSError:
                self.problems.append((str(folder), tr("dossier introuvable ou inaccessible")))
            except Exception as error:  # one broken project must not hide the others
                self.problems.append((str(folder), tr("analyse impossible : {0}").format(error)))
        temp = self.cache_file.with_name(f"{self.cache_file.name}.{time.time_ns()}.tmp")
        try:
            temp.write_text(json.dumps({"version": VERSION, "files": cache}), encoding="utf-8")
            os.replace(temp, self.cache_file)
        except OSError:
            temp.unlink(missing_ok=True)  # the next scan reads everything again

    def project(self, cache, key, name, folder):
        files = project_files(folder, self.problems, self.cancelled.is_set)
        present = set()
        for relative, (mtime, size, _, kind) in sorted(files.items(), key=lambda x: x[0].casefold()):
            if self.cancelled.is_set():
                return
            path = folder / relative
            if kind != "code" or not supported(path.name) or os.path.islink(path):
                continue
            where = str(path)
            present.add(where)
            if size > SIZE_LIMIT:
                self.problems.append((where, tr("plus de {0} Mo").format(SIZE_LIMIT // 1024 ** 2)))
                continue
            saved = cache.get(where)
            if saved and saved[:2] == [mtime, size]:
                self.kept += 1
                found = saved[2]
            else:
                try:
                    with open(path, "rb") as file:
                        text = decode(file.read(SIZE_LIMIT + 1))
                except FileNotFoundError:
                    self.problems.append((where, tr("disparu pendant l’analyse")))
                    continue
                except OSError:
                    self.problems.append((where, "illisible"))
                    continue
                self.read += 1
                if text is None:
                    self.problems.append((where, tr("fichier binaire")))
                found = comments(text, path.suffix.lower()) if text is not None else []
                cache[where] = [mtime, size, found]
            self.items += [{"key": key, "project": name, "path": where, "file": relative, "line": line,
                            "tag": tag, "text": excerpt} for line, tag, excerpt in found]
        # forget the files that left this project
        prefix = os.path.join(str(folder), "")
        for where in [x for x in cache if x.startswith(prefix) and x not in present]:
            del cache[where]
