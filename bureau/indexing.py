"""PDF indexing, OCR, highlighting, and worker-process functions."""
# Path from repository root: bureau/indexing.py
import hashlib
import os
import sqlite3
from pathlib import Path

from .paths import ligatures, norm
from .constants import SIZE
import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)
getattr(pymupdf.TOOLS, "mupdf_display_warnings", lambda *_: None)(False)

def tesseract_status():
    try:
        data = pymupdf.get_tessdata()
    except Exception:
        data = None
    if not data or not os.path.isdir(data):
        return "Tesseract introuvable."
    missing = [l for l in ("fra", "eng") if not (Path(data) / f"{l}.traineddata").exists()]
    return f"Tesseract trouvé, mais langue absente : {', '.join(missing)}" if missing else "Tesseract trouvé."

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
                        text = page.get_text(textpage=page.get_textpage_ocr(language="fra+eng", full=True))
                    except Exception:
                        pass
                pages.append(ligatures(text))
    except Exception:
        return False
    return font_trouble()

def index_job(path, database, name, old_hash, hash_only=False, ocr=True):
    """Worker: (hash, "same" | pages | None if unreadable). OCR is saved page by page."""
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
                        text = page.get_text(textpage=page.get_textpage_ocr(language="fra+eng", full=True))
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
                        words = page.get_text("words", textpage=page.get_textpage_ocr(language="fra+eng", full=True))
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