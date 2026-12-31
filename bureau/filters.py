"""Filter chips, subject colour legend, differentiation tags and saved views."""
# Path from repository root: bureau/filters.py
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox, QPushButton

from . import exports, modes, programmer, workspaces
from .config import CFG, default_label, subject_color
from .models import FlowLayout
from .paths import nfc, norm
from ._qt import Qt
from .i18n import tr

FACETS = ("years", "cycles", "subjects", "marks", "status")


def default_marks():
    if workspaces.is_teacher():
        return ["Consolidation", "Enrichissement", "Dys / Adapté"]
    if programmer.active():
        return list(programmer.MARKS)
    return ["Essentiel", "Complément", "Version adaptée"]


def marks():
    """The differentiation tags offered in the current workspace."""
    return CFG["categories"].get("marks", default_marks())


def marks_title():
    return tr("Différenciation") if workspaces.is_teacher() else tr("Marqueurs")


def doc_marks(doc):
    have = {nfc(t).casefold() for t in doc["tags"]}
    return [m for m in marks() if nfc(m).casefold() in have]


def clean_mark(text):
    """Commas separate tags in the document editor, so a name cannot hold one."""
    return nfc(" ".join(text.replace(",", " ").split()))


def statuses():
    return {"nokey": tr("Sans corrigé") if workspaces.is_teacher() else tr("Sans annexe"),
            "unopened": tr("Jamais ouvert"), "ocr": tr("OCR incomplet")}


def clean_view(data):
    """A saved view with a known shape. Raises on a wrong one."""
    view = {"query": str(data.get("query", ""))}
    for name in FACETS:
        view[name] = [str(x) for x in data.get(name, [])]
    if data.get("smart"):
        view["smart"] = str(data["smart"])
    return view


def pill(text, checked=False):
    button = QPushButton(text.replace("&", "&&"), checkable=True, autoDefault=False)
    button.setObjectName("pill")
    button.setChecked(checked)
    button.setFocusPolicy(Qt.TabFocus)
    return button


def dot_icon(color):
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(1, 1, 10, 10)
    painter.end()
    return QIcon(pixmap)


class Facet(QPushButton):
    """A chip whose menu allows several choices. Offers the part of the combo box
    interface that the group helpers use."""
    def __init__(self, title, changed):
        super().__init__(autoDefault=False)
        self.setObjectName("pill")
        self.title, self.items, self.selected = title, [], []
        menu = QMenu(self)
        menu.aboutToShow.connect(self.fill_menu)
        self.setMenu(menu)
        self.changed = changed
        self.show_text()

    def addItem(self, text, value):
        if value:  # the "all" entry of a combo box is simply "nothing checked"
            self.items.append([text, value])

    def count(self):
        return len(self.items)

    def itemData(self, n):
        return self.items[n][1]

    def setItemText(self, n, text):
        self.items[n][0] = text
        self.show_text()

    def findData(self, value):
        return next((n for n, x in enumerate(self.items) if x[1] == value), -1)

    def select(self, values):
        self.selected = [v for v in values if self.findData(v) >= 0]
        self.show_text()

    def show_text(self):
        names = [text for text, value in self.items if value in self.selected]
        shown = ", ".join(names) if len(names) <= 2 else tr("{0} choix").format(len(names))
        self.setText((f"{self.title} : {shown}" if names else self.title).replace("&", "&&"))
        self.setProperty("active", bool(names))
        self.style().unpolish(self)
        self.style().polish(self)

    def fill_menu(self):
        menu = self.menu()
        menu.clear()
        for text, value in self.items:
            action = menu.addAction(text.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(value in self.selected)
            action.triggered.connect(lambda _, v=value: self.flip(v))

    def flip(self, value):
        self.select([v for v in self.selected if v != value] if value in self.selected else [*self.selected, value])
        self.changed()


class FilterBar:
    """The legend and chip rows of the library, and what is selected in them."""
    def __init__(self, library):
        self.library = library
        self.year = Facet(tr("Année") if workspaces.is_teacher() else tr("Groupe"), library.refresh)
        self.cycle = Facet(tr("Cycle"), library.refresh)
        self.subjects, self.marks, self.status = set(), set(), set()
        self.smart = ""  # a Smart View of the Programmer workspace
        self.legend, self.chips = FlowLayout(), FlowLayout()
        self.subject_pills, self.mark_pills, self.status_pills = {}, {}, {}
        self.views = QPushButton(tr("Vues enregistrées"), autoDefault=False)
        self.views.setObjectName("pill")
        menu = QMenu(self.views)
        menu.aboutToShow.connect(lambda: self.fill_views(menu))
        self.views.setMenu(menu)
        self.print_button = QPushButton(tr("Imprimer les résultats"), autoDefault=False)
        self.print_button.setObjectName("primary")
        self.print_button.clicked.connect(lambda _: library.print_results())

    # --- state -----------------------------------------------------------
    def state(self):
        smart = {"smart": self.smart} if self.smart else {}  # other workspaces save the same views as before
        return {**smart, "years": list(self.year.selected), "cycles": list(self.cycle.selected),
                "subjects": sorted(self.subjects), "marks": sorted(self.marks), "status": sorted(self.status)}

    def set_state(self, state):
        """Select without refreshing. Choices that no longer exist are dropped."""
        self.smart = state.get("smart") if state.get("smart") in programmer.smart_views() else ""
        self.year.select(state.get("years", []))
        self.cycle.select(state.get("cycles", []))
        self.subjects = set(state.get("subjects", []))
        self.marks = set(state.get("marks", []))
        self.status = set(state.get("status", [])) & set(statuses())
        self.rebuild()

    def flip(self, chosen, value):
        chosen.symmetric_difference_update({value})
        self.sync()
        self.library.refresh()

    def toggle_smart(self, key):
        """One Smart View at a time."""
        self.smart = "" if self.smart == key else key
        self.rebuild()
        self.library.refresh()

    def toggle_subject(self, subject):
        self.flip(self.subjects, subject)

    def sync(self):
        for chosen, pills in ((self.subjects, self.subject_pills), (self.marks, self.mark_pills),
                              (self.status, self.status_pills)):
            for value, button in pills.items():
                button.setChecked(value in chosen)

    # --- widgets ---------------------------------------------------------
    def rebuild(self):
        """Recreate the pills after documents, subjects or tags changed."""
        for layout in (self.legend, self.chips):
            while layout.count():
                widget = layout.takeAt(0).widget()
                widget.hide()
                widget.deleteLater()
        present = sorted({s for d in self.library.docs for s in d["subjects"]}, key=norm)
        self.subjects &= set(present)
        self.marks &= set(marks())
        self.subject_pills, self.mark_pills, self.status_pills = {}, {}, {}
        for subject in present:
            button = self.subject_pills[subject] = pill(default_label(subject), subject in self.subjects)
            button.setIcon(dot_icon(subject_color(subject)))
            button.clicked.connect(lambda _, s=subject: self.toggle_subject(s))
            self.add(self.legend, button)
        # a filter in use stays shown, whatever the mode: it can always be seen and unchecked
        for key, text in programmer.smart_views().items():
            if not modes.visible("search") and key != self.smart:
                continue
            button = pill(text, key == self.smart)
            button.clicked.connect(lambda _, k=key: self.toggle_smart(k))
            self.add(self.chips, button)
        for key, text in statuses().items():
            if not modes.visible("ocr" if key == "ocr" else "search") and key not in self.status:
                continue
            button = self.status_pills[key] = pill(text, key in self.status)
            button.clicked.connect(lambda _, k=key: self.flip(self.status, k))
            self.add(self.chips, button)
        organize = modes.visible("organize")
        for mark in marks():
            if not organize and mark not in self.marks:
                continue
            button = self.mark_pills[mark] = pill(mark, mark in self.marks)
            button.setToolTip(tr("{0} · clic droit : imprimer, renommer, retirer").format(marks_title()))
            button.clicked.connect(lambda _, m=mark: self.flip(self.marks, m))
            button.setContextMenuPolicy(Qt.CustomContextMenu if organize else Qt.NoContextMenu)
            button.customContextMenuRequested.connect(lambda p, m=mark, b=button: self.mark_menu(m, b.mapToGlobal(p)))
            self.add(self.chips, button)
        if not organize:
            return
        add = QPushButton(tr("+ Marqueur"), autoDefault=False)
        add.setObjectName("pill")
        add.setToolTip(tr("Nouveau marqueur ({0})").format(marks_title().lower()))
        add.clicked.connect(lambda _: self.library.new_mark(self.library))
        self.add(self.chips, add)

    def add(self, layout, widget):
        layout.addWidget(widget)
        widget.show()
        layout.invalidate()

    def mark_menu(self, mark, position):
        menu = QMenu(self.library)
        menu.addAction(tr("Imprimer ce sous-groupe"), lambda: self.print_mark(mark))
        menu.addAction(tr("Renommer…"), lambda: self.library.rename_mark(mark))
        menu.addAction(tr("Retirer de la barre"), lambda: self.library.remove_mark(mark))
        menu.exec(position)
        menu.deleteLater()

    def print_mark(self, mark):
        """Show this sub-pack, within the other filters, and open the print preview."""
        self.marks = {mark}
        self.sync()
        self.library.refresh()
        self.library.print_results()

    # --- saved views -----------------------------------------------------
    def fill_views(self, menu):
        menu.clear()
        views = self.library.views
        for name in sorted(views, key=norm):
            menu.addAction(name.replace("&", "&&"), lambda n=name: self.apply_view(n))
        if views:
            menu.addSeparator()
        menu.addAction(tr("Enregistrer la vue actuelle…"), self.save_view)
        if views:
            for title, action in ((tr("Exporter le sommaire"), self.export_view), (tr("Renommer"), self.rename_view),
                                  (tr("Supprimer"), self.delete_view)):
                sub = menu.addMenu(title)
                for name in sorted(views, key=norm):
                    sub.addAction(name.replace("&", "&&"), lambda n=name, a=action: a(n))

    def apply_view(self, name):
        view = self.library.views[name]
        self.library.search.setText(view["query"])
        self.set_state(view)
        self.library.refresh()

    def export_view(self, name):
        """Show the view, then export what it shows."""
        self.apply_view(name)
        library = self.library
        exports.export_syllabus(library, library, name, [{"key": library.docs[i]["key"]} for i in library.shown_ids])

    def save_view(self):
        library = self.library
        view = {"query": library.search.text().strip(), **self.state()}
        if not any(view.values()):
            return QMessageBox.information(library, tr("Vues"), tr("Fais d’abord une recherche ou choisis des filtres."))
        name, ok = QInputDialog.getText(library, tr("Enregistrer la vue"), tr("Nom de la vue :"))
        name = name.strip()
        if not ok or not name:
            return
        if name in library.views and QMessageBox.question(library, tr("Vues"), tr("Remplacer « {0} » ?").format(name)) != QMessageBox.Yes:
            return
        library.views[name] = view
        library.save_state()

    def rename_view(self, old):
        library = self.library
        new, ok = QInputDialog.getText(library, tr("Renommer la vue"), tr("Nouveau nom :"), text=old)
        new = new.strip()
        if ok and new and new != old:
            if new in library.views:
                return QMessageBox.warning(library, tr("Vues"), tr("Une vue porte déjà ce nom."))
            library.views[new] = library.views.pop(old)
            library.save_state()

    def delete_view(self, name):
        if QMessageBox.question(self.library, tr("Vues"), tr("Supprimer la vue « {0} » ?").format(name)) == QMessageBox.Yes:
            self.library.views.pop(name)
            self.library.save_state()