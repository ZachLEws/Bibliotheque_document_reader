"""Planner notes and time slots, week copying and the printable schedule.

Kept beside the planner ({monday: {day: [keys]}}), whose format does not change:
{monday: {"notes": {day: text}, "times": {day: {key: label}}}}
"""
# Path from repository root: bureau/agenda.py
import html
import re
from datetime import date, timedelta

from PySide6.QtCore import QDate, QMarginsF
from PySide6.QtGui import QPageLayout, QTextDocument
from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QPushButton, QSpinBox)

from .constants import DAYS
from .i18n import tr


def time_order(label):
    """Clock times first, then period names, then entries without a time."""
    found = re.match(r"\s*(\d{1,2})\s*[:hH]\s*(\d\d)?", label)
    if found:
        return 0, int(found[1]) * 60 + int(found[2] or 0), ""
    return (1, 0, label.lower()) if label else (2, 0, "")


def clean_agenda(data):
    """Validate the agenda part of a backup. Raises on a wrong shape."""
    return {str(monday): {
        "notes": {str(d): str(t) for d, t in week.get("notes", {}).items()},
        "times": {str(d): {str(k): str(v) for k, v in slots.items()} for d, slots in week.get("times", {}).items()},
    } for monday, week in data.items()}


def merge_week(old, new):
    """Notes are appended; a time already set is kept."""
    notes, times = dict(old.get("notes", {})), dict(old.get("times", {}))
    for day, text in new.get("notes", {}).items():
        if text and text not in notes.get(day, ""):
            notes[day] = f"{notes[day]}\n{text}" if notes.get(day) else text
    for day, slots in new.get("times", {}).items():
        times[day] = {**slots, **times.get(day, {})}
    return {"notes": notes, "times": times}


def copy_week(planner, agenda, source, target, shift=0, merge=True):
    """Return (planner, agenda, number of days that fell outside Monday to Friday)."""
    def shifted(part):
        return {str(int(d) + shift): v for d, v in part.items() if v and 0 <= int(d) + shift < len(DAYS)}

    docs, extra = planner.get(source, {}), agenda.get(source, {})
    used = {d for part in (docs, extra.get("notes", {})) for d, v in part.items() if v}
    dropped = sum(not 0 <= int(d) + shift < len(DAYS) for d in used)
    new_docs = shifted(docs)
    new_extra = {name: shifted(extra.get(name, {})) for name in ("notes", "times")}
    if merge:
        old = planner.get(target, {})
        new_docs = {d: list(dict.fromkeys(old.get(d, []) + new_docs.get(d, []))) for d in {*old, *new_docs}}
        new_extra = merge_week(agenda.get(target, {}), new_extra)
    return {**planner, target: new_docs}, {**agenda, target: new_extra}, dropped


def ask_copy(parent, monday):
    """(target monday, day shift, merge) or None."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Copier la semaine"))
    form = QFormLayout(dialog)
    following = monday + timedelta(7)
    target = QDateEdit(QDate(following.year, following.month, following.day), calendarPopup=True)
    quick = QHBoxLayout()
    for text, days in ((tr("Semaine suivante"), 7), (tr("Dans 52 semaines"), 364)):
        button = QPushButton(text, autoDefault=False)
        day = monday + timedelta(days)
        button.clicked.connect(lambda _, d=day: target.setDate(QDate(d.year, d.month, d.day)))
        quick.addWidget(button)
    mode = QComboBox()
    mode.addItem(tr("Fusionner avec la semaine cible"), True)
    mode.addItem(tr("Remplacer la semaine cible"), False)
    shift = QSpinBox(minimum=-4, maximum=4, suffix=tr(" jour(s)"))
    form.addRow(tr("Semaine du (date au choix)"), target)
    form.addRow(quick)
    form.addRow(tr("Contenu existant"), mode)
    form.addRow(tr("Décaler de"), shift)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.Accepted:
        return None
    chosen = date(*target.date().getDate())
    return chosen - timedelta(chosen.weekday()), shift.value(), mode.currentData()


def schedule_html(heading, days):
    """days: [(day title, note, [(time, document title)])]."""
    def text(value):
        return html.escape(value).replace("\n", "<br>")

    cells = []
    for _, note, entries in days:
        rows = "".join(f"<p>{'<b>' + text(t) + '</b><br>' if t else ''}{text(title)}</p>" for t, title in entries)
        cells.append((f"<p><i>{text(note)}</i></p><hr>" if note else "") + rows)
    return (f"<h2>{text(heading)}</h2><table width='100%' border='1' cellspacing='0' cellpadding='5'><tr>"
            + "".join(f"<th width='20%'>{text(title)}</th>" for title, *_ in days) + "</tr><tr>"
            + "".join(f"<td valign='top'>{cell}</td>" for cell in cells) + "</tr></table>")


def print_schedule(parent, content, orientation=QPageLayout.Landscape):
    printer = QPrinter(QPrinter.HighResolution)
    printer.setPageOrientation(orientation)
    printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Millimeter)
    document = QTextDocument()
    document.setHtml(content)
    preview = QPrintPreviewDialog(printer, parent)
    preview.resize(1000, 750)
    preview.paintRequested.connect(document.print_)
    preview.exec()
    preview.deleteLater()