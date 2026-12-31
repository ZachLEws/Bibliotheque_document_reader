"""What a cover shows for each kind of entry. The make_* and project_info functions run in
worker processes; draw() paints the card of an entry that has no picture."""
# Path from repository root: bureau/cards.py
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path

import pymupdf

from .constants import SIZE
from .filetypes import IGNORED_FOLDERS, KINDS, ONLINE_ONLY, PDF, PROJECT
from .paths import resource_path
from ._qt import QColor, QFont, QFontMetrics, QImage, QImageReader, QPainter, QPainterPath, QPointF, QRect, QRectF, QSvgRenderer, Qt
from .i18n import tr

# Office files that LibreOffice can turn into a first page
OFFICE = frozenset(".doc .docx .docm .odt .rtf .ppt .pptx .pptm .pps .ppsx .odp".split())
OFFICE_LIMIT, OFFICE_TIMEOUT = 50 * 1024 ** 2, 60  # bytes, seconds


def find_office():
    """The LibreOffice program, or None."""
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    places = [Path(os.environ[name]) / "LibreOffice" / "program" / "soffice.exe"
              for name in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(name)]
    places.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))
    return next((str(p) for p in places if p.is_file()), None)


def picture_of(doc, office):
    """How the picture of an entry is made: "pdf", "image", "office" or None (a badge)."""
    if doc["kind"] == PDF:
        return PDF
    if doc["kind"] == "image":
        return "image"
    if office and doc["kind"] in ("document", "presentation") and doc["path"].suffix.lower() in OFFICE:
        return "office"


def _usable(path, limit=None):
    """A regular, non-empty file that is on this computer. Anything else is not opened."""
    try:
        info = os.stat(path)
    except OSError:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_size > 0 and (limit is None or info.st_size <= limit)
            and not getattr(info, "st_file_attributes", 0) & ONLINE_ONLY)


def _save(image, png):
    temp = f"{png}.tmp.png"
    if image.isNull() or not image.save(temp, "PNG"):
        return False
    os.replace(temp, png)
    return True


def _page_picture(path, png):
    """The first page of anything MuPDF opens, at cover size."""
    with pymupdf.open(path) as pdf:
        page = pdf[0]
        zoom = min(SIZE.width() / page.rect.width, SIZE.height() / page.rect.height)
        page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(f"{png}.tmp.png")
    os.replace(f"{png}.tmp.png", png)
    return True


def make_image(path, png):  # runs in a worker process
    """Save a reduced copy of an image as png. False if it can't be read."""
    try:
        if os.path.exists(png):
            return True
        if not _usable(path):
            return False
        if Path(path).suffix.lower() == ".svg":  # Qt needs an application to draw its text
            return _page_picture(path, png)
        reader = QImageReader(path)  # refuses pictures too large to hold in memory
        reader.setAutoTransform(True)  # photos taken sideways
        size = reader.size()
        side = max(SIZE.width(), SIZE.height())  # a square: the rotation is applied after scaling
        if size.isValid() and (size.width() > side or size.height() > side):
            reader.setScaledSize(size.scaled(side, side, Qt.KeepAspectRatio))
        image = reader.read()
        if not image.isNull() and (image.width() > SIZE.width() or image.height() > SIZE.height()):
            image = image.scaled(SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return _save(image, png)
    except Exception:
        return False


def _run(command, timeout):
    """Run a converter. Its whole process tree is stopped if it takes too long."""
    windows = sys.platform == "win32"
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=not windows)
    try:
        return process.wait(timeout) == 0
    except subprocess.TimeoutExpired:
        if windows:  # soffice.exe only starts the program that does the work
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        return False


def make_office(path, png, program):  # runs in a worker process
    """Save the first page of an office document, converted by LibreOffice. False on failure."""
    try:
        if os.path.exists(png):
            return True
        if not _usable(path, OFFICE_LIMIT):
            return False
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            converted = office_pdf(path, folder, program)
            return bool(converted) and _page_picture(converted, png)
    except Exception:
        return False


def office_pdf(path, folder, program):
    """The PDF LibreOffice makes of a document in this empty folder, or None."""
    # its own profile: a LibreOffice that is already open would swallow the request
    profile = (Path(folder) / "profile").as_uri()
    source = Path(folder) / ("source" + Path(path).suffix.lower())
    shutil.copyfile(path, source)  # no lock file next to the original
    converted = Path(folder) / "source.pdf"
    if _run([program, f"-env:UserInstallation={profile}", "--headless", "--norestore",
             "--convert-to", "pdf", "--outdir", str(folder), str(source)], OFFICE_TIMEOUT) and converted.is_file():
        return str(converted)


# --- projects ---------------------------------------------------------------
LANGUAGES = {suffix: name for name, suffixes in {
    "Python": "py pyw ipynb", "JavaScript": "js mjs cjs jsx", "TypeScript": "ts tsx", "Java": "java",
    "Kotlin": "kt", "C": "c h", "C++": "cpp hpp cc", "C#": "cs", "Go": "go", "Rust": "rs", "Ruby": "rb",
    "PHP": "php", "Swift": "swift", "Scala": "scala", "Lua": "lua", "R": "r", "SQL": "sql",
    "Shell": "sh bash zsh", "PowerShell": "ps1", "Batch": "bat cmd", "VBScript": "vbs", "HTML": "html htm",
    "CSS": "css scss less", "Vue": "vue", "Svelte": "svelte",
}.items() for suffix in ("." + x for x in suffixes.split())}
FORMATS = {".txt": tr("Texte"), ".md": "Markdown", ".markdown": "Markdown", ".rst": "reStructuredText", ".tex": "LaTeX",
           ".log": tr("Journal"), ".json": "JSON", ".jsonc": "JSON", ".xml": "XML", ".yaml": "YAML", ".yml": "YAML",
           ".toml": "TOML", ".ini": "Configuration", ".cfg": "Configuration", ".conf": "Configuration"}
READ_BYTES, LISTED = 64 * 1024, 1000


def language_of(suffix):
    """The language or format of a code or configuration file, from its extension."""
    suffix = suffix.lower()
    return LANGUAGES.get(suffix) or FORMATS.get(suffix) or tr("Code ou texte")


def _head(path):
    """The start of a small project file, "" if it can't or must not be read."""
    if os.path.islink(path) or not _usable(path):
        return ""
    try:
        with open(path, "rb") as file:
            return file.read(READ_BYTES).decode("utf-8-sig", "replace")
    except OSError:
        return ""


def _framework(text, known):
    """The first known dependency named in a manifest."""
    for package, name in known:
        if re.search(rf"(?<![\w-]){re.escape(package)}(?![\w-])", text, re.I):
            return name


def _excerpt(text):
    """The first paragraph of a README, without headings, badges and markup."""
    text = re.sub(r"<!--.*?-->|```.*?(```|$)", "", text, flags=re.S)
    kept = []
    for line in text.splitlines():
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)  # pictures and badges
        line = re.sub(r"\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", line)
        line = re.sub(r"<[^>]*>|[*`]|__", "", line).strip().lstrip(">-+ ").strip()
        if not line or line.startswith(("#", "|", "[", "..")) or not re.search(r"\w", line):
            if kept:
                break
            continue
        kept.append(line)
    return " ".join(kept)[:240]


def project_info(path):  # runs in a worker process
    """{"language", "framework", "readme"} of a project folder; "" for what is not found."""
    result = {"language": "", "framework": "", "readme": ""}
    files, folders = {}, []
    try:
        with os.scandir(path) as listing:
            for n, entry in enumerate(listing):
                if n >= LISTED:
                    break
                if entry.is_file(follow_symlinks=False):
                    files[entry.name.casefold()] = entry.path
                elif entry.is_dir(follow_symlinks=False):
                    folders.append(entry)
    except OSError:
        return result
    readme = next((files[n] for n in ("readme.md", "readme.rst", "readme.txt", "readme") if n in files), None)
    if readme:
        result["readme"] = _excerpt(_head(readme))

    def manifests(*names):
        return "\n".join(_head(files[n]) for n in names if n in files)

    def found(language, framework=None):
        result.update(language=language, framework=framework or "")
        return result

    if "cargo.toml" in files:
        return found("Rust", _framework(manifests("cargo.toml"), (
            ("tauri", "Tauri"), ("bevy", "Bevy"), ("axum", "Axum"), ("actix-web", "Actix"), ("rocket", "Rocket"))))
    if "go.mod" in files:
        return found("Go", _framework(manifests("go.mod"), (
            ("github.com/gin-gonic/gin", "Gin"), ("github.com/labstack/echo", "Echo"), ("github.com/gofiber/fiber", "Fiber"))))
    if "pubspec.yaml" in files:
        return found("Dart", _framework(manifests("pubspec.yaml"), (("flutter", "Flutter"),)))
    if any(n in files for n in ("pyproject.toml", "requirements.txt", "setup.py", "pipfile")):
        return found("Python", _framework(manifests("pyproject.toml", "requirements.txt", "setup.py", "pipfile"), (
            ("django", "Django"), ("fastapi", "FastAPI"), ("flask", "Flask"), ("streamlit", "Streamlit"),
            ("pyside6", "Qt (PySide)"), ("pyqt6", "Qt (PyQt)"), ("pyqt5", "Qt (PyQt)"))))
    if "package.json" in files:
        try:
            package = json.loads(_head(files["package.json"]))
            used = {name for part in ("dependencies", "devDependencies") for name in package.get(part, {})}
        except (ValueError, TypeError, AttributeError, RecursionError):
            used = set()
        framework = next((name for dependency, name in (
            ("next", "Next.js"), ("nuxt", "Nuxt"), ("@angular/core", "Angular"), ("svelte", "Svelte"), ("vue", "Vue"),
            ("react-native", "React Native"), ("react", "React"), ("electron", "Electron"), ("express", "Express"))
            if dependency in used), None)
        return found("TypeScript" if "typescript" in used or "tsconfig.json" in files else "JavaScript", framework)
    if "composer.json" in files:
        return found("PHP", _framework(manifests("composer.json"), (("laravel/framework", "Laravel"), ("symfony/framework-bundle", "Symfony"))))
    if "gemfile" in files:
        return found("Ruby", _framework(manifests("gemfile"), (("rails", "Rails"),)))
    if any(n.endswith((".sln", ".csproj")) for n in files):
        return found("C#", ".NET")
    if any(n in files for n in ("pom.xml", "build.gradle", "build.gradle.kts")):
        text = manifests("pom.xml", "build.gradle", "build.gradle.kts")
        return found("Kotlin" if "kotlin" in text.lower() else "Java", "Spring" if "springframework" in text else None)

    # no manifest: the most common language at the top and one folder down
    names = list(files)
    for folder in folders[:20]:
        if folder.name.startswith(".") or folder.name.casefold() in IGNORED_FOLDERS:
            continue
        try:
            with os.scandir(folder.path) as listing:
                names += [entry.name for n, entry in zip(range(LISTED), listing)]
        except OSError:
            pass
    counts = Counter(LANGUAGES[s] for s in (os.path.splitext(n)[1].lower() for n in names) if s in LANGUAGES)
    result["language"] = counts.most_common(1)[0][0] if counts else ""
    return result


# --- drawing ------------------------------------------------------------------
# language or format: its picture in assets/languages (from Devicon, see the LICENSE there)
LOGOS = {name: name.lower() for name in (
    "Python", "JavaScript", "TypeScript", "Java", "Kotlin", "C", "Go", "Rust", "Ruby", "PHP", "Swift", "Scala",
    "Lua", "R", "PowerShell", "Svelte", "Markdown", "LaTeX", "JSON", "XML", "YAML")}
LOGOS.update({"C++": "cplusplus", "C#": "csharp", "Shell": "bash", "HTML": "html5", "CSS": "css3", "Vue": "vuejs"})
# other common types, by extension: assets/filetypes (from Material Icon Theme, see the LICENSE there)
TYPE_PICTURES = {"." + suffix: name for name, suffixes in {
    "word": "doc docx docm odt rtf", "table": "xls xlsx xlsm ods csv tsv", "powerpoint": "ppt pptx pptm pps ppsx odp",
    "pdf": "pdf", "zip": "zip 7z rar tar gz tgz bz2 xz", "image": "png jpg jpeg gif bmp webp tif tiff svg heic avif",
    "video": "mp4 m4v mov avi mkv webm wmv mpg mpeg", "audio": "mp3 wav m4a aac flac ogg opus wma aiff mid midi",
    "document": "txt log", "database": "sql", "console": "bat cmd",
}.items() for suffix in suffixes.split()}


@lru_cache(maxsize=None)
def load_picture(file):
    """A picture shipped with the app, or None if it can't be used."""
    renderer = QSvgRenderer(resource_path(f"assets/{file}.svg"))
    if renderer.isValid():
        renderer.setAspectRatioMode(Qt.KeepAspectRatio)
        return renderer


def picture_for(path):
    """The logo of a language, else the picture of a file type, else None (a drawn symbol)."""
    suffix = path.suffix.lower()
    name = LOGOS.get(language_of(suffix))
    if name:
        return load_picture(f"languages/{name}")
    name = TYPE_PICTURES.get(suffix)
    return load_picture(f"filetypes/{name}") if name else None


def _logo(painter, renderer, box, colors):
    if QColor(colors["field"]).lightness() < 128:  # some logos are black
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("white"))
        pad = box.width() * .08
        painter.drawRoundedRect(box.adjusted(-pad, -pad, pad, pad), pad, pad)
        painter.restore()
    renderer.render(painter, box)


COLORS = {PDF: "#c0392b", "document": "#2b6cb0", "presentation": "#d97706", "spreadsheet": "#1e8449", "image": "#8e44ad",
          "code": "#475569", "archive": "#92602a", "video": "#be185d", "audio": "#0f766e", "other": "#6b7280"}


def _icon(painter, kind, box):
    """A simple drawn symbol, in a square box."""
    x, y, w = box.x(), box.y(), box.width()

    def at(a, b):
        return QPointF(x + a * w, y + b * w)

    def rect(a, b, c, d):
        return QRectF(at(a, b), at(c, d))

    def line(*points):
        for start, end in zip(points, points[1:]):
            painter.drawLine(at(*start), at(*end))

    if kind == "spreadsheet":
        painter.drawRect(rect(.08, .15, .92, .85))
        for height in (.38, .62):
            line((.08, height), (.92, height))
        line((.38, .15), (.38, .85))
    elif kind == "presentation":
        painter.drawRect(rect(.08, .15, .92, .68))
        line((.5, .68), (.5, .8))
        line((.3, .9), (.5, .8), (.7, .9))
    elif kind == "image":
        painter.drawRect(rect(.08, .15, .92, .85))
        line((.14, .78), (.4, .48), (.56, .66), (.68, .54), (.86, .78))
        painter.drawEllipse(rect(.62, .25, .76, .39))
    elif kind == "archive":
        painter.drawRect(rect(.18, .08, .82, .92))
        for n in range(6):
            left = .42 if n % 2 else .5
            line((left, .16 + n * .09), (left + .08, .16 + n * .09))
        painter.drawRect(rect(.42, .68, .58, .82))
    elif kind == "video":
        painter.drawRoundedRect(rect(.08, .2, .92, .8), w * .08, w * .08)
        path = QPainterPath(at(.4, .35))
        path.lineTo(at(.66, .5))
        path.lineTo(at(.4, .65))
        path.closeSubpath()
        painter.fillPath(path, painter.pen().color())
    elif kind == "audio":
        for n, height in enumerate((.14, .3, .42, .22, .34, .12)):
            line((.14 + n * .145, .5 - height), (.14 + n * .145, .5 + height))
    elif kind == "code":
        line((.3, .28), (.08, .5), (.3, .72))
        line((.7, .28), (.92, .5), (.7, .72))
        line((.58, .18), (.42, .82))
    elif kind == PROJECT:
        line((.08, .24), (.4, .24), (.5, .36), (.92, .36), (.92, .82), (.08, .82), (.08, .24))
    else:  # a page with a folded corner
        line((.2, .08), (.62, .08), (.8, .28), (.8, .92), (.2, .92), (.2, .08))
        line((.62, .08), (.62, .28), (.8, .28))
        if kind == "other":
            large = QFont(painter.font())
            large.setPixelSize(max(9, int(w * .4)))
            painter.setFont(large)
            painter.drawText(rect(.2, .3, .8, .9), Qt.AlignCenter, "?")
        else:
            for height in (.45, .6, .75):
                line((.32, height), (.68, height))


def _lines(painter, text, box, count):
    """Wrapped text on at most `count` lines, the last one elided. Returns the height used."""
    metrics, words, shown = painter.fontMetrics(), text.split(), 0
    while words and shown < count and (shown + 1) * metrics.lineSpacing() <= box.height():
        line = words.pop(0)
        while words and shown < count - 1 and metrics.horizontalAdvance(f"{line} {words[0]}") <= box.width():
            line += " " + words.pop(0)
        if shown == count - 1:
            line = " ".join([line, *words])
        painter.drawText(QRect(box.x(), box.y() + shown * metrics.lineSpacing(), box.width(), metrics.lineSpacing()),
                         Qt.AlignHCenter | Qt.AlignVCenter, metrics.elidedText(line, Qt.ElideRight, box.width()))
        shown += 1
    return shown * metrics.lineSpacing()


def draw(painter, box, doc, colors, info=None, note=""):
    """The card of an entry without a picture. info comes from project_info; note says
    why there is no preview."""
    painter.save()
    painter.fillRect(box, QColor(colors["field"]))
    kind = doc["kind"]
    project = kind == PROJECT
    accent = QColor(colors["accent"] if project else COLORS.get(kind, COLORS["other"]))
    painter.fillRect(QRect(box.x(), box.y(), box.width(), 5), accent)
    margin = max(5, box.width() // 18)
    # the bottom of a cover from another folder holds the name of that folder
    below = painter.fontMetrics().height() + 4 if doc.get("source") else 0
    inside = box.adjusted(margin, margin + 8, -margin, -margin - below)
    side = box.width() * (2 if project else 4) // (10 if project else 9)
    symbol = QRectF(box.center().x() - side / 2, inside.y() + (0 if project else box.height() * .06), side, side)
    pen = painter.pen()
    dark = QColor(colors["field"]).lightness() < 128
    pen.setColor(accent.lighter(170) if dark else accent)
    pen.setWidthF(max(1.5, side / 22))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    picture = None if project else picture_for(doc["path"])
    if picture:
        _logo(painter, picture, symbol, colors)
    else:
        _icon(painter, kind, symbol)

    def font(size, bold=False):
        chosen = QFont(painter.font())
        chosen.setPixelSize(max(9, size))
        chosen.setBold(bold)
        painter.setFont(chosen)

    y = int(symbol.bottom()) + margin

    def write(text, size, count, bold=False, color=None):
        nonlocal y
        if not text:
            return
        font(size, bold)
        painter.setPen(QColor(color or colors["text"]))
        y += _lines(painter, text, QRect(inside.x(), y, inside.width(), inside.bottom() - y), count) + 3

    if project:
        write(doc["path"].name, box.width() // 11, 2, True)
        info = info or {}
        write(" · ".join(x for x in (info.get("language"), info.get("framework")) if x) or tr("Projet"),
              box.width() // 14, 2, color=colors["accent"])
        write(info.get("readme"), box.width() // 15, 5)
    else:
        tag = doc["path"].suffix[1:].upper() or "?"
        font(box.width() // 10, True)
        metrics = QFontMetrics(painter.font())
        tag = metrics.elidedText(tag, Qt.ElideRight, inside.width() - 12)
        chip = QRect(0, y, metrics.horizontalAdvance(tag) + 12, metrics.height() + 4)
        chip.moveLeft(box.center().x() - chip.width() // 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(chip, 4, 4)
        painter.setPen(QColor("white"))
        painter.drawText(chip, Qt.AlignCenter, tag)
        y = chip.bottom() + margin
        write(language_of(doc["path"].suffix) if kind == "code" else KINDS[kind][0], box.width() // 13, 2)
        write(note, box.width() // 15, 3)
    painter.restore()
