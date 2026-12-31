"""Distraction-free reading view: the text of one document, with adjustable size and line
spacing, optionally read aloud by a voice of this computer.

The document is only read. Its text is given to local speech engines only."""
# Path from repository root: bureau/reader.py
from PySide6.QtGui import QTextBlockFormat

from . import reading
from .config import keys
from .models import FlowLayout
from .quickview import Markdown
from .windows import restore_geometry, save_geometry
from ._qt import (QApplication, QColor, QComboBox, QDialog, QFont, QFrame, QHBoxLayout, QKeySequence, QLabel, QPoint,
                  QPushButton, QShortcut, QSpinBox, QTextCursor, QTextEdit, QTimer, QVBoxLayout, QWidget, Qt)
from .i18n import tr
from .i18n import decimal

try:
    from PySide6.QtTextToSpeech import QTextToSpeech
except ImportError:
    QTextToSpeech = None

# Engines that speak on this computer. "mock" is silent, "android" may use an online voice.
LOCAL = ("winrt", "sapi", "darwin", "macos", "speechd", "flite")
SPACINGS = (100, 125, 150, 175, 200)
SIZES = (8, 40)


def make_engine(parent):
    """(engine, [(id, label, locale, voice)]) of a local speech engine, or (None, [])."""
    if QTextToSpeech is None:
        return None, []
    for name in LOCAL:
        if name not in QTextToSpeech.availableEngines():
            continue
        engine = QTextToSpeech(name, parent)
        if engine.state() != QTextToSpeech.State.Error:
            locale, voice, voices = engine.locale(), engine.voice(), []
            for other in engine.availableLocales():
                engine.setLocale(other)
                for found in engine.availableVoices():
                    voices.append((f"{other.name()}/{found.name()}",
                                   f"{found.name()} ({other.nativeLanguageName()})", other, found))
            if voices:
                engine.setLocale(locale)
                engine.setVoice(voice)
                return engine, voices
        engine.deleteLater()
    return None, []


def units(text, end):
    """The position Qt gives to text[end]: it counts some characters, such as emoji, twice."""
    return len(text[:end].encode("utf-16-le", "surrogatepass")) // 2


class Reader(QDialog):
    """A window of its own, one per document."""
    def __init__(self, library, doc):
        super().__init__(None)
        self.library, self.key, self.title = library, doc["key"], doc["title"]
        self.settings = library.settings
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(tr("Lecture : {0}").format(doc['title']))
        # anchor: the character to come back to. moving: this code is scrolling, not the user.
        self.number, self.anchor, self.moving, self.scrolled = 0, 0, False, False
        self.speech, self.queue, self.at, self.heard, self.pending = "off", [], 0, False, False
        self.size_points = self.stored("reading_size", self.default_size(), *SIZES)
        self.spacing = self.stored("reading_spacing", 150, SPACINGS[0], SPACINGS[-1])

        def ocr(page):
            row = library.db.execute("SELECT body FROM pages WHERE name = ? AND page = ?",
                                     (self.key, page)).fetchone()
            return row[0] if row else ""
        problem = ""
        try:
            self.document = reading.load(doc["path"], doc["kind"], ocr)
        except reading.Unreadable as reason:
            self.document, problem = None, str(reason)

        self.engine, self.voices = make_engine(self) if self.document else (None, [])
        self.build()
        if not self.document:
            self.notice.setText(problem)
            self.notice.show()
            self.view.hide()
            self.bar.hide()
            self.status.hide()
        else:
            page, at = reading.position(self.settings, self.key)
            self.go(min(page, self.document.pages - 1), at)
        if not restore_geometry(self.settings, self, "reader_geometry"):
            self.resize(900, 850)

    def stored(self, name, default, low, high):
        try:
            return max(low, min(high, int(self.settings.value(name, default))))
        except (ValueError, TypeError):
            return default

    def default_size(self):
        points = QApplication.font().pointSize()
        return (points if points > 0 else 10) + 3

    # --- window -----------------------------------------------------------
    def build(self):
        self.bar = QWidget()
        bar = FlowLayout()
        self.bar.setLayout(bar)

        def button(text, action, tip="", layout=bar):
            widget = QPushButton(text, autoDefault=False, toolTip=tip)
            widget.clicked.connect(lambda _: action())
            layout.addWidget(widget)
            return widget

        self.pager = QWidget()
        row = QHBoxLayout(self.pager)
        row.setContentsMargins(0, 0, 0, 0)
        self.previous = button("◀", lambda: self.turn(-1), tr("Page précédente (Alt+Gauche)"), row)
        pages = self.document.pages if self.document else 1
        self.page = QSpinBox(minimum=1, maximum=max(1, pages), keyboardTracking=False,
                             prefix=tr("Page "), suffix=f" / {pages}")
        self.page.setAccessibleName(tr("Page"))
        self.page.valueChanged.connect(lambda n: n - 1 != self.number and self.go(n - 1))
        row.addWidget(self.page)
        self.next = button("▶", lambda: self.turn(1), tr("Page suivante (Alt+Droite)"), row)
        bar.addWidget(self.pager)
        self.pager.setVisible(pages > 1)

        button("A−", lambda: self.resize_text(-1), tr("Texte plus petit (Ctrl+−)"))
        button("A+", lambda: self.resize_text(1), tr("Texte plus grand (Ctrl++)"))
        self.spacings = QComboBox()
        self.spacings.setAccessibleName(tr("Interligne"))
        for percent in SPACINGS:
            self.spacings.addItem(decimal(tr("Interligne {0:g}").format(percent / 100)), percent)
        self.spacings.setCurrentIndex(max(0, self.spacings.findData(self.spacing)))
        self.spacings.currentIndexChanged.connect(lambda _: self.set_spacing(self.spacings.currentData()))
        bar.addWidget(self.spacings)

        self.play_button = button(tr("Lire à voix haute"), self.play_pause, tr("Lire ou mettre en pause (Ctrl+L)"))
        self.stop_button = button(tr("Arrêter"), self.stop)
        self.stop_button.setEnabled(False)
        self.voice = QComboBox()
        self.voice.setAccessibleName(tr("Voix"))
        for name, text, _, _ in self.voices:
            self.voice.addItem(text, name)
        bar.addWidget(self.voice)
        button(tr("Plein écran"), self.full_screen, tr("F11 ; Échap pour revenir"))

        self.notice = QLabel(wordWrap=True, textFormat=Qt.PlainText, alignment=Qt.AlignTop)
        self.notice.hide()
        self.view = Markdown("")  # loads nothing and follows no link
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.view.setAccessibleName(tr("Texte du document"))
        self.view.document().setDocumentMargin(24)
        self.view.viewport().installEventFilter(self)
        self.view.cursorPositionChanged.connect(self.note_cursor)
        self.view.verticalScrollBar().actionTriggered.connect(self.user_scrolled)
        self.status = QLabel(wordWrap=True, textFormat=Qt.PlainText)

        middle = QHBoxLayout()
        middle.addStretch(1)
        middle.addWidget(self.view, 100)
        middle.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(self.bar)
        layout.addWidget(self.notice)
        layout.addLayout(middle, 1)
        layout.addWidget(self.status)
        self.apply_font()

        self.saver = QTimer(self, interval=800, singleShot=True, timeout=self.save)
        if self.engine:
            saved = self.voice.findData(self.settings.value("reading_voice", ""))
            current = f"{self.engine.locale().name()}/{self.engine.voice().name()}"
            self.voice.setCurrentIndex(saved if saved >= 0 else max(0, self.voice.findData(current)))
            self.choose_voice()
            self.voice.currentIndexChanged.connect(lambda _: self.choose_voice())
            self.engine.stateChanged.connect(self.speech_state)
            self.engine.errorOccurred.connect(lambda _, text: self.speech_failed(text))
        else:
            for widget in (self.play_button, self.stop_button, self.voice):
                widget.setEnabled(False)
            self.voice.hide()
            self.status.setText(tr("Lecture à voix haute indisponible : aucune voix locale sur cet ordinateur. "
                                "La lecture à l’écran fonctionne normalement."))

        for shortcuts, action in (((keys("close"),), self.close),
                                  (("Ctrl++", "Ctrl+="), lambda: self.resize_text(1)),
                                  (("Ctrl+-",), lambda: self.resize_text(-1)),
                                  (("Alt+Left",), lambda: self.turn(-1)), (("Alt+Right",), lambda: self.turn(1)),
                                  (("Ctrl+L",), self.play_pause), (("F11",), self.full_screen)):
            for shortcut in shortcuts:
                QShortcut(QKeySequence(shortcut), self, action)
        self.view.setFocus()

    def full_screen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.isFullScreen():
            return self.showNormal()
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if event.type() == event.Type.Wheel and event.modifiers() & Qt.ControlModifier:
            self.resize_text(1 if event.angleDelta().y() > 0 else -1)
            return True
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.restore)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.restore)

    # --- look -------------------------------------------------------------
    def apply_font(self):
        font = QFont(QApplication.font())
        font.setPointSize(self.size_points)
        self.view.setFont(font)
        self.view.setMaximumWidth(self.size_points * 62)  # lines stay short enough to follow
        self.apply_spacing()

    def apply_spacing(self):
        moving, self.moving = self.moving, True
        block = QTextBlockFormat()
        block.setLineHeight(self.spacing, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor = QTextCursor(self.view.document())
        cursor.select(QTextCursor.Document)
        cursor.mergeBlockFormat(block)
        self.moving = moving

    def resize_text(self, step):
        self.catch_up()
        self.size_points = max(SIZES[0], min(SIZES[1], self.size_points + step))
        self.settings.setValue("reading_size", self.size_points)
        self.apply_font()
        self.restore()

    def set_spacing(self, percent):
        self.catch_up()
        self.spacing = percent
        self.settings.setValue("reading_spacing", percent)
        self.apply_spacing()
        self.restore()

    # --- position ---------------------------------------------------------
    def go(self, number, at=0, speaking=False):
        """Show a page at a character. speaking: the voice is turning the page itself."""
        if not self.document or not 0 <= number < self.document.pages:
            return
        if not speaking:
            self.stop()
        text = self.document.page(number)
        self.moving, self.number, self.scrolled = True, number, False
        self.view.setExtraSelections([])
        if self.document.markdown:
            self.view.document().setMarkdown(text, self.view.document().MarkdownFeature.MarkdownNoHTML)
        else:
            self.view.setPlainText(text)
        self.apply_spacing()
        self.anchor = max(0, min(at, self.view.document().characterCount() - 1))
        self.page.blockSignals(True)
        self.page.setValue(number + 1)
        self.page.blockSignals(False)
        self.previous.setEnabled(number > 0)
        self.next.setEnabled(number < self.document.pages - 1)
        note = self.document.note if text else tr("Cette page ne contient aucun texte à lire (image ou page blanche).")
        self.notice.setText(note)
        self.notice.setVisible(bool(note))
        self.restore()
        self.moving = False
        self.save()

    def turn(self, by):
        self.go(self.number + by)

    def restore(self):
        """Scroll so that the line holding the anchor is at the top."""
        if not self.document:
            return
        moving, self.moving = self.moving, True
        cursor = QTextCursor(self.view.document())
        cursor.setPosition(min(self.anchor, self.view.document().characterCount() - 1))
        self.view.setTextCursor(cursor)
        self.view.document().documentLayout().documentSize()  # lay the whole page out first
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.value() + self.view.cursorRect(cursor).top() if self.anchor else 0)
        self.moving = moving

    def top(self):
        return self.view.cursorForPosition(QPoint(0, 2)).position()

    def user_scrolled(self, _):
        self.scrolled = True
        QTimer.singleShot(0, self, self.catch_up)  # the bar has not moved yet

    def catch_up(self):
        """Take the line now at the top as the place to come back to."""
        if self.scrolled:
            self.scrolled = False
            self.anchor = self.top()
            self.saver.start()

    def note_cursor(self):
        if not self.moving:  # a click or the keyboard: read and resume from there
            self.anchor, self.scrolled = self.view.textCursor().position(), False
            self.saver.start()

    def save(self):
        if self.document:
            self.catch_up()
            reading.remember(self.settings, self.key, self.number, self.anchor)

    # --- speech -----------------------------------------------------------
    def choose_voice(self):
        for name, _, locale, voice in self.voices:
            if name == self.voice.currentData():
                was = self.speech
                if was != "off":  # the sentence starts again with the new voice
                    self.heard, self.pending = False, True
                    self.engine.stop()
                self.engine.setLocale(locale)
                self.engine.setVoice(voice)
                self.settings.setValue("reading_voice", name)
                if was == "on":
                    self.say()

    def chunks(self):
        """(start, end, text) of the sentences of the page shown, in Qt positions."""
        out, block = [], self.view.document().begin()
        while block.isValid():
            text = block.text().replace("\ufffc", " ").replace("\u2028", " ")  # pictures, line breaks
            for a, b in reading.sentences(text):
                a = b - len(text[a:b].lstrip())  # the space before a sentence is not part of it
                out.append((block.position() + units(text, a), block.position() + units(text, b), text[a:b].strip()))
            block = block.next()
        return out

    def play_pause(self):
        if not self.engine or not self.document:
            return
        if self.speech == "off":
            self.catch_up()
            self.queue = self.chunks()
            self.at = next((n for n, (_, end, _) in enumerate(self.queue) if end > self.anchor), len(self.queue))
            self.speech = "on"
            self.status.setText("")
            self.say()
        elif self.speech == "on":
            self.speech = "paused"
            if self.engine.engineCapabilities() & QTextToSpeech.Capability.PauseResume:
                self.engine.pause()
            else:  # the sentence starts again on resume
                self.heard, self.pending = False, True
                self.engine.stop()
        else:
            self.speech = "on"
            if self.pending:
                self.say()
            else:
                self.engine.resume()
        self.speech_buttons()

    def say(self):
        """Speak the current sentence, turning to the next page with text when this one ends."""
        self.pending = False
        while self.at >= len(self.queue):
            following = next((n for n in range(self.number + 1, self.document.pages) if self.document.page(n)), None)
            if following is None:
                self.stop()
                self.status.setText(tr("Fin du document."))
                return
            self.go(following, speaking=True)
            self.queue, self.at = self.chunks(), 0
        start, end, text = self.queue[self.at]
        self.highlight(start, end)
        self.anchor = start
        self.save()
        self.heard = False  # a "ready" left over from a sentence stopped earlier is not this one's end
        self.engine.say(text)

    def highlight(self, start, end):
        cursor = QTextCursor(self.view.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        mark = QTextEdit.ExtraSelection()
        mark.cursor = cursor
        mark.format.setBackground(QColor(255, 213, 0, 90))
        self.view.setExtraSelections([mark])
        moving, self.moving = self.moving, True
        cursor.setPosition(start)
        self.view.setTextCursor(cursor)
        self.view.ensureCursorVisible()
        self.moving = moving

    def speech_state(self, state):
        if state == QTextToSpeech.State.Speaking:
            self.heard = True
            if self.speech == "paused":  # asked before the voice had started
                self.engine.pause()
        elif state == QTextToSpeech.State.Ready and self.heard and self.speech != "off":
            self.heard = False
            self.at += 1
            if self.speech == "paused":
                self.pending = True
            else:
                self.say()
        elif state == QTextToSpeech.State.Error:
            self.speech_failed(self.engine.errorString())

    def speech_failed(self, reason):
        self.stop()
        self.status.setText(tr("La lecture à voix haute a échoué : {0}").format(reason or tr('voix indisponible')))

    def stop(self):
        if self.speech == "off":
            return
        self.speech, self.heard, self.pending = "off", False, False
        self.engine.stop()
        self.view.setExtraSelections([])
        self.speech_buttons()

    def speech_buttons(self):
        self.play_button.setText({"off": tr("Lire à voix haute"), "on": tr("Pause"), "paused": tr("Reprendre")}[self.speech])
        self.stop_button.setEnabled(self.speech != "off")

    def done(self, result):
        if self.library.readers.get(self.key) is self:
            del self.library.readers[self.key]
            self.stop()
            self.saver.stop()
            self.save()
            save_geometry(self.settings, self, "reader_geometry")
            if self.document:
                self.document.close()
        super().done(result)
