"""Document import dialog and category suggestion workflow."""
# Path from repository root: bureau/dialogs.py
from pathlib import Path

from .constants import LEVELS, MAC
from .config import default_label, label, order
from .filetypes import is_pdf, kind_of
from .groups import valid_name
from .models import guess_categories
from .paths import norm
from .printing import page_image
from .textfile import editable

from ._qt import QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QKeySequence, QLabel, QListWidget, QLineEdit, QListWidgetItem, QPixmap, QPushButton, QShortcut, QTreeWidget, QTreeWidgetItem, QVBoxLayout, Qt
from .i18n import tr
from .access import em

NEW_TYPES = ((tr("Texte"), ".txt"), ("Markdown", ".md"), ("Python", ".py"), ("JavaScript", ".js"), ("HTML", ".html"),
             ("CSS", ".css"), ("JSON", ".json"), ("CSV", ".csv"), (tr("Autre (extension dans le nom)"), ""))


class NewFileDialog(QDialog):
    """The name, type and group of a file that does not exist yet."""
    def __init__(self, parent, level="autres"):
        super().__init__(parent)
        self.setWindowTitle(tr("Nouveau fichier"))
        self.resize(460, 0)
        form = QFormLayout(self)
        self.name = QLineEdit(placeholderText=tr("Nom du fichier"))
        self.type = QComboBox()
        for text, suffix in NEW_TYPES:
            self.type.addItem(f"{text} ({suffix})" if suffix else text, suffix)
        self.group = QComboBox()
        self.group.addItem(tr("Aucun groupe (racine de la bibliothèque)"), "autres")
        for value in sorted((x for x in LEVELS if x != "autres"), key=order):
            self.group.addItem(label(value), value)
        self.group.setCurrentIndex(max(0, self.group.findData(level)))
        self.problem = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        form.addRow(tr("Nom :"), self.name)
        form.addRow(tr("Type :"), self.type)
        form.addRow(tr("Groupe :"), self.group)
        form.addRow(self.problem)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.create = buttons.button(QDialogButtonBox.Ok)
        self.create.setText(tr("Créer"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.name.textChanged.connect(lambda _: self.check())
        self.type.currentIndexChanged.connect(lambda _: self.check())
        self.check()

    def filename(self):
        """The name typed, with the extension of the type unless the name has a known one."""
        name, suffix = self.name.text().strip(), self.type.currentData()
        return name if not name or kind_of(name) else name + suffix

    def check(self):
        name = self.filename()
        problem = ""
        if name and not valid_name(name):
            problem = tr("Ce nom n’est pas permis.")
        elif name and not (kind_of(name) and editable(name)):
            problem = tr("Ajoute au nom une extension de code ou de texte, par exemple .sql ou .yaml.")
        self.problem.setText(problem or (tr("Fichier créé : {0}").format(name) if name else ""))
        self.create.setEnabled(bool(name) and not problem)


class ImportDialog(QDialog):
    """One row per file. A box checked on the right applies to every selected row."""
    def __init__(self, library, paths):
        super().__init__(library)
        self.library = library
        self.setWindowTitle(tr("Ajouter {0} fichier(s)").format(len(paths)))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(1250, 650)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("1. Sélectionne un ou plusieurs documents (Ctrl ou Maj + clic)."
                                "   2. Coche leur niveau et leur matière."
                                "   Avec un seul niveau, la copie va dans le dossier de ce groupe.").replace("Ctrl", "⌘" if MAC else "Ctrl"),
                                wordWrap=True))
        self.table = QTreeWidget(rootIsDecorated=False, selectionMode=QAbstractItemView.ExtendedSelection)
        self.table.setHeaderLabels(["Document", tr("Niveaux"), tr("Matières")])
        subjects = library.all_subjects()
        self.rows = {}  # path: (levels, subjects)
        for path in paths:
            self.rows[path] = guess_categories(path.stem, subjects)
            item = QTreeWidgetItem(self.table, [path.name])
            item.setData(0, Qt.UserRole, str(path))
            item.setToolTip(0, str(path))
        self.table.header().setSectionResizeMode(QHeaderView.Stretch)

        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedWidth(170)  # a picture: it has no text to grow
        self.count = QLabel()
        self.boxes = []
        side = QHBoxLayout()
        for n, (title, values) in enumerate(((tr("Niveaux"), [x for x in LEVELS if x != "autres"]),
                                             (tr("Matières"), [x for x in subjects if x != "autres"]))):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            box = QListWidget(selectionMode=QAbstractItemView.NoSelection)
            box.setMinimumWidth(max(235 if n else 190, em(box, 30 if n else 24)))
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
        for text, action in ((tr("Tout sélectionner"), self.table.selectAll), (tr("Retirer de l’importation"), self.remove),
                             (tr("Ajouter une matière…"), self.new_subject)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            bottom.addWidget(button)
        bottom.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setText(tr("Importer"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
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
            item.setText(1, ", ".join(label(x) for x in sorted(levels, key=order)) or tr("Autres"))
            item.setText(2, ", ".join(default_label(x) for x in sorted(subjects, key=norm)) or tr("Autres"))
            for column in (1, 2):
                item.setToolTip(column, item.text(column))
            other += not levels or not subjects
        text = tr("Les coches s’appliquent à {0} document(s) sélectionné(s).").format(len(selected))
        if other:
            text += tr("  {0} document(s) sans niveau ou sans matière iront dans « Autres ».").format(other)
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
                self.preview.setText(tr("Aperçu impossible"))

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
