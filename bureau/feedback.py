"""« Signaler un problème ou donner un avis » (Aide).

Nothing here uses the network or writes on its own. The window shows the exact text of the
report; the person copies it, saves it, or opens the project's issue page and pastes it there.
The page is opened without any text in its address, so nothing leaves before they submit it."""
# Path from repository root: bureau/feedback.py
import platform
import re
import sys
import traceback
from collections import deque
from pathlib import Path

from . import version, workspaces
from ._qt import (QApplication, QCheckBox, QComboBox, QDesktopServices, QDialog, QDialogButtonBox, QFileDialog, QLabel,
                  QMessageBox, QPlainTextEdit, QPushButton, Qt, QUrl, QVBoxLayout)
from .i18n import language, tr

ISSUES_URL = "https://github.com/ZachLEws/Bibliotheque_document_reader/issues/new"
PACKAGE = Path(__file__).resolve().parent
ERRORS = deque(maxlen=5)  # this run only, never written to disk

# A path may hold spaces, so what follows its start goes too: to the closing quote if there is
# one, else to the end of the line. Removing too much is the safe side.
_START = r"(?:file:/|[A-Za-z]:[\\/]|\\\\|(?<![\w.])~[\\/]|(?<![\w.:/])/(?=[^\s/]+/)|[^\s\"'«»<>]*\\)"
_QUOTED = re.compile(r"""(["'«<])\s*""" + _START + r"""[^\n"'»>]*""")
_PATH = re.compile(_START + r"""[^\n"»<>]*""")
_EMAIL = re.compile(r"[^\s@<>()\[\],;:\"']+@[^\s@<>()\[\],;:\"']+\.[A-Za-z]{2,}")
_DOCUMENT = re.compile(r"[^\s\"'«»<>()]+\.(?:pdf|docx?|odt|rtf|pptx?|ppsx?|odp|xlsx?|ods|csv|tsv|txt|md|json|zip|7z|rar|"
                       r"png|jpe?g|gif|bmp|webp|tiff?|svg|heic|mp[34]|wav|mov|epub|py|js|ts|java|html?)\b", re.IGNORECASE)


def personal_names():
    """The account, computer and user names of this installation."""
    names = {Path.home().name, platform.node()}
    try:
        names.update(workspaces.users())
    except (OSError, ValueError):
        pass
    return [n for n in names if len(n) >= 3]


def redact(text, names=None):
    """The text without paths, file names, email addresses or the names above."""
    hidden_path, hidden_email = tr("[chemin masqué]"), tr("[courriel masqué]")
    hidden_file, hidden_name = tr("[fichier masqué]"), tr("[nom masqué]")
    text = _EMAIL.sub(hidden_email, text)
    text = _QUOTED.sub(lambda m: m[1] + hidden_path, text)
    text = _PATH.sub(hidden_path, text)
    text = _DOCUMENT.sub(hidden_file, text)
    for name in sorted(personal_names() if names is None else names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", hidden_name, text, flags=re.IGNORECASE)
    return text


def record_error(kind, value, trace):
    """Keep where an unexpected error happened: its type and the places in this application.
    The message is left out on purpose, as it often quotes a file or its text."""
    places = []
    for frame, line in traceback.walk_tb(trace):
        path = Path(frame.f_code.co_filename)
        if path.parent.name == PACKAGE.name:  # frozen builds record relative paths
            places.append(f"{path.name}:{line} {frame.f_code.co_name}")
    ERRORS.append(f"{kind.__name__} ({' > '.join(places[-6:]) or '?'})")


def watch_errors():
    previous = sys.excepthook

    def hook(kind, value, trace):
        record_error(kind, value, trace)
        previous(kind, value, trace)
    sys.excepthook = hook


def diagnostics():
    """(label, value) pairs: versions and switches only, nothing typed or named by a person."""
    from . import cards, modes
    from .config import CFG
    from .indexing import OCR_READY, tesseract_status
    import pymupdf
    from PySide6.QtCore import qVersion
    system = f"macOS {platform.mac_ver()[0]}" if sys.platform == "darwin" else f"{platform.system()} {platform.version()}"
    preset = workspaces.all_spaces().get(workspaces.current(), {}).get("preset", "enseignant")
    yes, no = tr("oui"), tr("non")
    return [
        (tr("Version de l’application"), version.VERSION),
        (tr("Application installée"), yes if getattr(sys, "frozen", False) else no),
        (tr("Système"), f"{system} ({platform.machine()})"),
        ("Python / Qt / PyMuPDF", f"{platform.python_version()} / {qVersion()} / {pymupdf.VersionBind}"),
        (tr("Langue"), language()),
        (tr("Mode d’interface"), modes.CURRENT["mode"]),
        (tr("Type d’espace"), preset if preset in workspaces.PRESETS else "custom"),  # never its chosen name
        (tr("OCR activé"), yes if CFG["ocr"] else no),
        ("Tesseract", yes if tesseract_status() == OCR_READY else no),
        ("LibreOffice", yes if cards.find_office() else no),
        (tr("Erreurs depuis le démarrage"), " ; ".join(ERRORS) or tr("aucune")),
    ]


def report(kind, message, details=()):
    """The whole text that would be shared."""
    lines = [tr("Type : {0}").format(kind), "", redact(message.strip())]
    if details:
        lines += ["", tr("Informations techniques")]
        lines += [f"- {label} : {value}" for label, value in details]
    return "\n".join(lines) + "\n"


def dialog(parent=None):
    window = QDialog(parent)
    window.setWindowTitle(tr("Signaler un problème ou donner un avis"))
    window.resize(640, 620)
    layout = QVBoxLayout(window)
    layout.addWidget(QLabel(tr("Rien n’est envoyé par l’application. Les chemins, noms de fichiers, courriels et noms "
                               "d’utilisateur sont masqués, mais relis l’aperçu : un nom d’élève ou un extrait de "
                               "document que tu écris ne peut pas être reconnu."), wordWrap=True))
    kind = QComboBox()
    kind.setAccessibleName(tr("Type de message"))
    kind.addItems([tr("Problème"), tr("Suggestion"), tr("Autre avis")])
    layout.addWidget(kind)
    described = QLabel(tr("&Ton message :"))
    message = QPlainTextEdit(tabChangesFocus=True)
    message.setObjectName("message")
    described.setBuddy(message)
    layout.addWidget(described)
    layout.addWidget(message)
    attach = QCheckBox(tr("&Joindre des informations techniques (versions et réglages)"))
    layout.addWidget(attach)
    shown = QLabel(tr("&Aperçu : exactement ce qui sera partagé"))
    preview = QPlainTextEdit(readOnly=True, tabChangesFocus=True)
    preview.setObjectName("preview")
    preview.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    shown.setBuddy(preview)
    layout.addWidget(shown)
    layout.addWidget(preview)
    layout.addWidget(QLabel(tr("La page de signalement est publique et demande un compte GitHub."), wordWrap=True))
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText(tr("Fermer"))
    copy = QPushButton(tr("&Copier"), autoDefault=False)
    save = QPushButton(tr("&Enregistrer…"), autoDefault=False)
    page = QPushButton(tr("Copier et &ouvrir la page"), autoDefault=False)
    for name, button in (("copy", copy), ("save", save), ("page", page)):
        button.setObjectName(name)
        buttons.addButton(button, QDialogButtonBox.ActionRole)
    layout.addWidget(buttons)
    buttons.rejected.connect(window.reject)

    def update():
        written = bool(message.toPlainText().strip())
        preview.setPlainText(report(kind.currentText(), message.toPlainText(), diagnostics() if attach.isChecked() else ()))
        for button in (copy, save, page):
            button.setEnabled(written)

    def to_clipboard():
        QApplication.clipboard().setText(preview.toPlainText())

    def to_file():
        target = QFileDialog.getSaveFileName(window, tr("Enregistrer"), "rapport-bibliotheque.txt", "TXT (*.txt)")[0]
        if target:
            try:
                Path(target).write_text(preview.toPlainText(), encoding="utf-8")
            except OSError as error:
                QMessageBox.warning(window, tr("Enregistrer"), str(error))

    def to_page():
        to_clipboard()
        if QDesktopServices.openUrl(QUrl(ISSUES_URL)):
            text = tr("Le texte est copié. Colle-le dans la page, relis-le, puis envoie-le.")
        else:
            text = tr("Le texte est copié. Ouvre cette adresse pour le coller :\n{0}").format(ISSUES_URL)
        QMessageBox.information(window, window.windowTitle(), text)

    message.textChanged.connect(update)
    kind.currentIndexChanged.connect(update)
    attach.toggled.connect(update)
    copy.clicked.connect(to_clipboard)
    save.clicked.connect(to_file)
    page.clicked.connect(to_page)
    update()
    message.setFocus()
    return window


def show(parent=None):
    window = dialog(parent)
    window.exec()
    window.deleteLater()
