"""A small editor for code, plain text, Markdown, CSV and JSON: the viewer of the previews,
made writable, with indentation, safe saving and recovery of unsaved text."""
# Path from repository root: bureau/editor.py
import os
from pathlib import Path

from . import codeview, highlight, textfile
from .config import keys, style_font
from ._qt import (QDesktopServices, QDialog, QEvent, QFileDialog, QHBoxLayout, QKeySequence, QLabel, QMessageBox,
                  QPushButton, QShortcut, QStandardPaths, QTextCursor, QTimer, QUrl, QVBoxLayout, Qt)

RECOLOR, DRAFT, WATCH = 300, 2000, 2000  # milliseconds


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
        file = textfile.load(path)
        language = highlight.language_of(file.path, file.text)
        self.view = codeview.CodeView(file.text, language, EditArea)
        self.text = self.view.editor
        if self.text.raw() != file.text:
            self.view.deleteLater()
            raise textfile.NotEditable("Ce fichier contient des caractères que l’éditeur ne sait pas conserver.")
        self.file, self.saved, self.root = file, saved, Path(recovery or backup_root())
        self.closed, self.kept_draft, self.stamp = False, False, self.disk_stamp()  # kept_draft: by this window
        self.text.tabular = file.path.suffix.lower() in (".csv", ".tsv")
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
                ("save", "Enregistrer", self.save, QKeySequence(QKeySequence.Save)),
                ("save_as", "Enregistrer sous…", self.save_as, QKeySequence("Ctrl+Shift+S")),
                ("undo", "Annuler", self.text.undo, QKeySequence(QKeySequence.Undo)),
                ("redo", "Rétablir", self.text.redo, QKeySequence(QKeySequence.Redo)),
                ("copies", "Copies de sauvegarde", self.show_copies, None),
                ("close", "Fermer", self.close, None)):
            button = self.buttons[key] = QPushButton(label, autoDefault=False)
            button.clicked.connect(lambda _, a=run: a())
            if shortcut:
                button.setToolTip(shortcut.toString(QKeySequence.NativeText))
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        for shortcut, run in ((QKeySequence(QKeySequence.Save), self.save), (QKeySequence("Ctrl+Shift+S"), self.save_as),
                              (keys("close"), self.close)):
            QShortcut(shortcut, self, run)
        self.buttons["undo"].setEnabled(False)
        self.buttons["redo"].setEnabled(False)
        self.text.undoAvailable.connect(self.buttons["undo"].setEnabled)
        self.text.redoAvailable.connect(self.buttons["redo"].setEnabled)

        self.banner = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.reload_button = QPushButton("Recharger", autoDefault=False)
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

        self.colored = file.text
        self.recolor_delay = QTimer(self, singleShot=True, interval=RECOLOR, timeout=self.recolor)
        self.draft_delay = QTimer(self, singleShot=True, interval=DRAFT, timeout=self.keep_draft)
        self.watch = QTimer(self, interval=WATCH, timeout=self.check_disk)
        self.watch.start()
        self.text.textChanged.connect(self.changed)
        self.text.modificationChanged.connect(lambda _: self.show_name())
        self.show_name()
        self.say(self.about())
        self.text.setFocus()

    # ------------------------------------------------------------ what is shown

    @property
    def path(self):
        return self.file.path

    def modified(self):
        return self.text.document().isModified()

    def about(self):
        endings = "fins de ligne mélangées, conservées" if self.file.mixed else textfile.NEWLINE_NAMES[self.file.newline]
        indent = "tabulations" if self.text.unit == "\t" else f"{len(self.text.unit)} espaces"
        return f"{textfile.ENCODING_NAMES[self.file.encoding]} · {endings} · indentation : {indent}"

    def say(self, message):
        self.status.setText(message)

    def show_name(self):
        star = "● " if self.modified() else ""
        self.setWindowTitle(f"{star}{self.path.name} — Modifier")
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
            textfile.save_draft(self.root, self.path, self.text.raw(), self.file.digest)
            self.kept_draft = True
        except OSError as error:
            self.say(f"Copie de récupération impossible : {error}")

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
        answer = ask(self, "Récupération", "Des modifications non enregistrées de ce fichier ont été retrouvées. "
                     "Les reprendre ?\nSinon, elles sont rangées avec les copies de sauvegarde.",
                     (("yes", "Reprendre", QMessageBox.AcceptRole), ("no", "Ne pas reprendre", QMessageBox.RejectRole)))
        if answer != "yes":
            try:
                textfile.backup(self.root, self.path, text.encode("utf-8", "replace"), "abandon")
            except OSError as error:
                return self.say(f"Copie impossible, récupération conservée : {error}")
            return textfile.drop_draft(self.root, self.path)
        self.kept_draft = True
        cursor = self.text.textCursor()
        cursor.select(QTextCursor.Document)
        cursor.insertText(text)  # Undo goes back to what the file holds
        self.file.digest = base  # if the file changed since, saving asks first
        self.say("Modifications récupérées : enregistre pour les conserver.")

    def show_copies(self):
        folder = textfile.folder_for(self.root, self.path)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return self.say(f"Dossier des copies inaccessible : {error}")
        self.say(f"Copies de sauvegarde : {folder}")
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
        self.banner.setText("⚠ Ce fichier a été supprimé ou déplacé par un autre programme." if stamp is None else
                            "⚠ Ce fichier a été modifié par un autre programme.")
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
                self, "Recharger", "Recharger efface tes modifications non enregistrées.",
                (("reload", "Recharger", QMessageBox.DestructiveRole), ("cancel", "Annuler", QMessageBox.RejectRole))
                ) != "reload":
            return False
        try:
            file = textfile.load(self.path)
            if self.modified():
                textfile.backup(self.root, self.path, self.text.raw().encode("utf-8", "replace"), "abandon")
        except (textfile.NotEditable, OSError) as error:
            QMessageBox.warning(self, "Recharger", str(error))
            return False
        self.file, self.colored = file, None
        self.text.setPlainText(file.text)  # also empties the undo history
        self.text.document().setModified(False)
        self.forget_draft()
        self.settle()
        self.show_name()
        self.say("Rechargé. " + self.about())
        return True

    # ------------------------------------------------------------ saving

    def encoded(self, text):
        """(bytes, encoding) to write, or None if the user gave up."""
        try:
            return self.file.encode(text), self.file.encoding
        except UnicodeEncodeError:
            pass
        name = textfile.ENCODING_NAMES[self.file.encoding]
        if ask(self, "Encodage", f"Certains caractères n’existent pas en {name}. Enregistrer ce fichier en UTF-8 ?",
               (("utf8", "Enregistrer en UTF-8", QMessageBox.AcceptRole),
                ("cancel", "Annuler", QMessageBox.RejectRole))) != "utf8":
            return None
        try:
            return self.file.encode(text, "utf-8"), "utf-8"
        except UnicodeEncodeError as error:  # half of a character pair
            QMessageBox.warning(self, "Encodage", str(error))
            return None

    def write(self, target, data, old):
        """Keep a copy of old, then replace the target. Returns the copy, "" if there was
        nothing to keep, None if nothing was written."""
        copy = ""
        if old is not None and old != data:
            try:
                copy = textfile.backup(self.root, target, old)
            except OSError as error:
                if ask(self, "Copie de sauvegarde", f"Impossible de garder une copie de l’ancienne version.\n{error}",
                       (("write", "Enregistrer sans copie", QMessageBox.DestructiveRole),
                        ("cancel", "Annuler", QMessageBox.RejectRole))) != "write":
                    return None
        try:
            textfile.write_atomic(target, data)
        except OSError as error:
            QMessageBox.warning(self, "Enregistrement impossible",
                                f"Le fichier n’a pas été modifié. Essaie « Enregistrer sous… ».\n{error}")
            return None
        return copy

    def save(self):
        """True if the file now holds the text."""
        try:
            old = textfile.read_bytes(self.path)
        except OSError as error:
            QMessageBox.warning(self, "Enregistrement impossible", f"{error}\nEssaie « Enregistrer sous… ».")
            return False
        outside = old is None or textfile.digest(old) != self.file.digest
        if not outside and not self.modified():
            return True
        if outside:
            gone = old is None
            choices = [("overwrite", "Recréer le fichier" if gone else "Écraser", QMessageBox.DestructiveRole),
                       ("save_as", "Enregistrer sous…", QMessageBox.ActionRole)]
            if not gone:
                choices.append(("reload", "Recharger", QMessageBox.ActionRole))
            choices.append(("cancel", "Annuler", QMessageBox.RejectRole))
            answer = ask(self, "Conflit", "Ce fichier a été supprimé ou déplacé depuis son ouverture." if gone else
                         "Ce fichier a été modifié par un autre programme depuis son ouverture.\n"
                         "La version remplacée (la sienne si tu écrases, la tienne si tu recharges) est gardée "
                         "dans les copies de sauvegarde.", choices)
            if answer == "save_as":
                return self.save_as()
            if answer == "reload":
                self.reload(asking=False)  # the unsaved text goes to the copies
                return False
            if answer != "overwrite":
                return False
        made = self.encoded(self.text.raw())
        if made is None:
            return False
        copy = self.write(self.path, made[0], old)
        if copy is None:
            return False
        self.done_saving(self.path, *made, copy)
        return True

    def save_as(self):
        """Write to another file, which becomes the one being edited."""
        name, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", str(self.path))
        if not name:
            return False
        target = Path(name).resolve()
        if target == self.path:
            return self.save()
        made = self.encoded(self.text.raw())
        if made is None:
            return False
        try:
            old = textfile.read_bytes(target)
        except OSError as error:
            QMessageBox.warning(self, "Enregistrement impossible", str(error))
            return False
        copy = self.write(target, made[0], old)
        if copy is None:
            return False
        self.done_saving(target, *made, copy)
        return True

    def done_saving(self, target, data, encoding, copy):
        self.forget_draft()  # under the former name
        text = self.text.raw()
        if self.file.mixed or target != self.path:
            self.file = textfile.load(target)
        self.file.text, self.file.encoding, self.file.digest = text, encoding, textfile.digest(data)
        self.text.document().setModified(False)
        self.settle()
        self.show_name()
        self.say(f"Enregistré. Version précédente : {copy}" if copy else "Enregistré.")
        if self.saved:
            self.saved(target)

    # ------------------------------------------------------------ closing

    def confirm(self):
        """True if the window may close: nothing to lose, saved, or given up on purpose."""
        if not self.modified():
            return True
        answer = ask(self, "Modifications non enregistrées", f"Enregistrer les modifications de « {self.path.name} » ?",
                     (("save", "Enregistrer", QMessageBox.AcceptRole),
                      ("save_as", "Enregistrer sous…", QMessageBox.ActionRole),
                      ("discard", "Ne pas enregistrer", QMessageBox.DestructiveRole),
                      ("cancel", "Annuler", QMessageBox.RejectRole)))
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
