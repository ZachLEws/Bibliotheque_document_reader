"""PDF output without Qt: page filtering, header/footer stamps, merging with a
cover and table of contents, and safe writing of exported files. Sources are
only read."""
# Path from repository root: bureau/pdfout.py
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pymupdf

from .i18n import long_date as long_date_text, tr

PAPER = pymupdf.paper_size("letter")
STATUSES = {"draft": "BROUILLON", "corrected": tr("VERSION CORRIGÉE")}
TOC_TOP, TOC_LINE, SIDE = 120, 22, 54


def parse_pages(text):
    """A test of page numbers (from 1) for "1-3, 5, 8-". Empty keeps every page."""
    spans = []
    for part in filter(None, (p.strip() for p in re.split(r"[,;]", text))):
        found = re.fullmatch(r"(\d*)\s*(-?)\s*(\d*)", part)
        first, dash, last = found.groups() if found else ("", "", "")
        if not (first or last) or (not dash and last and first):
            raise ValueError(tr("pages non valides : « {0} »").format(part))
        first = int(first) if first else 1
        last = int(last) if last else (None if dash else first)
        if first < 1 or (last is not None and last < first):
            raise ValueError(tr("pages non valides : « {0} »").format(part))
        spans.append((first, last))
    return lambda n: not spans or any(a <= n and (b is None or n <= b) for a, b in spans)


def filter_print_pages(pages, corrected_pages, content):
    """pages: [(path, index)]. corrected_pages: {path: {page numbers from 1}}."""
    if content == "all":
        return pages
    if content == "answers":
        return [page for page in pages if page[1] + 1 in corrected_pages.get(str(page[0]), set())]
    return [page for page in pages if page[1] + 1 not in corrected_pages.get(str(page[0]), set())]


def same_copy(before, page):
    """True if `page` continues the copy of the document that `before` belongs to."""
    return page[0] == before[0] and page[1] > before[1]


def number_pages(pages):
    """(path, index, X, Y): the place of each page within its own copy of its document."""
    copies = []
    for page in pages:
        if not copies or not same_copy(copies[-1][-1], page):
            copies.append([])
        copies[-1].append(page)
    return [(*page, n, len(copy)) for copy in copies for n, page in enumerate(copy, 1)]


def stamped(options):
    return bool(options) and any(options.get(k) for k in ("label", "date", "numbers", "status"))


def long_date(day):
    return long_date_text(day)


def fit(font, text, size, width):
    if font.text_length(text, size) <= width:
        return text
    while text and font.text_length(text + "…", size) > width:
        text = text[:-1]
    return text + "…"


def stamp(page, options, number=None, total=None):
    """Write the header and footer in the page margins, over the open page. The
    caller decides whether the change is ever saved."""
    if not stamped(options):
        return
    font = pymupdf.Font("helv")
    if not page.is_wrapped:
        page.wrap_contents()
    page.insert_font(fontname="stamp", fontbuffer=font.buffer)
    width, height = page.rect.width, page.rect.height  # as displayed
    size = max(6, min(9, width / 60))
    margin = min(24, width / 20)
    half = width / 2 - margin - 4
    footer = tr("Page {0} / {1}").format(number, total) if options.get("numbers") and number else ""
    for text, right, bottom, color in (
            (options.get("label", ""), False, False, (0.25, 0.25, 0.25)),
            (STATUSES.get(options.get("status"), ""), True, False, (0.75, 0.1, 0.1)),
            (long_date(date.today()) if options.get("date") else "", False, True, (0.25, 0.25, 0.25)),
            (footer, True, True, (0.25, 0.25, 0.25))):
        if not text:
            continue
        text = fit(font, " ".join(text.split()), size, half)
        x = width - margin - font.text_length(text, size) if right else margin
        point = pymupdf.Point(x, height - margin / 2 if bottom else margin / 2 + size)
        page.insert_text(point * page.derotation_matrix, text, fontname="stamp", fontsize=size,
                         color=color, rotate=page.rotation)


def runs(indexes):
    """[0, 1, 2, 5] gives [(0, 2), (5, 5)]."""
    out = []
    for n in indexes:
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def write_line(page, font, text, x, y, size, width, center=False):
    text = fit(font, " ".join(text.split()), size, width)
    if center:
        x += (width - font.text_length(text, size)) / 2
    page.insert_text((x, y), text, fontname="stamp", fontsize=size)


def front_matter(out, entries, cover, toc):
    """Insert the cover and contents before the body. entries: [(title, body page from 0)].
    Returns the number of pages added."""
    width, height = PAPER
    per_page = int((height - TOC_TOP - SIDE) // TOC_LINE)
    contents = -(-len(entries) // per_page) if toc else 0
    added = bool(cover) + contents
    font = pymupdf.Font("helv")
    for n in range(added):
        out.new_page(pno=n, width=width, height=height).insert_font(fontname="stamp", fontbuffer=font.buffer)
    if cover:
        title, subtitle = cover
        write_line(out[0], font, title, SIDE, height * 0.4, 28, width - 2 * SIDE, center=True)
        if subtitle:
            write_line(out[0], font, subtitle, SIDE, height * 0.4 + 36, 15, width - 2 * SIDE, center=True)
    for n, (title, start) in enumerate(entries if toc else []):
        sheet, line = divmod(n, per_page)
        page = out[bool(cover) + sheet]
        y = TOC_TOP + line * TOC_LINE
        if not line:
            write_line(page, font, tr("Table des matières"), SIDE, 80, 20, width - 2 * SIDE)
        number = str(start + added + 1)
        write_line(page, font, title, SIDE, y, 12, width - 2 * SIDE - 60)
        page.insert_text((width - SIDE - font.text_length(number, 12), y), number, fontname="stamp", fontsize=12)
        page.insert_link({"kind": pymupdf.LINK_GOTO, "page": start + added,
                          "from": pymupdf.Rect(SIDE, y - 14, width - SIDE, y + 6)})
    return added


def merge(items, target, corrected_pages=None, content="all", pages="", cover=None, toc=False,
          stamps=None, step=None):
    """Write the PDFs of items [(path, title)] to target, in order. Returns
    (titles written, [(title, why it was left out)]). None if step(n) returned False.
    Raises ValueError if no page is left; target is then untouched."""
    keep = parse_pages(pages)
    entries, problems = [], []
    with pymupdf.open() as out:
        for n, (path, title) in enumerate(items):
            if step and step(n) is False:
                return None
            try:
                with pymupdf.open(path) as source:
                    if source.needs_pass:
                        problems.append((title, tr("protégé par mot de passe")))
                        continue
                    found = filter_print_pages([(path, i) for i in range(len(source))], corrected_pages or {}, content)
                    chosen = [i for _, i in found if keep(i + 1)]
                    if not chosen:
                        problems.append((title, tr("aucune page retenue")))
                        continue
                    start = len(out)
                    for first, last in runs(chosen):
                        out.insert_pdf(source, from_page=first, to_page=last)
                    entries.append((title, start))
            except Exception:
                problems.append((title, tr("PDF illisible")))
        if not entries:
            why = "\n".join(f"- {title} : {reason}" for title, reason in problems[:15])
            raise ValueError(tr("Aucune page à exporter.") + (f"\n{why}" if why else ""))
        added = front_matter(out, entries, cover, toc) if cover or toc else 0
        if stamped(stamps):
            for number, page in enumerate(out, 1):
                if not (cover and number == 1):
                    stamp(page, stamps, number, len(out))
        if added:
            out.set_toc([[1, title, start + added + 1] for title, start in entries])
        with replacing(target) as temp:
            out.save(temp)
    return [title for title, _ in entries], problems


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:  # one of them does not exist
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def target_problem(target, sources, library, home=False):
    """Why an export must not be written to target, or None. In the user-folder
    workspace (home), the "library" is everything the person owns."""
    target, library = Path(target).resolve(), Path(library).resolve()
    if any(same_file(target, source) for source in sources):
        return tr("Ce nom est celui d’un document : choisis-en un autre.")
    if target.parent == library or (not home and target.exists() and target.is_relative_to(library)):
        return tr("Choisis un dossier hors de la bibliothèque.")
    return None


@contextmanager
def replacing(target):
    """A temporary path beside target that replaces it only if the block succeeds."""
    handle, temp = tempfile.mkstemp(dir=Path(target).parent, suffix=".tmp")
    os.close(handle)
    try:
        yield temp
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
