"""Cover-grid view with pinned category headers."""
# Path from repository root: bureau/view.py
from .constants import DOC, HEADER
from .config import CFG, level_color, scheme
from .models import cover_box, dot_rect, dots_rect, star_rect
from .planner import drag_documents

from ._qt import QEvent, QListView, QPushButton, QTimer, Qt

class View(QListView):
    """Covers grid. The title of the open category being scrolled stays pinned at the top."""
    header_press = False

    def __init__(self):
        super().__init__()
        self.headers, self.pinned_row, self.pinned_style = [], None, ""
        self.pinned = QPushButton(self)  # not on the viewport, which moves its children when scrolling
        self.pinned.setFocusPolicy(Qt.NoFocus)
        self.pinned.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pinned.clicked.connect(self.close_pinned)
        self.pinned.customContextMenuRequested.connect(self.pinned_menu)
        self.pinned.hide()
        self.pinned.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.__dict__.get("pinned") and event.type() == QEvent.Wheel:
            self.wheelEvent(event)  # the mouse wheel keeps scrolling over the pinned title
            return True
        return super().eventFilter(watched, event)

    def setModel(self, model):
        super().setModel(model)
        self.headers = [row for row in range(model.rowCount()) if model.index(row, 0).data(HEADER)]
        self.pinned.hide()
        QTimer.singleShot(0, self, self.update_pinned)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.update_pinned()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.update_pinned)

    def update_pinned(self):
        model, current, following = self.model(), None, None
        if model is None:
            return
        for row in self.headers:
            rect = self.visualRect(model.index(row, 0))
            if rect.top() >= 0:
                following = rect
                break
            current = row
        window = self.window()
        index = model.index(current, 0) if current is not None else None
        if index is None or index.data(HEADER) not in window.active:
            return self.pinned.hide()
        colors = scheme(window.scheme_name)
        color = level_color(index.data(HEADER))
        stripe = f" border-left: 6px solid {color};" if color else ""
        style = (f"QPushButton {{ text-align: left; padding-left: 10px; border: none; border-radius: 0;{stripe}"
                 f" border-bottom: 1px solid {colors['accent']}; background: {colors['window']}; color: {colors['accent']};"
                 f" font-weight: {700 if CFG['bold'] else 400}; }}"
                 f"QPushButton:hover {{ background: {colors['hover']}; }}")
        if style != self.pinned_style:
            self.pinned_style = style
            self.pinned.setStyleSheet(style)
        self.pinned_row = current
        self.pinned.setText(f"▾  {index.data()}".replace("&", "&&"))
        area, height = self.viewport().geometry(), self.visualRect(index).height()
        push = min(0, following.top() - height) if following else 0  # the next title pushes this one away
        self.pinned.setGeometry(area.x(), area.y() + push, area.width(), height)
        self.pinned.setVisible(height + push > 0)
        self.pinned.raise_()

    def close_pinned(self):
        """Close the category and leave its title at the top."""
        level = self.model().index(self.pinned_row, 0).data(HEADER)
        window = self.window()
        window.toggle(level)
        self.doItemsLayout()
        for row in self.headers:
            index = self.model().index(row, 0)
            if index.data(HEADER) == level:
                self.scrollTo(index, QListView.PositionAtTop)

    def pinned_menu(self, point):
        level = self.model().index(self.pinned_row, 0).data(HEADER)
        if level.startswith("*list:"):
            self.window().list_menu(level[6:], self.pinned.mapToGlobal(point))
        else:
            self.window().group_menu(level, self.pinned.mapToGlobal(point))

    def startDrag(self, actions):
        window = self.window()
        rows = sorted(self.selectedIndexes(), key=lambda x: x.row())
        docs = [window.docs[x.data(DOC)] for x in rows]
        drag_documents(self, list(dict.fromkeys(d["key"] for d in docs)), list(dict.fromkeys(d["path"] for d in docs)))

    def subject_at(self, index, point):
        """The subject whose dot is under the pointer, or None."""
        if not CFG["dots"]:
            return None
        window = self.window()
        box = cover_box(self.visualRect(index), window.size_px)
        return next((s for n, s in enumerate(window.docs[index.data(DOC)]["subjects"])
                     if dot_rect(box, n).adjusted(-2, -3, 2, 3).contains(point)), None)

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        index = self.indexAt(point)
        cover = index.isValid() and not index.data(HEADER) and event.button() == Qt.LeftButton
        if cover and dots_rect(self.visualRect(index)).contains(point):
            self.header_press = True
            if event.type() != QEvent.MouseButtonDblClick:
                QTimer.singleShot(0, self, lambda: self.window().menu(point))
            return
        if cover and star_rect(self.visualRect(index)).contains(point):
            self.header_press = True  # swallow the release: no opening, no selection
            if event.type() != QEvent.MouseButtonDblClick:
                self.window().star(index)
            return
        subject = self.subject_at(index, point) if cover else None
        if subject:
            self.header_press = True
            if event.type() != QEvent.MouseButtonDblClick:
                QTimer.singleShot(0, self, lambda: self.window().filters.toggle_subject(subject))
            return
        self.header_press = bool(index.data(HEADER)) and event.button() == Qt.LeftButton
        if self.header_press:
            self.window().toggle(index.data(HEADER))
        elif not index.data(HEADER):
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.header_press:
            super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if not (self.header_press and event.buttons()):
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)
        window, point = self.window(), event.position().toPoint()
        index = self.indexAt(point)
        if (event.button() == Qt.LeftButton and index.isValid() and not index.data(HEADER)
                and not self.subject_at(index, point)
                and not star_rect(self.visualRect(index)).contains(point) and not dots_rect(self.visualRect(index)).contains(point)):
            QTimer.singleShot(0, self, lambda: window.open(self.currentIndex()))