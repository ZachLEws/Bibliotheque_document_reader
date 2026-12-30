"""Document import dialog and category suggestion workflow."""
# Path from repository root: bureau/dialogs.py
from pathlib import Path

from .constants import LEVELS, MAC
from .config import default_label, label, order
from .filetypes import is_pdf
from .models import guess_categories
from .paths import norm
from .printing import page_image

from ._qt import QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QKeySequence, QLabel, QListWidget, QListWidgetItem, QPixmap, QPushButton, QShortcut, QTreeWidget, QTreeWidgetItem, QVBoxLayout, Qt

class ImportDialog(QDialog):
    """One row per file. A box checked on the right applies to every selected row."""
    def __init__(self, library, paths):
        super().__init__(library)
        self.library = library
        self.setWindowTitle(f"Ajouter {len(paths)} fichier(s)")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(1250, 650)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel("1. Sélectionne un ou plusieurs documents (Ctrl ou Maj + clic)."
                                "   2. Coche leur niveau et leur matière."
                                "   Avec un seul niveau, la copie va dans le dossier de ce groupe.".replace("Ctrl", "⌘" if MAC else "Ctrl"),
                                wordWrap=True))
        self.table = QTreeWidget(rootIsDecorated=False, selectionMode=QAbstractItemView.ExtendedSelection)
        self.table.setHeaderLabels(["Document", "Niveaux", "Matières"])
        subjects = library.all_subjects()
        self.rows = {}  # path: (levels, subjects)
        for path in paths:
            self.rows[path] = guess_categories(path.stem, subjects)
            item = QTreeWidgetItem(self.table, [path.name])
            item.setData(0, Qt.UserRole, str(path))
            item.setToolTip(0, str(path))
        self.table.header().setSectionResizeMode(QHeaderView.Stretch)

        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedWidth(170)
        self.count = QLabel()
        self.boxes = []
        side = QHBoxLayout()
        for n, (title, values) in enumerate((("Niveaux", [x for x in LEVELS if x != "autres"]),
                                             ("Matières", [x for x in subjects if x != "autres"]))):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            box = QListWidget(selectionMode=QAbstractItemView.NoSelection)
            box.setFixedWidth(235 if n else 190)
            box.itemClicked.connect(lambda item, n=n: self.toggle(n, item))
            QShortcut(QKeySequence(Qt.Key_Space), box, lambda b=box, n=n: b.currentItem() and self.toggle(n, b.currentItem()),
                      context=Qt.WidgetShortcut)
            for value in values:
                self.add_choice(box, label(value) if n == 0 else default_label(value), value)
            column.addWidget(box, 1)
            side.addLayout(column)
            self.boxes.append(box)

        middle = QHBoxLayout()
        middle.setSpacing(12)
        middle.addWidget(self.table, 1)
        middle.addWidget(self.preview)
        middle.addLayout(side)
        layout.addLayout(middle, 1)
        layout.addWidget(self.count)

        bottom = QHBoxLayout()
        for text, action in (("Tout sélectionner", self.table.selectAll), ("Retirer de l’importation", self.remove),
                             ("Ajouter une matière…", self.new_subject)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            bottom.addWidget(button)
        bottom.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setText("Importer")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)

        QShortcut(QKeySequence(Qt.Key_Delete), self.table, self.remove, context=Qt.WidgetShortcut)
        self.table.itemSelectionChanged.connect(self.update_view)
        self.table.currentItemChanged.connect(lambda item, _: self.show_page(item))
        self.table.setCurrentItem(self.table.topLevelItem(0))
        self.table.selectAll()
        self.update_view()

    def add_choice(self, box, text, value):
        item = QListWidgetItem(text, box)
        item.setData(Qt.UserRole, value)
        item.setFlags(Qt.ItemIsEnabled)  # a click anywhere on the line checks it
        item.setCheckState(Qt.Unchecked)
        return item

    def items(self):
        return [self.table.topLevelItem(i) for i in range(self.table.topLevelItemCount())]

    def chosen(self, item):
        return self.rows[Path(item.data(0, Qt.UserRole))]

    def toggle(self, n, choice):
        value, add = choice.data(Qt.UserRole), choice.checkState() != Qt.Checked
        for item in self.table.selectedItems():
            (self.chosen(item)[n].add if add else self.chosen(item)[n].discard)(value)
        self.update_view()

    def update_view(self):
        selected = self.table.selectedItems()
        for n, box in enumerate(self.boxes):
            box.setEnabled(bool(selected))
            for i in range(box.count()):
                choice = box.item(i)
                have = sum(choice.data(Qt.UserRole) in self.chosen(x)[n] for x in selected)
                choice.setCheckState(Qt.Unchecked if not have else Qt.Checked if have == len(selected) else Qt.PartiallyChecked)
        other = 0
        for item in self.items():
            levels, subjects = self.chosen(item)
            item.setText(1, ", ".join(label(x) for x in sorted(levels, key=order)) or "Autres")
            item.setText(2, ", ".join(default_label(x) for x in sorted(subjects, key=norm)) or "Autres")
            for column in (1, 2):
                item.setToolTip(column, item.text(column))
            other += not levels or not subjects
        text = f"Les coches s’appliquent à {len(selected)} document(s) sélectionné(s)."
        if other:
            text += f"  {other} document(s) sans niveau ou sans matière iront dans « Autres »."
        self.count.setText(text)
        self.ok.setEnabled(bool(self.rows))

    def show_page(self, item):
        self.preview.clear()
        if item and not is_pdf(item.data(0, Qt.UserRole)):
            self.preview.setText(Path(item.data(0, Qt.UserRole)).suffix[1:].upper())
        elif item:
            try:
                image = page_image(item.data(0, Qt.UserRole), 0, 50, False)
                self.preview.setPixmap(QPixmap.fromImage(image).scaled(170, 240, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            except Exception:
                self.preview.setText("Aperçu impossible")

    def remove(self):
        self.table.blockSignals(True)  # no refresh while rows are half removed
        for item in self.table.selectedItems():
            del self.rows[Path(item.data(0, Qt.UserRole))]
            self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
        self.table.blockSignals(False)
        self.update_view()
        self.show_page(self.table.currentItem())

    def new_subject(self):
        subject = self.library.add_subject(self)
        if not subject or subject == "autres":
            return
        box = self.boxes[1]
        choice = next((box.item(i) for i in range(box.count()) if box.item(i).data(Qt.UserRole) == subject), None)
        choice = choice or self.add_choice(box, default_label(subject), subject)
        for item in self.table.selectedItems():
            self.chosen(item)[1].add(subject)
        box.scrollToItem(choice)
        self.update_view()
