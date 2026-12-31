"""Weekly planner widgets and document drag-and-drop behavior."""
# Path from repository root: bureau/planner.py
import json
from datetime import date, timedelta

from .constants import DAYS, DOCUMENTS
from .config import keys, scheme, title_lines
from .agenda import ask_copy, copy_week, print_schedule, schedule_html, time_order
from . import actions, exports, modes
from .printing import print_files
from .transfer import drag_preview
from .windows import restore_geometry, save_geometry

from ._qt import QCheckBox, QInputDialog, QPlainTextEdit, QAbstractItemView, QApplication, QByteArray, QDialog, QDrag, QHBoxLayout, QKeySequence, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox, QMimeData, QPalette, QPoint, QPushButton, QRect, QScrollArea, QShortcut, QSize, QSplitter, QStyle, QStyledItemDelegate, QTimer, QUrl, QVBoxLayout, QWidget, Qt
from .i18n import month_day, tr

def drag_documents(source, keys, paths=()):
    """keys for the planner; paths for other folders and applications, which only copy."""
    if keys:
        data = QMimeData()
        if paths:
            data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        data.setData(DOCUMENTS, QByteArray(json.dumps(keys).encode("utf-8")))
        drag = QDrag(source)
        drag.setMimeData(data)
        if paths:
            drag_preview(drag, paths)
        drag.exec(Qt.CopyAction)

def day_dots_rect(item):
    return QRect(item.right() - 28, item.center().y() - 12, 26, 26)

class DayDelegate(QStyledItemDelegate):
    """Title on up to two lines, with a ⋮ button at the right end."""
    def sizeHint(self, option, index):
        return QSize(0, option.fontMetrics.lineSpacing() * 2 + 12)

    def paint(self, painter, option, index):
        painter.save()
        widget = option.widget
        widget.style().drawPrimitive(QStyle.PE_PanelItemViewItem, option, painter, widget)
        painter.setPen(option.palette.color(QPalette.Text))
        metrics, r = option.fontMetrics, option.rect
        lines = title_lines(index.data(), metrics, r.width() - 38, 2)
        top = r.y() + (r.height() - len(lines) * metrics.lineSpacing()) // 2
        for n, line in enumerate(lines):
            painter.drawText(QRect(r.x() + 6, top + n * metrics.lineSpacing(), r.width() - 38, metrics.lineSpacing()),
                             Qt.AlignLeft | Qt.AlignVCenter, line)
        painter.drawText(day_dots_rect(r), Qt.AlignCenter, "⋮")
        painter.restore()

class DayList(QListWidget):
    dots_press = False

    def __init__(self, planner, day):
        super().__init__()
        self.planner, self.day = planner, day
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setItemDelegate(DayDelegate(self))
        self.setResizeMode(QListWidget.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.itemDoubleClicked.connect(self.open)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), self, lambda: self.currentItem() and self.open(self.currentItem()),
                      context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Space), self, self.preview, context=Qt.WidgetShortcut)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        for key in (Qt.Key_Delete, Qt.Key_Backspace):
            QShortcut(QKeySequence(key), self, self.remove, context=Qt.WidgetShortcut)

    def keys_selected(self):
        return [x.data(Qt.UserRole) for x in sorted(self.selectedItems(), key=self.row)]

    def remove(self):
        self.planner.remove(self.day, self.keys_selected())

    def open(self, item):
        library = self.planner.library
        i = library.number.get(item.data(Qt.UserRole))
        if i is not None:
            library.open_document(i)

    def preview(self):
        if self.currentItem():
            actions.quick_preview(self.planner.library, self.currentItem().data(Qt.UserRole), self.planner)

    def menu(self, point):
        item = self.itemAt(point)
        if not item:
            return
        library = self.planner.library
        i = library.number.get(item.data(Qt.UserRole))
        menu = QMenu(self)
        if i is not None:
            selected = item.isSelected()
            keys = self.keys_selected() if selected else [item.data(Qt.UserRole)]
            chosen = [library.number[k] for k in keys if k in library.number]
            library.document_menu(menu, i, chosen, selected, self.planner)
            menu.addSeparator()
        menu.addAction(tr("Heure ou période…"), lambda key=item.data(Qt.UserRole): self.planner.set_time(self.day, key))
        menu.addAction(tr("Retirer de ce jour"), self.remove)
        menu.exec(self.viewport().mapToGlobal(point + QPoint(4, 4)))
        menu.deleteLater()

    def on_dots(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        return bool(item) and event.button() == Qt.LeftButton and day_dots_rect(self.visualItemRect(item)).contains(point)

    def mousePressEvent(self, event):
        self.dots_press = self.on_dots(event)
        if not self.dots_press:
            return super().mousePressEvent(event)
        point = event.position().toPoint()
        item = self.itemAt(point)
        if not item.isSelected():
            self.clearSelection()
            self.setCurrentItem(item)
        QTimer.singleShot(0, self, lambda: self.menu(point))

    def mouseReleaseEvent(self, event):
        if not self.dots_press:
            super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if not (self.dots_press and event.buttons()):
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if not self.on_dots(event):
            super().mouseDoubleClickEvent(event)

    def startDrag(self, actions):
        drag_documents(self, self.keys_selected())

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(DOCUMENTS):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        if not event.mimeData().hasFormat(DOCUMENTS):
            return
        keys = json.loads(bytes(event.mimeData().data(DOCUMENTS)).decode("utf-8"))
        target = self.itemAt(event.position().toPoint())
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self.planner.place(keys, event.source(), self.day, self.row(target) if target else self.count())

class Planner(QDialog):
    """Stays open next to the library, so documents can be dragged onto a day."""
    def __init__(self, library):
        super().__init__(None)  # not owned by the library, so it can go behind it or on another screen
        self.library = library
        self.setWindowTitle(tr("Planificateur de la semaine"))
        self.setWindowFlags(Qt.Window)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1400, screen.width() - 40), min(620, screen.height() - 60))
        self.previewed = None
        self.preview_delay = QTimer(self, singleShot=True, interval=150, timeout=self.show_preview)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        split, main = QSplitter(), QWidget()
        split.setHandleWidth(8)
        self.panel = QScrollArea(widgetResizable=True, minimumWidth=280)
        split.addWidget(main)
        split.addWidget(self.panel)
        split.setStretchFactor(0, 1)
        outer.addWidget(split)
        layout = QVBoxLayout(main)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        top, self.week_label = QHBoxLayout(), QLabel()

        def button(text, action):
            widget = QPushButton(text, autoDefault=False)
            widget.clicked.connect(lambda _: action())
            return widget
        top.addWidget(button("◀", lambda: self.go(-7)))
        top.addWidget(self.week_label)
        top.addWidget(button("▶", lambda: self.go(7)))
        top.addWidget(button(tr("Aujourd’hui"), self.today))
        top.addStretch()
        whole = button(tr("Imprimer la semaine"), lambda: self.print_days(range(len(DAYS))))
        whole.setObjectName("primary")
        top.addWidget(whole)
        second = QHBoxLayout()
        second.addWidget(button(tr("Copier la semaine…"), self.copy))
        second.addWidget(button(tr("Imprimer l’horaire"), self.print_schedule))
        self.export_button = button(tr("Exporter le sommaire…"), self.export_week)
        second.addWidget(self.export_button)
        self.hide_times = QCheckBox(tr("Masquer les heures"))
        self.hide_times.setChecked(library.settings.value("hide_times", "0") == "1")
        self.hide_times.toggled.connect(self.toggle_times)
        second.addWidget(self.hide_times)
        second.addStretch()
        layout.addLayout(top)
        layout.addLayout(second)
        self.notes = []
        self.save_delay = QTimer(self, singleShot=True, interval=600, timeout=library.save_state)
        layout.addWidget(QLabel(tr("Glisse des documents de la bibliothèque sur un jour. Suppr pour retirer."), wordWrap=True))
        columns, self.titles, self.lists = QHBoxLayout(), [], []
        for day in range(len(DAYS)):
            column, title, items = QVBoxLayout(), QLabel(alignment=Qt.AlignCenter), DayList(self, day)
            column.addWidget(title)
            note = QPlainTextEdit(placeholderText=tr("Note du jour…"), tabChangesFocus=True)
            note.textChanged.connect(lambda d=day: self.note_changed(d))
            column.addWidget(note)
            self.notes.append(note)
            column.addWidget(items, 1)
            column.addWidget(button(tr("Imprimer le jour"), lambda d=day: self.print_days([d])))
            columns.addLayout(column, 1)
            self.titles.append(title)
            self.lists.append(items)
            items.itemSelectionChanged.connect(lambda d=day: self.selected(d))
        layout.addLayout(columns, 1)
        QShortcut(keys("close"), self, self.reject)
        restore_geometry(library.settings, self, "planner_geometry")
        self.apply_mode()
        self.go(None)

    def apply_mode(self):
        self.export_button.setVisible(modes.visible("output"))
        self.previewed = None
        self.preview_delay.start()

    def go(self, days):
        if days is None:  # this week; next week on weekends
            today = date.today()
            self.monday = today - timedelta(today.weekday()) + timedelta(7 if today.weekday() >= 5 else 0)
        else:
            self.monday += timedelta(days)
        self.fill()

    def today(self):
        """Show the current week and select today (Monday of next week on weekends)."""
        self.go(None)
        day = date.today().weekday()
        items = self.lists[day if day < len(DAYS) else 0]
        items.setFocus()
        if items.count():
            items.setCurrentRow(0)

    def selected(self, day):
        """Only one day holds the selection; the panel shows its current document."""
        if not self.lists[day].selectedItems():
            return
        for other, items in enumerate(self.lists):
            if other != day:
                items.blockSignals(True)
                items.clearSelection()
                items.blockSignals(False)
                items.viewport().update()
        self.preview_delay.start()

    def current_key(self):
        for items in self.lists:
            chosen = items.selectedItems()
            if chosen:
                current = items.currentItem()
                return (current if current in chosen else chosen[0]).data(Qt.UserRole)

    def show_preview(self):
        key = self.current_key() or (self.previewed and self.previewed[0])
        i = self.library.number.get(key)
        doc = self.library.docs[i] if i is not None else None
        state = (key, doc["png"], doc["title"]) if doc else None
        if self.panel.widget() and state == self.previewed:
            return
        content, ok = self.library.preview_widget(doc, tr("Clique sur un document. Double-clic pour l’ouvrir."))
        self.previewed = state if ok else None
        self.panel.setWidget(content)

    def week(self):
        return self.library.planner.get(self.monday.isoformat(), {})

    def fill(self):
        def day_text(d):
            return month_day(d)
        self.week_label.setText(tr("Semaine du {0} {1}").format(day_text(self.monday), self.monday.year))
        week = self.week()
        for day, (title, items) in enumerate(zip(self.titles, self.lists)):
            current = self.monday + timedelta(day) == date.today()
            title.setText(("● " if current else "") + f"{tr(DAYS[day])} {day_text(self.monday + timedelta(day))}")
            items.clear()
            note = self.extra().get("notes", {}).get(str(day), "")
            if self.notes[day].toPlainText() != note:
                self.notes[day].blockSignals(True)
                self.notes[day].setPlainText(note)
                self.notes[day].blockSignals(False)
            times = self.extra().get("times", {}).get(str(day), {})
            for key in week.get(str(day), []):
                i = self.library.number.get(key)
                text = self.library.docs[i]["title"] if i is not None else tr("⚠ introuvable : {0}").format(key)
                if times.get(key) and not self.hide_times.isChecked():
                    text = f"{times[key]} · {text}"
                if key in self.library.favs:
                    text = "★ " + text
                item = QListWidgetItem(text, items)
                item.setData(Qt.UserRole, key)
                item.setToolTip(text)
        self.apply_look()
        self.preview_delay.start()

    def apply_look(self):
        """What the application style does not cover: today's accent and the height of the notes."""
        accent = scheme(self.library.scheme_name)["accent"]
        for day, (title, note, items) in enumerate(zip(self.titles, self.notes, self.lists)):
            current = self.monday + timedelta(day) == date.today()
            title.setStyleSheet(f"color: {accent}; font-weight: 700;" if current else "")
            items.setStyleSheet(f"QListWidget {{ border: 2px solid {accent}; }}" if current else "")
            note.setFixedHeight(note.fontMetrics().lineSpacing() * 3 + 18)
            items.doItemsLayout()  # the height of an item follows the text size

    def extra(self):
        return self.library.agenda.get(self.monday.isoformat(), {})

    def change_extra(self, part, day, value):
        monday = self.monday.isoformat()
        week = dict(self.library.agenda.get(monday, {}))
        week[part] = {**week.get(part, {}), str(day): value}
        self.library.agenda[monday] = week

    def note_changed(self, day):
        self.change_extra("notes", day, self.notes[day].toPlainText())
        self.save_delay.start()

    def set_time(self, day, key):
        times = dict(self.extra().get("times", {}).get(str(day), {}))
        label, ok = QInputDialog.getText(self, tr("Heure ou période"), tr("Ex. : 08:30, 10h15 (45 min), Période 2 :"),
                                         text=times.get(key, ""))
        if not ok:
            return
        times[key] = label.strip()
        self.change_extra("times", day, times)
        week = dict(self.week())
        week[str(day)] = sorted(week.get(str(day), []), key=lambda k: time_order(times.get(k, "")))
        self.store(week)

    def toggle_times(self, hidden):
        self.library.settings.setValue("hide_times", "1" if hidden else "0")
        self.fill()

    def copy(self):
        chosen = ask_copy(self, self.monday)
        if not chosen:
            return
        target, shift, merge = chosen
        source, goal = self.monday.isoformat(), target.isoformat()
        if source == goal:
            return QMessageBox.warning(self, tr("Copier"), tr("Choisis une autre semaine."))
        planner, agenda, dropped = copy_week(self.library.planner, self.library.agenda, source, goal, shift, merge)
        warning = tr("\n{0} jour(s) tombent hors de la semaine et ne seront pas copiés.").format(dropped) if dropped else ""
        taken = self.library.planner.get(goal) or any(self.library.agenda.get(goal, {}).get("notes", {}).values())
        if (warning or (taken and not merge)) and QMessageBox.question(
                self, tr("Copier"), (tr("La semaine cible sera remplacée.") if taken and not merge else tr("Continuer ?")) + warning) != QMessageBox.Yes:
            return
        self.library.planner, self.library.agenda = planner, agenda
        self.library.save_state()
        self.monday = target
        self.fill()

    def print_schedule(self):
        week, extra, days = self.week(), self.extra(), []
        for day, name in enumerate(DAYS):
            when = self.monday + timedelta(day)
            times = {} if self.hide_times.isChecked() else extra.get("times", {}).get(str(day), {})
            entries = []
            for key in week.get(str(day), []):
                i = self.library.number.get(key)
                entries.append((times.get(key, ""), self.library.docs[i]["title"] if i is not None else tr("⚠ introuvable : {0}").format(key)))
            days.append((f"{tr(name)} {month_day(when)}", extra.get("notes", {}).get(str(day), ""), entries))
        print_schedule(self, schedule_html(self.week_label.text(), days))

    def week_entries(self):
        """The week in order, for a syllabus. Hidden times stay hidden."""
        week, extra, entries = self.week(), self.extra(), []
        for day, name in enumerate(DAYS):
            when = self.monday + timedelta(day)
            times = {} if self.hide_times.isChecked() else extra.get("times", {}).get(str(day), {})
            note = extra.get("notes", {}).get(str(day), "")
            found = week.get(str(day), []) or ([None] if note else [])
            entries += [{"key": key, "day": f"{tr(name)} {month_day(when)}", "time": times.get(key, ""),
                         "day_note": note if n == 0 else ""} for n, key in enumerate(found)]
        return entries

    def export_week(self):
        exports.export_syllabus(self, self.library, self.week_label.text(), self.week_entries(), planner=True)

    def report(self, path):
        self.library.report(path)

    def done(self, result):
        if self.isVisible():
            save_geometry(self.library.settings, self, "planner_geometry")
        if self.save_delay.isActive():
            self.save_delay.stop()
            self.library.save_state()
        super().done(result)

    def store(self, week):
        week = {day: entries for day, entries in week.items() if entries}
        if week:
            self.library.planner[self.monday.isoformat()] = week
        else:
            self.library.planner.pop(self.monday.isoformat(), None)
        self.library.save_state()
        self.fill()

    def place(self, keys, source, day, row):
        """Add or move documents. A document appears once per day."""
        week = dict(self.week())
        if isinstance(source, DayList) and source.day != day:
            week[str(source.day)] = [k for k in week.get(str(source.day), []) if k not in keys]
            old = dict(self.extra().get("times", {}).get(str(source.day), {}))
            moved = {k: old.pop(k) for k in keys if k in old}
            self.change_extra("times", source.day, old)
            self.change_extra("times", day, {**self.extra().get("times", {}).get(str(day), {}), **moved})
        entries = week.get(str(day), [])
        row -= sum(k in keys for k in entries[:row])
        entries = [k for k in entries if k not in keys]
        entries[row:row] = keys
        week[str(day)] = entries
        self.store(week)

    def remove(self, day, keys):
        week = dict(self.week())
        week[str(day)] = [k for k in week.get(str(day), []) if k not in keys]
        times = self.extra().get("times", {}).get(str(day), {})
        self.change_extra("times", day, {k: v for k, v in times.items() if k not in keys})
        self.store(week)

    def print_days(self, days):
        library, week = self.library, self.week()
        planned = [k for day in days for k in week.get(str(day), [])]
        docs = [library.docs[library.number[k]] for k in planned if k in library.number]
        if len(docs) < len(planned):
            QMessageBox.warning(self, tr("Planificateur"), tr("{0} document(s) introuvable(s) seront ignorés.").format(len(planned) - len(docs)))
        if not docs:
            return QMessageBox.information(self, tr("Planificateur"), tr("Rien à imprimer."))
        print_files(self, [d["path"] for d in docs], {str(d["path"]): d["corrige_pages"] for d in docs}, library.office)