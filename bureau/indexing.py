"""PDF indexing, OCR, highlighting, and worker-process functions."""
# Path from repository root: bureau/indexing.py
import hashlib
import html
import os
import re
import sqlite3
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from ._qt import QBuffer, QByteArray, QColor, QImage, QImageReader, QIODevice, QPainter, QSize, Qt
from .paths import ligatures, norm
from .constants import SIZE
from .filetypes import KINDS, key_files
import pymupdf
from .i18n import tr

pymupdf.TOOLS.mupdf_display_errors(False)
getattr(pymupdf.TOOLS, "mupdf_display_warnings", lambda *_: None)(False)

OCR_READY = tr("Tesseract trouvé.")
OCR_LANGUAGE = "fra+eng"
# Images whose visible text is recognised, and the largest ones that are read
IMAGES = frozenset((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"))
IMAGE_BYTES, IMAGE_PIXELS, IMAGE_SIDE = 20 * 1024 ** 2, 40_000_000, 4000
SMALL_SIDE = 1500  # screenshots below this are enlarged: their letters are too small to be recognised

def tesseract_status():
    try:
        data = pymupdf.get_tessdata()
    except Exception:
        data = None
    if not data or not os.path.isdir(data):
        return tr("Tesseract introuvable.")
    missing = [l for l in ("fra", "eng") if not (Path(data) / f"{l}.traineddata").exists()]
    return tr("Tesseract trouvé, mais langue absente : {0}").format(', '.join(missing)) if missing else OCR_READY

def font_trouble():
    """True if MuPDF reported a font problem since the last call."""
    return "font" in pymupdf.TOOLS.mupdf_warnings().lower()

def work(path, png, want_text):  # runs in a worker process
    pages = []
    font_trouble()
    try:
        with pymupdf.open(path) as pdf:
            if png and not Path(png).exists():
                zoom = SIZE.width() / pdf[0].rect.width
                pdf[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(png + ".tmp.png")
                os.replace(png + ".tmp.png", png)
            for page in pdf if want_text else []:
                text = page.get_text()
                if not text.strip() and page.get_images():
                    try:  # OCR works only if Tesseract is installed
                        text = page.get_text(textpage=page.get_textpage_ocr(language=OCR_LANGUAGE, full=True))
                    except Exception:
                        pass
                pages.append(ligatures(text))
    except Exception:
        return False
    return font_trouble()

# Besides PDFs: files whose text can be read without other programs
PLAIN = frozenset("." + x for x in KINDS["code"][1].split() + ["csv", "tsv"])
PACKED = {  # zipped formats: which parts hold the text
    **dict.fromkeys((".docx", ".docm"), r"word/(document|footnotes|header\d*)\.xml"),
    **dict.fromkeys((".pptx", ".pptm", ".ppsx"), r"ppt/(slides|notesSlides)/\w+\.xml"),
    **dict.fromkeys((".xlsx", ".xlsm"), r"xl/(sharedStrings|worksheets/sheet\d+)\.xml"),
    **dict.fromkeys((".odt", ".odp", ".ods"), r"content\.xml"),
    ".epub": r".*\.x?html?",
}
READ_LIMIT, TEXT_LIMIT = 20 * 1024 ** 2, 400_000  # bytes of a file read, characters of it kept
SPREADSHEETS = frozenset((".xlsx", ".xlsm"))
EXTRACTED = frozenset((*PACKED, ".rtf"))  # their text is taken out of the file, not read as it is


def has_text(path):
    suffix = Path(path).suffix.lower()
    return suffix in PLAIN or suffix in EXTRACTED


def searchable(path, kind, home, programmer):
    """True if a workspace looks inside this entry. home: the workspace of the whole user
    folder; programmer: the Programmer workspace."""
    if kind == "pdf":
        return True
    if kind == "project":
        return programmer
    if kind == "image":
        return Path(path).suffix.lower() in IMAGES
    return (home or programmer) and has_text(path)


def cell_text(archive):
    """The values of an Excel workbook, one row per line, in the order of the sheets. Dates are
    the numbers the file holds."""
    def parts(element, name):
        return (x for x in element.iter() if x.tag.rpartition("}")[2] == name)

    def stream(item):
        with archive.open(item) as source:
            for _, element in ElementTree.iterparse(source):
                yield element.tag.rpartition("}")[2], element

    items = {x.filename: x for x in archive.infolist() if x.file_size <= READ_LIMIT}
    shared, lines, size = [], [], 0
    if "xl/sharedStrings.xml" in items:
        for tag, element in stream(items["xl/sharedStrings.xml"]):
            if tag == "si":  # its phonetic guide (rPh) is not part of the text
                runs = [x for x in element if x.tag.rpartition("}")[2] != "rPh"]
                shared.append("".join(t.text or "" for run in runs for t in parts(run, "t")))
                element.clear()
    sheets = sorted((int(found[1]), name) for name in items
                    if (found := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", name)))
    for _, name in sheets:
        for tag, row in stream(items[name]):
            if tag != "row":
                continue
            values = []
            for cell in parts(row, "c"):
                if cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in parts(cell, "t"))
                else:
                    value = next((v.text or "" for v in parts(cell, "v")), "")
                    if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                if value:
                    values.append(value)
            row.clear()
            if values:
                lines.append("\t".join(values))
                size += len(lines[-1])
            if size >= TEXT_LIMIT:
                return "\n".join(lines)
    return "\n".join(lines or shared)


def rtf_text(path):
    from . import richdoc  # richdoc imports this module
    if os.stat(path).st_size > richdoc.FILE_LIMIT:
        return ""
    model = richdoc.parse(".rtf", Path(path).read_bytes())
    return "\n".join("".join(slot.text for slot in p.slots if slot.kind == "text") for p in model.paragraphs)


def file_text(path):
    """The text of a plain, zipped or RTF file, "" if it is binary or unreadable."""
    suffix = Path(path).suffix.lower()
    try:
        if suffix == ".rtf":
            return rtf_text(path)[:TEXT_LIMIT]
        if suffix in SPREADSHEETS:
            with zipfile.ZipFile(path) as archive:
                return cell_text(archive)[:TEXT_LIMIT]
        if suffix in PACKED:
            parts, size = [], 0
            with zipfile.ZipFile(path) as archive:
                for item in archive.infolist():
                    if re.fullmatch(PACKED[suffix], item.filename) and size < TEXT_LIMIT:
                        if item.file_size > READ_LIMIT:
                            continue
                        xml = archive.read(item).decode("utf-8", "replace")
                        xml = re.sub(r"</(w:p|a:p|text:p|text:h|si|p|div)>", "\n", xml)
                        parts.append(html.unescape(re.sub(r"<[^>]*>", "", xml)))
                        size += len(parts[-1])
            return "\n".join(parts)[:TEXT_LIMIT]
        with open(path, "rb") as file:
            data = file.read(TEXT_LIMIT)
        return decode_text(data, TEXT_LIMIT)
    except Exception:
        return ""


def decode_text(data, limit):
    """The text of the first `limit` bytes of a plain file, "" if it is binary."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    if b"\0" in data[:4096]:
        return ""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:  # an older Windows file, or a character cut by the limit
        cut = len(data) == limit and error.start > len(data) - 4
        return data.decode("utf-8-sig" if cut else "cp1252", "replace")


def file_digest(path):
    """What the index remembers of a file's content. Raises OSError."""
    info = os.stat(path)
    if info.st_size > READ_LIMIT and Path(path).suffix.lower() != ".pdf":
        with open(path, "rb") as file:  # too big to fingerprint, but it must open
            file.read(1)
        return f"big-{info.st_size}-{info.st_mtime_ns}"
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def damaged(path):
    """True for a zipped format that is not a readable archive (damaged or encrypted)."""
    return Path(path).suffix.lower() in PACKED and not zipfile.is_zipfile(path)


def text_job(path, old_hash, hash_only):
    try:
        digest = file_digest(path)
    except OSError:
        return None, None, False
    if hash_only or digest == old_hash:
        return digest, "same", False
    if damaged(path):
        return digest, None, False
    text = ligatures(file_text(path))
    return digest, [text] if text.strip() else [], False


def load_image(path):
    """The image as it is displayed, on white, at a size fit for recognition. Raises ValueError
    if it can't be read or is too large. The file is only read."""
    if os.stat(path).st_size > IMAGE_BYTES:
        raise ValueError("image file too large")
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)  # photos taken sideways
    size = reader.size()
    if size.isValid():
        if size.width() * size.height() > IMAGE_PIXELS:
            raise ValueError("image too large")
        if max(size.width(), size.height()) > IMAGE_SIDE:
            reader.setScaledSize(size.scaled(IMAGE_SIDE, IMAGE_SIDE, Qt.KeepAspectRatio))
    source = reader.read()
    if source.isNull():
        raise ValueError(reader.errorString())
    image = QImage(source.size(), QImage.Format_RGB32)  # transparent parts would read as black
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.drawImage(0, 0, source)
    painter.end()
    side = max(image.width(), image.height())
    if side < SMALL_SIDE:
        image = image.scaled(QSize(image.width() * 2, image.height() * 2), Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation)
    return image


def recognise(image):
    """[[x0, y0, x1, y1, word, line]] read by Tesseract, the positions as fractions of the image."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    pixmap = pymupdf.Pixmap(bytes(data))
    pixmap.set_dpi(300, 300)
    with pymupdf.open("pdf", pixmap.pdfocr_tobytes(language=OCR_LANGUAGE)) as pdf:
        page = pdf[0]
        width, height = page.rect.width, page.rect.height
        return [[round(x0 / width, 4), round(y0 / height, 4), round(x1 / width, 4), round(y1 / height, 4),
                 word, f"{block}.{line}"] for x0, y0, x1, y1, word, block, line, _ in page.get_text("words")]


class Recognised(list):
    """What an image gives the index: its text as one page, none if it shows no text, and
    where each word is."""
    def __init__(self, words):
        lines = {}
        for *_, word, line in words:
            lines.setdefault(line, []).append(word)
        text = ligatures("\n".join(" ".join(x) for x in lines.values()))
        super().__init__([text] if text.strip() else [])
        self.words = words


def image_job(path, old_hash, hash_only):
    try:
        digest = file_digest(path)
    except OSError:
        return None, None, False
    if hash_only or digest == old_hash:
        return digest, "same", False
    try:
        return digest, Recognised(recognise(load_image(path))), False
    except Exception:  # damaged, too large, or Tesseract failed on it
        return digest, None, False


def matching_regions(words, needles):
    """[(x0, y0, x1, y1)] of the recognised words that a search matches."""
    tokens, owner = [], []
    for n, word in enumerate(words):
        for token in norm(word[4]).split():
            tokens.append(token)
            owner.append(n)
    return [tuple(words[n][:4]) for n in sorted({owner[t] for t in needle_spans(tokens, needles)})]


def project_text(folder):
    return ligatures("\n\n".join(f"{path.name}\n{file_text(path)}" for path in key_files(folder))[:TEXT_LIMIT])


def text_digest(text):
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def project_job(folder, old_hash, hash_only):
    """A project is searched through its README and manifests."""
    try:
        os.scandir(folder).close()  # an unreadable folder is not an empty project
    except OSError:
        return None, None, False
    text = project_text(folder)
    digest = text_digest(text)
    if hash_only or digest == old_hash:
        return digest, "same", False
    return digest, [text] if text.strip() else [], False


def index_job(path, database, name, old_hash, hash_only=False, ocr=True):
    """Worker: (hash, "same" | pages | None if unreadable). OCR is saved page by page."""
    if os.path.isdir(path):
        return project_job(path, old_hash, hash_only)
    if Path(path).suffix.lower() in IMAGES:
        return image_job(path, old_hash, hash_only)
    if Path(path).suffix.lower() != ".pdf":
        return text_job(path, old_hash, hash_only)
    try:
        data = Path(path).read_bytes()
    except OSError:  # locked or being copied: try again later
        return None, None, False
    digest = hashlib.sha1(data).hexdigest()
    font_trouble()
    try:
        if hash_only or digest == old_hash:
            return digest, "same", False
        db = sqlite3.connect(database, timeout=30)
        done = dict(db.execute("SELECT page, body FROM ocr WHERE name=? AND hash=?", (name, digest)))
        pages = []
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            for n, page in enumerate(pdf):
                text = done.get(n) or page.get_text()
                if ocr and not text.strip() and page.get_images():
                    try:  # needs Tesseract
                        text = page.get_text(textpage=page.get_textpage_ocr(language=OCR_LANGUAGE, full=True))
                        with db:
                            db.execute("INSERT INTO ocr VALUES (?,?,?,?)", (name, digest, n, text))
                    except Exception:
                        pass
                pages.append(ligatures(text))
        db.close()
        return digest, pages, font_trouble()
    except Exception:
        return digest, None, font_trouble()

def needle_spans(tokens, needles):
    """Positions of the tokens matched by any (words, exact) search."""
    hit = set()
    for words, exact in needles:
        size = len(words)
        for n in range(len(tokens) - size + 1):
            part = tokens[n:n + size]
            if exact:
                found = part == words
            elif size == 1:
                found = part[0] == words[0] or (len(words[0]) > 2 and part[0].startswith(words[0]))
            else:
                found = all(a.rstrip("sx") == b.rstrip("sx") for a, b in zip(part[:-1], words[:-1])) \
                    and part[-1].startswith(words[-1].rstrip("sx"))
            if found:
                hit.update(range(n, n + size))
    return hit

def find_occurrences(path, needles, scanned=(), ocr=True):
    """Worker: (highlighted copy or None, occurrences). One occurrence per matching line:
    {"page", "x", "y" (as displayed, in points), "text", "rects"}. Pages listed in
    `scanned` have no text layer and are read again with OCR to locate the words."""
    occurrences = []
    try:
        with pymupdf.open(path) as pdf:
            for number, page in enumerate(pdf):
                words = page.get_text("words")
                if not words and ocr and number in scanned:
                    try:  # needs Tesseract
                        words = page.get_text("words", textpage=page.get_textpage_ocr(language=OCR_LANGUAGE, full=True))
                    except Exception:
                        pass
                tokens, owner = [], []
                for n, word in enumerate(words):
                    for token in norm(word[4]).split():
                        tokens.append(token)
                        owner.append(n)
                lines = {}
                for n in sorted({owner[t] for t in needle_spans(tokens, needles)}):
                    lines.setdefault(tuple(words[n][5:7]), []).append(words[n][:4])
                for line, rects in lines.items():
                    shown = pymupdf.Rect(rects[0]) * page.rotation_matrix
                    occurrences.append({"page": number, "x": shown.x0, "y": shown.y0, "rects": rects,
                                        "text": " ".join(w[4] for w in words if tuple(w[5:7]) == line)})
                    for rect in rects:
                        page.draw_rect(rect, color=None, fill=(1, 0.9, 0), fill_opacity=0.4)
            return (pdf.tobytes() if occurrences else None), occurrences
    except Exception:
        return None, []