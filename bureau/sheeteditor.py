"""The table editor of XLSX, ODS, CSV and TSV files. Each change makes the bytes of a new
file (see sheets), so undo, recovery and saving work on what will really be written."""
# Path from repository root: bureau/sheeteditor.py
from . import editor, formulas, sheets, textfile
from ._qt import (QAbstractItemDelegate, QAbstractItemView, QAbstractTableModel, QApplication, QColor, QHBoxLayout,
                  QKeySequence, QLabel, QLineEdit, QMessageBox, QModelIndex, QPushButton, QStyledItemDelegate, QTabBar,
                  QTableView, QVBoxLayout, Qt)
from .i18n import tr

HISTORY, HISTORY_BYTES = 100, 100 * 1024 ** 2
SPARE_ROWS, SPARE_COLUMNS = 20, 5  # empty ones shown around the data, to type in


class Cells(QAbstractTableModel):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.view.shape[0]

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.view.shape[1]

    def data(self, index, role=Qt.DisplayRole):
        sheet, at = self.view.sheet, (index.row(), index.column())
        if role in (Qt.DisplayRole, Qt.EditRole):
            return sheet.cells.get(at, "")
        if role == Qt.BackgroundRole and (at in sheet.locked or sheet.readonly):
            return QColor(128, 128, 128, 50)
        if role == Qt.ToolTipRole:
            if at in sheet.locked:
                return sheet.locked[at]
            if sheet.results.get(at):
                return tr("Dernier résultat calculé : {0}").format(sheet.results[at])

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return formulas.column_name(section) if orientation == Qt.Horizontal else str(section + 1)

    def flags(self, index):
        found = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        sheet = self.view.sheet
        if not sheet.readonly and (index.row(), index.column()) not in sheet.locked:
            found |= Qt.ItemIsEditable
        return found

    def setData(self, index, value, role=Qt.EditRole):
        return role == Qt.EditRole and self.view.write({(index.row(), index.column()): str(value)})

    def reset(self):
        self.beginResetModel()
        self.endResetModel()


class Delegate(QStyledItemDelegate):
    """Remembers the cell being typed in, so that saving takes it too."""
    current = None

    def createEditor(self, parent, option, index):
        self.current = super().createEditor(parent, option, index)
        self.current.destroyed.connect(lambda *_: setattr(self, "current", None))
        return self.current


class Grid(QTableView):
    """Copy, paste and clear act on the selected cells."""
    def __init__(self, view):
        super().__init__()
        self.view = view

    def keyPressEvent(self, event):
        if self.state() != QAbstractItemView.EditingState:
            if event.matches(QKeySequence.Copy):
                return self.view.copy()
            if event.matches(QKeySequence.Paste):
                return self.view.paste()
            if event.matches(QKeySequence.Cut):
                self.view.copy()
                return self.view.clear()
            if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                return self.view.clear()
            if event.matches(QKeySequence.Undo):
                return self.view.undo()
            if event.matches(QKeySequence.Redo):
                return self.view.redo()
        super().keyPressEvent(event)


class SheetView(editor.DataView):
    """The sheets of a book."""
    def __init__(self, book):
        super().__init__(book)
        self.shape = (0, 0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        row = QHBoxLayout()
        self.buttons = {}
        for key, label, run in (("row_above", tr("+ Ligne au-dessus"), lambda: self.insert(0, False)),
                                ("row_below", tr("+ Ligne au-dessous"), lambda: self.insert(0, True)),
                                ("rows_out", tr("Supprimer les lignes"), lambda: self.remove(0)),
                                ("column_left", tr("+ Colonne à gauche"), lambda: self.insert(1, False)),
                                ("column_right", tr("+ Colonne à droite"), lambda: self.insert(1, True)),
                                ("columns_out", tr("Supprimer les colonnes"), lambda: self.remove(1))):
            button = self.buttons[key] = QPushButton(label, autoDefault=False)
            button.clicked.connect(lambda _, a=run: a())
            row.addWidget(button)
        row.addStretch()
        self.field = QLineEdit(placeholderText=tr("Rechercher"), clearButtonEnabled=True)
        self.field.returnPressed.connect(self.find_next)
        row.addWidget(self.field)
        layout.addLayout(row)
        self.note = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        layout.addWidget(self.note)
        self.table = Grid(self)
        self.model = Cells(self)
        self.delegate = Delegate(self.table)
        self.table.setItemDelegate(self.delegate)
        layout.addWidget(self.table, 1)
        self.tabs = QTabBar(shape=QTabBar.RoundedSouth, expanding=False, drawBase=False)
        for sheet in book.sheets:
            self.tabs.addTab(sheet.name.replace("&", "&&"))
        layout.addWidget(self.tabs)
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.refresh()
        self.table.setModel(self.model)
        self.table.setCurrentIndex(self.model.index(0, 0))

    @property
    def sheet(self):
        return self.book.sheets[max(0, self.tabs.currentIndex())]

    def refresh(self):
        """Show the current sheet again, keeping the place."""
        at = self.table.currentIndex()
        rows, columns = self.sheet.size()
        self.shape = (min(rows + SPARE_ROWS, sheets.ROWS), min(columns + SPARE_COLUMNS, sheets.COLUMNS))
        self.model.reset()
        if self.table.model() and at.isValid():
            self.table.setCurrentIndex(self.model.index(min(at.row(), self.shape[0] - 1),
                                                        min(at.column(), self.shape[1] - 1)))
        sheet = self.sheet
        fixed = sheet.readonly or sheet.fixed
        for button in self.buttons.values():
            button.setEnabled(not fixed)
            button.setToolTip(fixed)
        self.note.setText(" ".join(x for x in (*self.book.warnings, fixed) if x))
        self.note.setVisible(bool(self.note.text()))

    def setFocus(self):
        self.table.setFocus()

    def commit(self):
        """Take the value of a cell still being typed."""
        typing = self.delegate.current
        if typing is not None:
            self.table.commitData(typing)
            self.table.closeEditor(typing, QAbstractItemDelegate.NoHint)

    # ------------------------------------------------------------ changes

    def write(self, edits):
        index = self.tabs.currentIndex()
        return self.apply(lambda book: book.set(max(0, index), edits))

    def selected(self):
        return [(i.row(), i.column()) for i in self.table.selectionModel().selectedIndexes()] or (
            [(self.table.currentIndex().row(), self.table.currentIndex().column())]
            if self.table.currentIndex().isValid() else [])

    def insert(self, axis, after):
        chosen = [at[axis] for at in self.selected()]
        if chosen:
            at = max(chosen) + 1 if after else min(chosen)
            if at >= self.sheet.size()[axis]:
                return self.refused(tr("Il y a déjà des cellules vides à cet endroit : saisis directement la valeur."))
            count = max(chosen) - min(chosen) + 1
            self.apply(lambda book: book.reshape(max(0, self.tabs.currentIndex()), axis, at, count))

    def remove(self, axis):
        chosen = [at[axis] for at in self.selected()]
        if chosen and min(chosen) < self.sheet.size()[axis]:
            first = min(chosen)
            count = min(max(chosen) + 1, self.sheet.size()[axis]) - first
            self.apply(lambda book: book.reshape(max(0, self.tabs.currentIndex()), axis, first, -count))

    def copy(self):
        chosen = self.selected()
        if chosen:
            rows, columns = sorted({r for r, _ in chosen}), sorted({c for _, c in chosen})
            QApplication.clipboard().setText("\n".join(
                "\t".join(self.sheet.cells.get((r, c), "") if (r, c) in chosen else "" for c in columns) for r in rows))

    def clear(self):
        self.write({at: "" for at in self.selected() if at in self.sheet.cells})

    def paste(self):
        """Lines and tabs of the clipboard fill the cells from the current one."""
        chosen, text = self.selected(), QApplication.clipboard().text()
        if not chosen or not text:
            return
        top, left = min(chosen)
        lines = text.replace("\r\n", "\n").removesuffix("\n").split("\n")
        if len(lines) == 1 and "\t" not in text:
            return self.write({at: lines[0] for at in chosen})
        self.write({(top + r, left + c): value for r, line in enumerate(lines)
                    for c, value in enumerate(line.split("\t"))})

    def find_next(self):
        """Select the next cell of the sheet holding the text, going around."""
        wanted, current = self.field.text().casefold(), self.table.currentIndex()
        found = sorted(at for at, value in self.sheet.cells.items() if wanted and wanted in value.casefold())
        if not found:
            return self.refused(tr("Aucun résultat dans cette feuille."))
        after = [at for at in found if at > (current.row(), current.column())]
        index = self.model.index(*(after or found)[0])
        self.table.setCurrentIndex(index)
        self.table.scrollTo(index)


class SheetEditor(editor.DataEditor):
    def load(self, path):
        return sheets.load(path)

    def parse(self, data):
        return sheets.parse(self.path.suffix, data)

    def make_view(self, file):
        return SheetView(file.book)

    def add_tools(self, row):
        self.resize(1100, 720)
        self.text.refused = self.say

    def about(self):
        kind = self.path.suffix[1:].upper()
        if self.file.book.formulas:
            return (tr("{0} · les formules s’affichent à la place de leur résultat, recalculé à la prochaine "
                    "ouverture dans un tableur. Ce que la grille ne montre pas est conservé.").format(kind))
        book = self.file.book
        separator = {"\t": "tabulation"}.get(book.delimiter, f"« {book.delimiter} »")
        return (tr("{0} · {1} · {2} · séparateur : {3}").format(kind, textfile.ENCODING_NAMES[book.encoding], textfile.NEWLINE_NAMES[book.newline], separator))
