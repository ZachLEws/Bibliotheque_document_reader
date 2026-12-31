"""A small editor for code, plain text, Markdown, CSV and JSON: the viewer of the previews,
made writable, with indentation, safe saving and recovery of unsaved text."""
# Path from repository root: bureau/editor.py
import base64
import os
from pathlib import Path

from . import codeview, highlight, textfile
from .config import keys, style_font
from ._qt import (QDesktopServices, QDialog, QEvent, QFileDialog, QHBoxLayout, QKeySequence, QLabel, QMessageBox,
                  QPushButton, QShortcut, QStandardPaths, QTextCursor, QTimer, QUrl, QVBoxLayout, QWidget, Qt, Signal)
from .i18n import tr
from .access import announce, leave_editor

RECOLOR, DRAFT, WATCH = 300, 2000, 2000  # milliseconds
HISTORY, HISTORY_BYTES = 100, 100 * 1024 ** 2  # of the states a DataView can undo


def backup_root():
    """Outside the library and the cache, which may be emptied at any time."""
    return Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)) / "editeur"


def ask(parent, title, text, choices):
    """The key of the button clicked, None if the box was closed. choices: (key, label, role)."""
    box = QMessageBox(QMessageBox.Warning, title, text, QMessageBox.NoButton, parent)
    box.setTextFormat(Qt.PlainText)
    buttons = {box.addButton(label, role): key for key, label, role in choices}
    box.exec()
    return buttons.get(box.clickedButton())


class EditArea(codeview.CodeEdit):
    """CodeEdit that can be typed in: Tab and Shift+Tab indent, Enter keeps the indentation."""
    def __init__(self, text, language):
        super().__init__(text, language)
        self.unit = textfile.indent_unit(text, language)
        self.tabular = False  # in CSV and TSV, Tab is a character of the data
        self.setReadOnly(False)
        self.setTextInteractionFlags(Qt.TextEditorInteraction)

    def raw(self):
        """The text as typed. toPlainText() would turn non-breaking spaces into spaces."""
        return self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")

    def keyPressEvent(self, event):
        if leave_editor(self, event):
            return
        key, modifiers = event.key(), event.modifiers()
        if key in (Qt.Key_Return, Qt.Key_Enter):  # Shift+Enter too: Qt would insert U+2028
            return self.new_line()
        if key == Qt.Key_Backtab or key == Qt.Key_Tab and modifiers & Qt.ShiftModifier:
            return self.shift_lines(False)
        if key == Qt.Key_Tab and not modifiers & Qt.ControlModifier:
            return self.tab()
        super().keyPressEvent(event)

    def new_line(self):
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        line = cursor.block().text()
        column = len(line.encode("utf-16-le", "replace")[:2 * cursor.positionInBlock()].decode("utf-16-le", "replace"))
        cursor.insertText("\n" + textfile.next_indent(line, column, self.unit, self.language))
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def tab(self):
        cursor = self.textCursor()
        if self.tabular:
            return cursor.insertText("\t")
        if cursor.hasSelection() and "\u2029" in cursor.selectedText():
            return self.shift_lines(True)
        if self.unit == "\t":
            return cursor.insertText("\t")
        cursor.setPosition(cursor.selectionStart())
        column = cursor.positionInBlock()
        self.textCursor().insertText(" " * (len(self.unit) - column % len(self.unit)))

    def shift_lines(self, right):
        """Indent or unindent every line of the selection, as one step to undo."""
        cursor, document = self.textCursor(), self.document()
        first = document.findBlock(cursor.selectionStart())
        last = document.findBlock(cursor.selectionEnd())
        if last != first and cursor.selectionEnd() == last.position():
            last = last.previous()  # the selection stops before this line
        edit = QTextCursor(document)
        edit.beginEditBlock()
        for number in range(first.blockNumber(), last.blockNumber() + 1):
            block = document.findBlockByNumber(number)
            text = block.text()
            edit.setPosition(block.position())
            if right:
                if text:
                    edit.insertText(self.unit)
                continue
            if text.startswith("\t"):
                size = 1
            else:
                size = min(len(text) - len(text.lstrip(" ")), 4 if self.unit == "\t" else len(self.unit))
            edit.setPosition(block.position() + size, QTextCursor.KeepAnchor)
            edit.removeSelectedText()
        edit.endEditBlock()


class Editor(QDialog):
    """One file being edited. It asks before losing text and before overwriting a change
    made by another program. saved(path) is called after each save."""
    def __init__(self, path, saved=None, recovery=None):
        """Raises textfile.NotEditable."""
        super().__init__(None)
        file = self.load(path)
        self.view = self.make_view(file)
        self.text = self.view.editor
        self.file, self.saved, self.root = file, saved, Path(recovery or backup_root())
        self.closed, self.kept_draft, self.stamp = False, False, self.disk_stamp()  # kept_draft: by this window
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.resize(900, 720)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        self.name = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        style_font(self.name, "title")
        layout.addWidget(self.name)

        row = QHBoxLayout()
        self.buttons = {}
        for key, label, run, shortcut in (
                ("save", tr("Enregistrer"), self.save, QKeySequence(QKeySequence.Save)),
                ("save_as", tr("Enregistrer sous…"), self.save_as, QKeySequence("Ctrl+Shift+S")),
                ("undo", tr("Annuler"), self.text.undo, QKeySequence(QKeySequence.Undo)),
                ("redo", tr("Rétablir"), self.text.redo, QKeySequence(QKeySequence.Redo)),
                ("copies", tr("Copies de sauvegarde"), self.show_copies, None),
                ("close", tr("Fermer"), self.close, None)):
            button = self.buttons[key] = QPushButton(label, autoDefault=False)
            button.clicked.connect(lambda _, a=run: a())
            if shortcut:
                button.setToolTip(shortcut.toString(QKeySequence.NativeText))
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.add_tools(row)
        for shortcut, run in ((QKeySequence(QKeySequence.Save), self.save), (QKeySequence("Ctrl+Shift+S"), self.save_as),
                              (keys("close"), self.close)):
            QShortcut(shortcut, self, run)
        self.buttons["undo"].setEnabled(False)
        self.buttons["redo"].setEnabled(False)
        self.text.undoAvailable.connect(self.buttons["undo"].setEnabled)
        self.text.redoAvailable.connect(self.buttons["redo"].setEnabled)

        self.banner = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.reload_button = QPushButton(tr("Recharger"), autoDefault=False)
        self.reload_button.clicked.connect(lambda _: self.reload())
        warning = QHBoxLayout()
        warning.addWidget(self.banner, 1)
        warning.addWidget(self.reload_button)
        layout.addLayout(warning)
        self.banner.hide()
        self.reload_button.hide()
        layout.addWidget(self.view, 1)
        self.status = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)

        self.recolor_delay = QTimer(self, singleShot=True, interval=RECOLOR, timeout=self.recolor)
        self.draft_delay = QTimer(self, singleShot=True, interval=DRAFT, timeout=self.keep_draft)
        self.watch = QTimer(self, interval=WATCH, timeout=self.check_disk)
        self.watch.start()
        self.text.textChanged.connect(self.changed)
        self.text.modificationChanged.connect(lambda _: self.show_name())
        self.show_name()
        self.say(self.about())
        self.text.setFocus()

    # ------------------------------------------------------------ what a subclass changes

    def load(self, path):
        return textfile.load(path)

    def make_view(self, file):
        view = codeview.CodeView(file.text, highlight.language_of(file.path, file.text), EditArea)
        if view.editor.raw() != file.text:
            view.deleteLater()
            raise textfile.NotEditable(tr("Ce fichier contient des caractères que l’éditeur ne sait pas conserver."))
        view.editor.tabular = file.path.suffix.lower() in (".csv", ".tsv")
        self.colored = file.text
        return view

    def add_tools(self, row):
        """More buttons, after the common ones."""

    def content(self):
        """What is being edited, as encoded() takes it."""
        return self.text.raw()

    def draft_text(self):
        return self.content()

    def draft_bytes(self, text):
        return text.encode("utf-8", "replace")

    def show_file(self, file):
        self.file, self.colored = file, None
        self.text.setPlainText(file.text)  # also empties the undo history

    def restore(self, text):
        cursor = self.text.textCursor()
        cursor.select(QTextCursor.Document)
        cursor.insertText(text)  # Undo goes back to what the file holds

    def target_for(self, name):
        return Path(name).resolve()

    # ------------------------------------------------------------ what is shown

    @property
    def path(self):
        return self.file.path

    def modified(self):
        return self.text.document().isModified()

    def about(self):
        endings = tr("fins de ligne mélangées, conservées") if self.file.mixed else textfile.NEWLINE_NAMES[self.file.newline]
        indent = tr("tabulations") if self.text.unit == "\t" else tr("{0} espaces").format(len(self.text.unit))
        return tr("{0} · {1} · indentation : {2}").format(textfile.ENCODING_NAMES[self.file.encoding], endings, indent)

    def say(self, message):
        self.status.setText(message)
        announce(self.status, message)

    def show_name(self):
        star = "● " if self.modified() else ""
        self.setWindowTitle(tr("{0}{1} — Modifier").format(star, self.path.name))
        self.name.setText(star + self.path.name)
        self.name.setToolTip(str(self.path))
        if not self.modified():
            self.forget_draft()

    def changed(self):
        self.recolor_delay.start()
        if self.modified():
            self.draft_delay.start()

    def recolor(self):
        text = self.text.toPlainText()
        if text != self.colored:  # colouring itself also reports a change
            self.colored = text
            self.text.recolor()

    # ------------------------------------------------------------ recovery

    def keep_draft(self):
        if not self.modified():
            return
        try:
            textfile.save_draft(self.root, self.path, self.draft_text(), self.file.digest)
            self.kept_draft = True
        except (OSError, textfile.NotEditable) as error:
            self.say(tr("Copie de récupération impossible : {0}").format(error))

    def forget_draft(self):
        if self.kept_draft:
            self.draft_delay.stop()
            textfile.drop_draft(self.root, self.path)
            self.kept_draft = False

    def recover(self):
        """Offer the text of an editor that was not closed properly."""
        found = textfile.load_draft(self.root, self.path)
        if not found or found[0] == self.file.text:
            return textfile.drop_draft(self.root, self.path)
        text, base = found
        answer = ask(self, tr("Récupération"), tr("Des modifications non enregistrées de ce fichier ont été retrouvées. "
                     "Les reprendre ?\nSinon, elles sont rangées avec les copies de sauvegarde."),
                     (("yes", tr("Récupérer"), QMessageBox.AcceptRole), ("no", tr("Ne pas récupérer"), QMessageBox.RejectRole)))
        if answer != "yes":
            try:
                textfile.backup(self.root, self.path, self.draft_bytes(text), "abandon")
            except (OSError, ValueError) as error:
                return self.say(tr("Copie impossible, récupération conservée : {0}").format(error))
            return textfile.drop_draft(self.root, self.path)
        try:
            self.restore(text)
        except (ValueError, textfile.NotEditable) as error:
            return self.say(tr("Récupération illisible, conservée dans les copies : {0}").format(error))
        self.kept_draft = True
        self.file.digest = base  # if the file changed since, saving asks first
        self.say(tr("Modifications récupérées : enregistre pour les conserver."))

    def show_copies(self):
        folder = textfile.folder_for(self.root, self.path)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return self.say(tr("Dossier des copies inaccessible : {0}").format(error))
        self.say(tr("Copies de sauvegarde : {0}").format(folder))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------ changes made elsewhere

    def disk_stamp(self):
        try:
            info = os.stat(self.file.path)
        except OSError:
            return None
        return info.st_mtime_ns, info.st_size

    def disk_changed(self):
        try:
            data = textfile.read_bytes(self.path)
        except OSError:
            return False  # locked for a moment
        return data is None or textfile.digest(data) != self.file.digest

    def check_disk(self):
        stamp = self.disk_stamp()
        if stamp == self.stamp:
            return
        self.stamp = stamp
        changed = self.disk_changed()
        self.banner.setText(tr("⚠ Ce fichier a été supprimé ou déplacé par un autre programme.") if stamp is None else
                            tr("⚠ Ce fichier a été modifié par un autre programme."))
        self.banner.setVisible(changed)
        self.reload_button.setVisible(changed and stamp is not None)

    def settle(self):
        """The text and the file agree again."""
        self.stamp = self.disk_stamp()
        self.banner.hide()
        self.reload_button.hide()

    def reload(self, asking=True):
        """Replace the text by what the file now holds. True if it was done."""
        if asking and self.modified() and ask(
                self, tr("Recharger"), tr("Recharger efface tes modifications non enregistrées."),
                (("reload", tr("Recharger"), QMessageBox.DestructiveRole), ("cancel", tr("Annuler"), QMessageBox.RejectRole))
                ) != "reload":
            return False
        try:
            file = self.load(self.path)
            if self.modified():
                textfile.backup(self.root, self.path, self.draft_bytes(self.draft_text()), "abandon")
        except (textfile.NotEditable, OSError) as error:
            QMessageBox.warning(self, tr("Recharger"), str(error))
            return False
        self.show_file(file)
        self.text.document().setModified(False)
        self.forget_draft()
        self.settle()
        self.show_name()
        self.say(tr("Rechargé. ") + self.about())
        return True

    # ------------------------------------------------------------ saving

    def encoded(self, text):
        """(bytes, encoding) to write, or None if the user gave up."""
        try:
            return self.file.encode(text), self.file.encoding
        except UnicodeEncodeError:
            pass
        name = textfile.ENCODING_NAMES[self.file.encoding]
        if ask(self, tr("Encodage"), tr("Certains caractères n’existent pas en {0}. Enregistrer ce fichier en UTF-8 ?").format(name),
               (("utf8", tr("Enregistrer en UTF-8"), QMessageBox.AcceptRole),
                ("cancel", tr("Annuler"), QMessageBox.RejectRole))) != "utf8":
            return None
        try:
            return self.file.encode(text, "utf-8"), "utf-8"
        except UnicodeEncodeError as error:  # half of a character pair
            QMessageBox.warning(self, tr("Encodage"), str(error))
            return None

    def write(self, target, data, old):
        """Keep a copy of old, then replace the target. Returns the copy, "" if there was
        nothing to keep, None if nothing was written."""
        copy = ""
        if old is not None and old != data:
            try:
                copy = textfile.backup(self.root, target, old)
            except OSError as error:
                if ask(self, tr("Copie de sauvegarde"), tr("Impossible de garder une copie de l’ancienne version.\n{0}").format(error),
                       (("write", tr("Enregistrer sans copie"), QMessageBox.DestructiveRole),
                        ("cancel", tr("Annuler"), QMessageBox.RejectRole))) != "write":
                    return None
        try:
            textfile.write_atomic(target, data)
        except OSError as error:
            QMessageBox.warning(self, tr("Enregistrement impossible"),
                                tr("Le fichier n’a pas été modifié. Essaie « Enregistrer sous… ».\n{0}").format(error))
            return None
        return copy

    def save(self):
        """True if the file now holds the text."""
        try:
            old = textfile.read_bytes(self.path)
        except OSError as error:
            QMessageBox.warning(self, tr("Enregistrement impossible"), tr("{0}\nEssaie « Enregistrer sous… ».").format(error))
            return False
        outside = old is None or textfile.digest(old) != self.file.digest
        if not outside and not self.modified():
            return True
        if outside:
            gone = old is None
            choices = [("overwrite", tr("Recréer le fichier") if gone else tr("Écraser"), QMessageBox.DestructiveRole),
                       ("save_as", tr("Enregistrer sous…"), QMessageBox.ActionRole)]
            if not gone:
                choices.append(("reload", tr("Recharger"), QMessageBox.ActionRole))
            choices.append(("cancel", tr("Annuler"), QMessageBox.RejectRole))
            answer = ask(self, tr("Conflit"), tr("Ce fichier a été supprimé ou déplacé depuis son ouverture.") if gone else
                         tr("Ce fichier a été modifié par un autre programme depuis son ouverture.\n"
                         "La version remplacée (la sienne si tu écrases, la tienne si tu recharges) est gardée "
                         "dans les copies de sauvegarde."), choices)
            if answer == "save_as":
                return self.save_as()
            if answer == "reload":
                self.reload(asking=False)  # the unsaved text goes to the copies
                return False
            if answer != "overwrite":
                return False
        made = self.encoded(self.content())
        if made is None:
            return False
        copy = self.write(self.path, made[0], old)
        if copy is None:
            return False
        self.done_saving(self.path, *made, copy)
        return True

    def save_as(self):
        """Write to another file, which becomes the one being edited."""
        name, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer sous"), str(self.path))
        if not name:
            return False
        target = self.target_for(name)
        if target == self.path:
            return self.save()
        made = self.encoded(self.content())
        if made is None:
            return False
        try:
            old = textfile.read_bytes(target)
        except OSError as error:
            QMessageBox.warning(self, tr("Enregistrement impossible"), str(error))
            return False
        copy = self.write(target, made[0], old)
        if copy is None:
            return False
        self.done_saving(target, *made, copy)
        return True

    def done_saving(self, target, data, encoding, copy):
        self.forget_draft()  # under the former name
        self.adopt(target, data, encoding)
        self.text.document().setModified(False)
        self.settle()
        self.show_name()
        self.say(tr("Enregistré. Version précédente : {0}").format(copy) if copy else tr("Enregistré."))
        if self.saved:
            self.saved(target)

    def adopt(self, target, data, encoding):
        """The file at target now holds data, made from the text."""
        text = self.text.raw()
        if self.file.mixed or target != self.path:
            self.file = textfile.load(target)
        self.file.text, self.file.encoding, self.file.digest = text, encoding, textfile.digest(data)

    # ------------------------------------------------------------ closing

    def confirm(self):
        """True if the window may close: nothing to lose, saved, or given up on purpose."""
        if not self.modified():
            return True
        answer = ask(self, tr("Modifications non enregistrées"), tr("Enregistrer les modifications de « {0} » ?").format(self.path.name),
                     (("save", tr("Enregistrer"), QMessageBox.AcceptRole),
                      ("save_as", tr("Enregistrer sous…"), QMessageBox.ActionRole),
                      ("discard", tr("Ne pas enregistrer"), QMessageBox.DestructiveRole),
                      ("cancel", tr("Annuler"), QMessageBox.RejectRole)))
        if answer == "save":
            return self.save()
        if answer == "save_as":
            return self.save_as()
        return answer == "discard"

    def closeEvent(self, event):
        if not self.closed and not self.confirm():
            return event.ignore()
        self.closed = True
        self.watch.stop()
        self.recolor_delay.stop()
        self.forget_draft()
        event.accept()

    def reject(self):
        """Escape asks like the close button. QDialog would hide without asking."""
        self.close()

    def event(self, event):
        if event.type() == QEvent.WindowActivate and hasattr(self, "watch"):
            self.check_disk()
        return super().event(event)


class BinaryEditor(Editor):
    """An editor of a format that is not text: what it edits is the bytes of the file, kept
    for recovery in base 64. load() returns an object with path, digest and text."""
    def draft_bytes(self, text):
        return base64.b64decode(text, validate=True)

    def target_for(self, name):
        """The content stays in its format, whatever the name typed."""
        target = Path(name)
        if target.suffix.lower() != self.path.suffix.lower():
            target = target.with_name(target.name + self.path.suffix)
        return target.resolve()

    def adopt(self, target, data, encoding):
        self.file.path, self.file.digest = target, textfile.digest(data)
        self.file.text = base64.b64encode(data).decode("ascii")


class DataView(QWidget):
    """A view of a file as something else than text (tables, slides). Every change gives the
    bytes of a new file, which are what undo, recovery and saving work on. To the Editor
    around it, it answers like a text area."""
    textChanged = Signal()
    modificationChanged = Signal(bool)
    undoAvailable = Signal(bool)
    redoAvailable = Signal(bool)

    def __init__(self, book):
        super().__init__()
        self.editor = self  # where a CodeView keeps its text area
        self.book, self.data, self.saved = book, book.data, book.data
        self.history, self.future, self.was_modified = [], [], False
        self.refused = lambda reason: None

    def refresh(self):
        raise NotImplementedError

    def commit(self):
        """Take what is still being typed."""

    def pending(self):
        """True if something typed is not yet in data."""
        return False

    def document(self):
        return self

    def isModified(self):
        return self.data != self.saved or self.pending()

    def setModified(self, on):
        if not on:
            self.saved = self.data
        self.tell()

    def tell(self):
        if self.was_modified != self.isModified():
            self.was_modified = self.isModified()
            self.modificationChanged.emit(self.was_modified)
        self.undoAvailable.emit(bool(self.history) or self.pending())
        self.redoAvailable.emit(bool(self.future))

    def open_book(self, book):
        """Start again from a file just read, with nothing to undo."""
        self.book, self.data, self.saved = book, book.data, book.data
        self.history, self.future = [], []
        self.refresh()
        self.tell()

    def show_data(self, data, redraw=True):
        self.data, self.book = data, self.book.reread(data)
        if redraw:
            self.refresh()
        self.tell()
        self.textChanged.emit()

    def apply(self, make, redraw=True):
        """make(book) returns the new bytes. False, with the reason shown, if refused."""
        try:
            data = make(self.book)
        except textfile.NotEditable as reason:
            self.refused(str(reason))
            return False
        if data != self.data:
            self.history.append(self.data)
            while len(self.history) > HISTORY or sum(map(len, self.history)) > HISTORY_BYTES:
                del self.history[0]
            self.future.clear()
            self.show_data(data, redraw)
        return True

    def undo(self):
        self.commit()
        if self.history:
            self.future.append(self.data)
            self.show_data(self.history.pop())

    def redo(self):
        self.commit()
        if self.future:
            self.history.append(self.data)
            self.show_data(self.future.pop())


class DataEditor(BinaryEditor):
    """The editor around a DataView. parse(data) reads the bytes of this format."""
    def parse(self, data):
        raise NotImplementedError

    def recolor(self):
        pass

    def content(self):
        return self.text.data

    def draft_text(self):
        self.text.commit()
        return base64.b64encode(self.content()).decode("ascii")

    def encoded(self, content):
        return content, None

    def show_file(self, file):
        self.file = file
        self.text.open_book(file.book)

    def restore(self, text):
        book = self.parse(self.draft_bytes(text))
        self.text.apply(lambda _: book.data)  # Undo goes back to what the file holds

    def save(self):
        self.text.commit()
        return super().save()

    def save_as(self):
        self.text.commit()
        return super().save_as()

    def confirm(self):
        self.text.commit()
        return super().confirm()

