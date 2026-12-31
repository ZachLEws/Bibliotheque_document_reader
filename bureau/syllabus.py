"""A list of documents as CSV, a Markdown table or a standalone HTML page."""
# Path from repository root: bureau/syllabus.py
import csv
import html
import io
import re
from pathlib import Path

import pymupdf

from .filetypes import is_pdf
from .pdfout import replacing
from .i18n import tr

FORMATS = {".csv": tr("CSV (*.csv)"), ".md": tr("Tableau Markdown (*.md)"), ".html": tr("Page HTML (*.html)")}


def page_count(path):
    """The number of pages of a PDF, or words saying why there is none."""
    if not is_pdf(path):
        return "n/d"  # only a PDF has pages the app can count
    try:
        with pymupdf.open(path) as pdf:
            return tr("protégé") if pdf.needs_pass else len(pdf)
    except Exception:
        return "illisible"


def cell(value):
    return ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)


def csv_text(columns, rows):
    """Semicolons, as French-language spreadsheets expect."""
    def safe(value):  # a spreadsheet would run a title or note that looks like a formula
        return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([name for _, name in columns])
    writer.writerows([safe(cell(row.get(key, ""))) for key, _ in columns] for row in rows)
    return out.getvalue()


def markdown_text(heading, columns, rows):
    def safe(value):
        value = re.sub(r"([\\|`*_\[\]])", r"\\\1", value.replace("&", "&amp;").replace("<", "&lt;"))
        return "<br>".join(value.splitlines())

    lines = [f"# {safe(' '.join(heading.split()))}", "",
             "| " + " | ".join(name for _, name in columns) + " |",
             "|" + " --- |" * len(columns)]
    lines += ["| " + " | ".join(safe(cell(row.get(key, ""))) for key, _ in columns) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def html_text(heading, columns, rows):
    def safe(value):
        return "<br>".join(html.escape(value).splitlines())

    head = "".join(f"<th scope=\"col\">{safe(name)}</th>" for _, name in columns)
    body = "\n".join("<tr>" + "".join(f"<td>{safe(cell(row.get(key, '')))}</td>" for key, _ in columns) + "</tr>"
                     for row in rows)
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(heading)}</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #1a1a1a; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #bbb; padding: 6px 10px; text-align: left; vertical-align: top; }}
th {{ background: #eee; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; }}
@media print {{ body {{ margin: 0; font-size: 10pt; }} }}
</style>
</head>
<body>
<h1>{safe(heading)}</h1>
<table>
<thead><tr>{head}</tr></thead>
<tbody>
{body}
</tbody>
</table>
</body>
</html>
"""


def write(target, heading, columns, rows):
    """columns: [(key, header)]; rows: [{key: text, number or list}]. The extension picks the format."""
    suffix = Path(target).suffix.lower()
    if suffix == ".csv":
        text, encoding = csv_text(columns, rows), "utf-8-sig"  # the mark lets Excel read accents
    elif suffix == ".md":
        text, encoding = markdown_text(heading, columns, rows), "utf-8"
    elif suffix in (".html", ".htm"):
        text, encoding = html_text(heading, columns, rows), "utf-8"
    else:
        raise ValueError(tr("Termine le nom par .csv, .md ou .html."))
    with replacing(target) as temp:
        Path(temp).write_bytes(text.encode(encoding))
