"""Bookmarked pages and excerpts (signets.json in the library folder) and their export."""
# Path from repository root: bureau/bookmarks.py
import json
import os

import pymupdf
from .i18n import tr

FILE_NAME = "signets.json"


class Bookmarks:
    def __init__(self, root):
        self.path = root / FILE_NAME

    def read(self):
        """{document key: [{"page": 0-based, "text": str, "note": str}]}. Raises if unreadable."""
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return {str(key): [{"page": int(m["page"]), "text": str(m.get("text", "")), "note": str(m.get("note", ""))}
                           for m in marks] for key, marks in data.items()}

    def get(self, key):
        return self.read().get(key, [])

    def put(self, key, marks):
        data = self.read()  # an unreadable file raises here, so it is never overwritten
        data[key] = sorted(marks, key=lambda m: m["page"])
        if not data[key]:
            del data[key]
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)


def markdown(title, entries):
    """entries: [{"page", "text", "note"}]."""
    lines = [f"# {title}", ""]
    for entry in entries:
        lines += [f"## Page {entry['page'] + 1}", ""]
        if entry["text"]:
            lines += ["> " + entry["text"].replace("\n", "\n> "), ""]
        if entry.get("note"):
            lines += [f"Note : {entry['note']}", ""]
    return "\n".join(lines)


def excerpt_pdf(data, entries, target):
    """A PDF of the pages concerned, with the excerpts highlighted and the notes attached."""
    with pymupdf.open(stream=data, filetype="pdf") as source, pymupdf.open() as out:
        for number in sorted({e["page"] for e in entries}):
            if not 0 <= number < len(source):
                continue
            out.insert_pdf(source, from_page=number, to_page=number)
            page = out[-1]
            notes = []
            for entry in (e for e in entries if e["page"] == number):
                areas = [pymupdf.Rect(r) for r in entry.get("rects", [])]
                if not areas and entry["text"]:
                    for line in entry["text"].splitlines():
                        areas += page.search_for(line.strip()) if line.strip() else []
                for area in areas:
                    page.draw_rect(area, color=None, fill=(1, 0.9, 0), fill_opacity=0.4)
                if entry.get("note"):
                    notes.append(entry["note"])
            if notes:
                page.add_text_annot((20, 20), "\n".join(notes))
        if not len(out):
            raise ValueError(tr("aucune page à exporter"))
        out.save(target)