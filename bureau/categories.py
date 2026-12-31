"""The category tree: editing widget, colour palettes and printable version."""
# Path from repository root: bureau/categories.py
import html

from PySide6.QtCore import Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeWidget, QTreeWidgetItem

from .config import SEP, chain, contrast, label, level_color
from ._qt import Qt
from .i18n import tr

PALETTES = {
    "Arc-en-ciel": ["#d9534f", "#f2994a", "#d4a900", "#27ae60", "#00a3a3", "#2f80ed", "#5b6abf", "#9b51e0", "#e056a0"],
    "Pastel": ["#f4a6a6", "#f8c79a", "#f5e196", "#a8dcb0", "#9ddcdc", "#a6c8f5", "#c3b1ee", "#f3b4d6"],
    "Foncé": ["#8e2f2c", "#a4591b", "#7a6500", "#1c6b3c", "#00666b", "#1d4f99", "#3d467f", "#64308f"],
}


def palette_colors(name, levels):
    """One colour per top-level group; sub-categories get lighter shades of it."""
    colors, tops = PALETTES[name], {}
    result = {}
    for level in levels:
        top = tops.setdefault(chain(level)[0], len(tops))
        shade = QColor(colors[top % len(colors)]).lighter(100 + 15 * (len(chain(level)) - 1))
        result[level] = shade.name()
    return result


class CategoryTree(QTreeWidget):
    """Groups and their sub-categories. Dragging reorders items that share a parent."""
    moved = Signal()

    def __init__(self):
        super().__init__()
        self.setHeaderLabels([tr("Groupe"), tr("Couleur")])
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().resizeSection(1, 110)
        self.setDragDropMode(QAbstractItemView.InternalMove)

    def fill(self, levels, hidden):
        """levels must be in display order."""
        current = self.currentItem().data(0, Qt.UserRole) if self.currentItem() else None
        self.blockSignals(True)
        self.clear()
        nodes = {}
        for level in levels:
            for part in chain(level):  # parents first, even one no document names
                if part in nodes:
                    continue
                parent = nodes.get(part.rpartition(SEP)[0], self.invisibleRootItem())
                item = nodes[part] = QTreeWidgetItem(parent, [label(part).split(SEP)[-1]])
                item.setData(0, Qt.UserRole, part)
                item.setFlags(item.flags() | Qt.ItemIsEditable | Qt.ItemIsUserCheckable)
                item.setCheckState(0, Qt.Unchecked if part in hidden else Qt.Checked)
        self.expandAll()
        if current in nodes:
            self.setCurrentItem(nodes[current])
        self.blockSignals(False)
        self.refresh()

    def nodes(self):
        """Every item, in the order shown."""
        def walk(item):
            for n in range(item.childCount()):
                yield item.child(n)
                yield from walk(item.child(n))
        return list(walk(self.invisibleRootItem()))

    def rows(self):
        """[(level, shown name, checked)] in tree order."""
        return [(x.data(0, Qt.UserRole), x.text(0).strip(), x.checkState(0) == Qt.Checked) for x in self.nodes()]

    def refresh(self):
        """Repaint the colour column."""
        self.blockSignals(True)
        for item in self.nodes():
            color = level_color(item.data(0, Qt.UserRole))
            ink = color and max(("#000000", "#ffffff"), key=lambda c: contrast(color, c))
            item.setText(1, color or tr("Choisir…"))
            item.setBackground(1, QBrush(QColor(color)) if color else QBrush())
            item.setForeground(1, QBrush(QColor(ink)) if color else QBrush())
        self.blockSignals(False)

    def move(self, source, target, after):
        """Put source next to target, staying under the same parent. True if it moved."""
        parent = source.parent() or self.invisibleRootItem()
        while target and (target.parent() or self.invisibleRootItem()) is not parent:
            target = target.parent()  # dropped inside a sibling's branch
        if not target or target is source:
            return False
        parent.takeChild(parent.indexOfChild(source))
        parent.insertChild(parent.indexOfChild(target) + after, source)
        self.expandAll()
        self.setCurrentItem(source)
        return True

    def dropEvent(self, event):
        point = event.position().toPoint()
        source, target = self.currentItem(), self.itemAt(point)
        event.setDropAction(Qt.IgnoreAction)  # the move is done here, Qt must not remove anything
        event.accept()
        if source and target and self.move(source, target, point.y() > self.visualItemRect(target).center().y()):
            self.moved.emit()


def tree_lines(rows):
    """[(branch drawing, level, name, checked)] from rows in tree order."""
    levels = [level for level, _, _ in rows]

    def last(level):
        siblings = [x for x in levels if x.rpartition(SEP)[0] == level.rpartition(SEP)[0]]
        return siblings[-1] == level

    out = []
    for level, name, shown in rows:
        family = chain(level)
        trunk = "".join("    " if last(x) else "│   " for x in family[:-1])
        out.append((trunk + ("└── " if last(level) else "├── "), level, name, shown))
    return out


def tree_html(rows, counts):
    lines = []
    for branch, level, name, shown in tree_lines(rows):
        color = level_color(level)
        mark = f"<span style='color:{color}'>■</span> " if color else ""
        extra = "" if shown else tr(" — masqué")
        lines.append(f"{branch}{mark}{html.escape(name)} ({counts.get(level, 0)}){extra}")
    return (tr("<h2>Structure des groupes</h2><pre style='font-family:Courier New, monospace; font-size:11pt'>")
            + "\n".join(lines) + "</pre>")