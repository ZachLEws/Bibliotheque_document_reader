"""Document data helpers, delegates, and reusable layout widgets."""
# Path from repository root: bureau/models.py
import os
import json
import re

from .constants import DOC, HEADER, LEVEL, LEVELS
from .config import CFG, default_label, level_color, order, scheme, subject_color, title_lines
from .paths import norm
from .filetypes import PDF, PROJECT
from . import cards
from .agenda import clean_agenda

from ._qt import QColor, QFont, QLayout, QPainter, QPainterPath, QPen, QPoint, QRect, QSize, QStyle, QStyledItemDelegate, Qt

def read_backup(data):
    """The valid parts of a backup file. Raises ValueError if it isn't one."""
    def keys_list(value):
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise ValueError
        return value

    if not isinstance(data, dict) or "favs" not in data or "lists" not in data:
        raise ValueError
    result = {"favs": keys_list(data["favs"]), "lists": {n: keys_list(v) for n, v in data["lists"].items()}}
    if "copies" in data:
        result["copies"] = {n: {k: v for k, v in c.items() if type(v) is int and 1 <= v <= 99}
                            for n, c in data["copies"].items()}
    if "planner" in data:
        result["planner"] = {monday: {day: keys_list(v) for day, v in days.items()}
                             for monday, days in data["planner"].items()}
    if "agenda" in data:
        result["agenda"] = clean_agenda(data["agenda"])
    if "views" in data:
        result["views"] = {str(n): {"query": str(v.get("query", "")), **{
            part: keys_list(v.get(part, [])) for part in ("years", "cycles", "subjects", "marks", "status")},
            **({"smart": str(v["smart"])} if v.get("smart") else {})}
            for n, v in data["views"].items()}
    if type(data.get("students")) is int and 1 <= data["students"] <= 99:
        result["students"] = data["students"]
    return result

def dots_rect(item, box=None):
    bottom = box.bottom() if box else item.y() + 8 + int((item.width() - 20) * 1.3)
    return QRect(item.right() - 36, bottom - 30, 26, 26)

def dot_rect(box, n):
    """The n-th subject dot on a cover."""
    return QRect(box.x() + 6 + n * 13, box.y() + 6, 9, 9)

def cover_box(item, size):
    return QRect(item.x() + 10, item.y() + 8, size, int(size * 1.3))

def star_rect(item):
    return QRect(item.right() - 36, item.y() + 12, 26, 26)

class Delegate(QStyledItemDelegate):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def sizeHint(self, option, index):
        line = option.fontMetrics.lineSpacing()
        if index.data(HEADER):
            return QSize(self.window.view.viewport().width() - 24, int(line * 1.6) + 14)
        text = line * CFG["lines"] + 10 if CFG["titles"] else 0
        return QSize(self.window.size_px + 20, int(self.window.size_px * 1.3) + 20 + text)

    def extension_chip(self, painter, box, doc, colors):
        """Tells a converted document or a picture apart from a PDF."""
        shown = doc["path"].suffix[1:].upper()
        metrics = painter.fontMetrics()
        chip = QRect(0, box.y() + 4, metrics.horizontalAdvance(shown) + 8, metrics.height())
        chip.moveRight(box.right() - 4)
        painter.fillRect(chip, QColor(cards.COLORS.get(doc["kind"], cards.COLORS["other"])))
        painter.setPen(QColor("white"))
        painter.drawText(chip, Qt.AlignCenter, shown)

    def paint(self, painter, option, index):
        painter.save()
        doc = index.data(DOC)
        if doc is not None and self.window.cut \
                and os.path.normcase(os.path.abspath(self.window.docs[doc]["path"])) in self.window.cut:
            painter.setOpacity(0.4)  # cut, not pasted yet
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        r, level, colors = option.rect, index.data(HEADER), scheme(self.window.scheme_name)
        font = painter.font()
        is_dark = QColor(colors["window"]).lightness() < 128
        hairline = QColor("#363b45" if is_dark else "#dcdfe4")

        if option.state & QStyle.State_HasFocus:
            painter.setPen(QPen(QColor(colors["accent"]), 2, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(r.adjusted(2, 1, -2, -1), 5, 5)

        if level:
            # Clean typographic section header with a subtle bottom hairline
            font.setBold(CFG["bold"])
            font.setPointSize(max(10, font.pointSize() + 1))
            painter.setFont(font)
            opened = level in self.window.active
            painter.setPen(QColor(colors["accent" if opened else "text"]))  # blue while open
            arrow = "▾" if opened else "▸"
            text, color = index.data(), level_color(level)
            name = text.lstrip()
            x = r.x() + 10 + painter.fontMetrics().horizontalAdvance(text[:len(text) - len(name)])
            if color:
                painter.fillRect(QRect(x, r.y() + 10, 5, r.height() - 18), QColor(color))
                x += 12
            painter.drawText(r.adjusted(x - r.x(), 6, -10, -4), Qt.AlignVCenter, f"{arrow}  {name}")
            painter.setPen(hairline)
            painter.drawLine(r.x() + 10, r.bottom() - 2, r.right() - 10, r.bottom() - 2)
        else:
            selected = bool(option.state & QStyle.State_Selected)
            hover = bool(option.state & QStyle.State_MouseOver)

            # Subtle flat wash only when hovered or selected — no permanent card box
            if selected or hover:
                wash = QColor(colors["selection"] if selected else colors["hover"])
                wash.setAlpha(180 if selected else 110)
                painter.setPen(Qt.NoPen)
                painter.setBrush(wash)
                painter.drawRoundedRect(r.adjusted(4, 2, -4, -2), 5, 5)

            doc = self.window.docs[index.data(DOC)]
            pix = self.window.thumbnail(doc)
            box = cover_box(r, self.window.size_px)

            # Crisp cover frame with 3px corners
            clip_path = QPainterPath()
            clip_path.addRoundedRect(box, 3, 3)
            painter.save()
            painter.setClipPath(clip_path)
            if pix and not pix.isNull():
                painter.fillRect(box, QColor(colors["field"]))
                # pages start at the top; a wide picture sits in the middle
                top = 0 if doc["kind"] == PDF else (box.height() - pix.height()) // 2
                painter.drawPixmap(box.x() + (box.width() - pix.width()) // 2, box.y() + top, pix)
                if doc["kind"] != PDF:
                    self.extension_chip(painter, box, doc, colors)
            elif doc["kind"] == PDF and doc["png"] not in self.window.no_picture and doc["key"] not in self.window.offline:
                painter.fillRect(box, QColor(colors["field"]))  # being made
            else:
                info = self.window.project_cards.get(doc["png"]) if doc["kind"] == PROJECT else None
                cards.draw(painter, box, doc, colors, info, self.window.card_note(doc))
            if doc["source"]:  # which scanned folder it comes from
                metrics = painter.fontMetrics()
                shown = metrics.elidedText(doc["source"], Qt.ElideRight, box.width() - 16)
                chip = QRect(box.x() + 4, box.bottom() - metrics.height() - 4,
                             metrics.horizontalAdvance(shown) + 8, metrics.height())
                back = QColor(colors["field"])
                back.setAlpha(230)
                painter.fillRect(chip, back)
                painter.setPen(QColor(colors["text"]))
                painter.drawText(chip, Qt.AlignCenter, shown)
            painter.restore()

            # Hairline border around the cover itself
            painter.setPen(QColor(colors["accent"]) if selected else hairline)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box, 3, 3)

            # Minimal subject dots tucked into the top-left of the cover
            for n, subject in enumerate(doc["subjects"] if CFG["dots"] else []):
                painter.setPen(QColor(colors["window"]))
                painter.setBrush(QColor(subject_color(subject)))
                painter.drawEllipse(dot_rect(box, n))

            if CFG["titles"]:
                painter.setPen(QColor(colors["text"]))
                metrics = painter.fontMetrics()
                group = index.data(LEVEL) or ""
                times = self.window.copies.get(group[6:], {}).get(doc["key"], 1) if group.startswith("*list:") else 1
                shown = f"×{times} · {doc['title']}" if times > 1 else doc["title"]
                for n, line in enumerate(title_lines(shown, metrics, box.width(), CFG["lines"])):
                    painter.drawText(
                        QRect(box.x(), box.bottom() + 6 + n * metrics.lineSpacing(), box.width(), metrics.lineSpacing()),
                        Qt.AlignHCenter | Qt.AlignVCenter,
                        line,
                    )

            fav = doc["key"] in self.window.favs
            for show, spot, mark, color in (
                (fav or hover, star_rect(r), "★" if fav else "☆", colors["star"]),
                (hover, dots_rect(r, box), "⋮", colors["text"]),
            ):
                if show:
                    bg = QColor(colors["field"])
                    bg.setAlpha(220)
                    painter.setPen(hairline)
                    painter.setBrush(bg)
                    painter.drawRoundedRect(spot, 4, 4)
                    painter.setPen(QColor(color))
                    icon_font = QFont(font)
                    icon_font.setPixelSize(15)
                    painter.setFont(icon_font)
                    painter.drawText(spot, Qt.AlignCenter, mark)
        painter.restore()

class FlowLayout(QLayout):
    """Places widgets left to right and wraps to the next line."""
    def __init__(self):
        super().__init__()
        self.items = []

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, True)

    def arrange(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self.items:
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + 8, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), size))
            x, line = x + size.width() + 8, max(line, size.height())
        return y + line - rect.y()

def guess_categories(stem, subjects):
    """Levels and subjects written in a file name, to pre-fill the import window."""
    words = f" {norm(stem)} "
    found = {x for x in subjects if x != "autres" and f" {norm(x)} " in words}
    for short, subject in (("math", "mathématique"), ("maths", "mathématique"), ("science", "sciences"),
                           ("anglais", "anglais_langue_seconde")):
        if f" {short} " in words and subject in subjects:
            found.add(subject)
    found = {x for x in found if not any(x != y and f" {norm(x)} " in f" {norm(y)} " for y in found)}
    levels = {f"secondaire_{n}" for n in re.findall(r"\b(?:secondaire|sec) ?([1-5])\b", words)}
    if not levels:
        levels = {f"primaire_{a or b}" for a, b in
                  re.findall(r"\b(?:primaire ([1-6])|([1-6]) ?(?:re|ere|er|e|eme) annee)\b", words)}
    if re.search(r"\b(?:prescolaire|maternelle)\b", words):
        levels.add("préscolaire")
    return levels, found