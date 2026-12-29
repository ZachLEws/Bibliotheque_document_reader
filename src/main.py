#!/usr/bin/env python3
"""Desktop library for bibliothèque/ + index.json.

  pip install PySide6 pymupdf rapidfuzz
  python bureau.py
"""
import hashlib, json, os, multiprocessing, re, shutil, sqlite3, sys, time, unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from resource_path import resource_path

MAC = sys.platform == "darwin"
CMD = "⌘" if MAC else "Ctrl+"
if "TESSDATA_PREFIX" not in os.environ:
    for folder in (r"C:\Program Files\Tesseract-OCR\tessdata", "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata"):
        if os.path.isdir(folder):
            os.environ["TESSDATA_PREFIX"] = folder
            break
import pymupdf
from rapidfuzz import fuzz, process
from PySide6.QtCore import Qt, QFile, QBuffer, QByteArray, QIODevice, QPoint, QEvent, QItemSelectionModel, QPointF, QRect, QSettings, QSize, QStandardPaths, QTimer, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QFontMetrics, QIcon, QImage, QPageLayout, QPageRanges, QPalette, QKeySequence, QPainter,
                           QPainterPath, QPixmap, QShortcut, QStandardItem, QStandardItemModel)
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QPlainTextEdit, QKeySequenceEdit, QColorDialog, QListWidgetItem, QGridLayout, QCheckBox, QFormLayout, QTabWidget, QLayout, QListWidget, QSplitter, QScrollArea, QSpinBox, QHBoxLayout, QInputDialog, QProgressBar, QProgressDialog, QLineEdit, QListView,
                               QLabel, QMenu, QMessageBox, QPushButton, QSlider, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

# (tab, key, label, default, choices): bool, (min, max), [(text, value)] or "folder"
SETTINGS = [
    ("Apparence", "theme", "Thème", "system", "theme"),
    ("Apparence", "light_scheme", "Schéma quand l’ordinateur est clair", "Clair", "scheme"),
    ("Apparence", "dark_scheme", "Schéma quand l’ordinateur est sombre", "Sombre", "scheme"),
    ("Apparence", "schemes", "Couleurs", {}, "editor"),
    ("Texte", "font", "Police", "", "font"),
    ("Texte", "bold", "Catégories en gras", True, bool),
    ("Texte", "titles", "Titres sous les vignettes", True, bool),
    ("Texte", "lines", "Lignes par titre", 2, (1, 3)),
    ("Barre d’outils", "buttons", "Boutons (cocher et glisser)",
     ["panel", "clear", "expand", "collapse", "print", "export", "plist", "backup", "dark", "settings", "size"], "buttons"),
    ("Catégories", "categories", "Catégories et matières", {}, "categories"),
    ("Raccourcis", "shortcuts", "Raccourcis", {}, "shortcuts"),
    ("Démarrage", "restore_search", "Rouvrir la dernière recherche et les filtres", True, bool),
    ("Démarrage", "sections", "Catégories à l’ouverture", "restore",
     [("Comme à la fermeture", "restore"), ("Toutes fermées", "closed"), ("Toutes ouvertes", "open")]),
    ("Apparence", "size", "Taille des vignettes", 165, (100, 300)),
    ("Texte", "text", "Taille du texte (0 = système)", 0, (0, 24)),
    ("Ouverture", "open", "Ouvrir les documents", "app", [("Dans l’application", "app"), ("Lecteur PDF de l’ordinateur", "external")]),
    ("Ouverture", "print_dialog", "Fenêtre d’impression", "app" if sys.platform == "win32" else "system",
     [("De l’application", "app"), ("Du système", "system")]),
    ("Recherche", "content", "Chercher dans les documents", True, bool),
    ("Recherche", "typos", "Tolérer les fautes de frappe", True, bool),
    ("Recherche", "best", "Afficher « Meilleurs résultats »", True, bool),
    ("Affichage", "sort", "Trier par", "title", [("Titre", "title"), ("Date d’ajout", "added"), ("Plus ouverts", "opens")]),
    ("Affichage", "show_fav", "Afficher « Favoris »", True, bool),
    ("Affichage", "show_recent", "Afficher « Ouverts récemment »", True, bool),
    ("Affichage", "recent_count", "Nombre de documents récents", 10, (5, 30)),
    ("Bibliothèque", "library", "Dossier (vide = dossier de départ)", "", "folder"),
    ("Indexation", "ocr", "Reconnaître le texte des PDF numérisés (OCR)", True, bool),
]
BUTTONS = {"panel": "Panneau d’aperçu", "clear": "Effacer les filtres", "expand": "Tout déplier",
           "collapse": "Tout replier", "print": "Imprimer la sélection", "export": "Exporter en PDF",
           "plist": "Imprimer une liste", "backup": "Sauvegarder mes listes", "dark": "Mode sombre",
           "settings": "Paramètres", "size": "Taille des vignettes"}
COLORS = {"window": "Fond", "text": "Texte", "buttons": "Boutons", "field": "Champ de recherche",
          "header": "En-têtes de catégorie", "hover": "Survol", "selection": "Sélection",
          "star": "Étoile favori", "accent": "Accent"}
BUILTIN = {
    "Clair": dict(zip(COLORS, "#f2f2f2 #1a1a1a #e4e4e4 #ffffff #e0e8f0 #dddddd #a9cdf5 #806000 #1d63b8".split())),
    "Sombre": dict(zip(COLORS, "#22252a #eeeeee #34383e #2b2e34 #30363f #3b4048 #2d5a8c #f0c040 #5aa0f0".split())),
}


def scheme(name):
    return {**BUILTIN.get(name, BUILTIN["Clair"]), **CFG["schemes"].get(name, {})}


def scheme_names():
    return list(BUILTIN) + [n for n in CFG["schemes"] if n not in BUILTIN]


def build_stylesheet(c):
    is_dark = QColor(c["window"]).lightness() < 128
    hairline = "#33373f" if is_dark else "#e1e4e8"
    panel_bg = "#1e2025" if is_dark else "#fafafa"
    muted_text = "#9ba1ab" if is_dark else "#5f6672"
    return f"""
    QWidget {{
        background-color: {c["window"]};
        color: {c["text"]};
    }}
    QDialog {{
        background-color: {c["window"]};
    }}
    QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QKeySequenceEdit {{
        background-color: {c["field"]};
        color: {c["text"]};
        border: 1px solid {hairline};
        border-radius: 4px;
        padding: 4px 8px;
        selection-background-color: {c["selection"]};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QKeySequenceEdit:focus {{
        border-color: {c["accent"]};
    }}
    QPushButton {{
        background-color: {c["buttons"]};
        color: {c["text"]};
        border: 1px solid {hairline};
        border-radius: 4px;
        padding: 5px 11px;
    }}
    QPushButton:hover {{
        background-color: {c["hover"]};
    }}
    QPushButton:pressed {{
        background-color: {c["selection"]};
    }}
    QPushButton#primary {{
        background-color: {c["accent"]};
        color: #ffffff;
        border: 1px solid {c["accent"]};
        font-weight: 600;
    }}
    QPushButton#primary:hover {{
        background-color: {c["selection"]};
        color: {c["text"]};
    }}
    QListView, QListWidget {{
        background-color: {c["window"]};
        color: {c["text"]};
        border: 1px solid {hairline};
        border-radius: 4px;
        outline: none;
    }}
    QListView#covers {{
        border: none;
        border-radius: 0;
        background-color: {c["window"]};
    }}
    QScrollArea {{
        background-color: {panel_bg};
        border: none;
        border-left: 1px solid {hairline};
    }}
    QSplitter::handle {{
        background-color: {hairline};
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {hairline};
        border-radius: 4px;
        min-height: 32px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QTabWidget::pane {{
        border-top: 1px solid {hairline};
        background-color: {c["window"]};
    }}
    QTabBar::tab {{
        padding: 6px 12px;
        margin-right: 4px;
        background: transparent;
        color: {muted_text};
        border-bottom: 2px solid transparent;
    }}
    QTabBar::tab:selected {{
        color: {c["text"]};
        border-bottom: 2px solid {c["accent"]};
        font-weight: 600;
    }}
    QMenu {{
        background-color: {c["field"]};
        color: {c["text"]};
        border: 1px solid {hairline};
        border-radius: 4px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 5px 12px;
        border-radius: 3px;
    }}
    QMenu::item:selected {{
        background-color: {c["selection"]};
    }}
    QProgressBar {{
        border: 1px solid {hairline};
        border-radius: 3px;
        background-color: {c["field"]};
        text-align: center;
        height: 14px;
    }}
    QProgressBar::chunk {{
        background-color: {c["accent"]};
    }}
    QToolTip {{
        background-color: {c["field"]};
        color: {c["text"]};
        border: 1px solid {hairline};
        padding: 3px 7px;
    }}
    """


def contrast(a, b):
    def light(value):
        c = QColor(value)
        parts = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    low, high = sorted((light(a), light(b)))
    return (high + 0.05) / (low + 0.05)


def title_lines(text, metrics, width, count):
    lines, words = [], text.split()
    while words and len(lines) < count:
        line = words.pop(0)
        while words and metrics.horizontalAdvance(line + " " + words[0]) <= width:
            line += " " + words.pop(0)
        if len(lines) == count - 1 and words:
            line += " " + " ".join(words)
            words = []
        lines.append(metrics.elidedText(line, Qt.ElideRight, width))
    return lines


LEVELS = ["petite_enfance", "préscolaire"] + [f"primaire_{n}" for n in range(1, 7)] + [f"secondaire_{n}" for n in range(1, 6)] + ["autres"]
SUBJECT_COLORS = {"français": "#d9534f", "mathématique": "#2f80ed", "sciences": "#27ae60", "univers_social_éthique": "#8e5a2b",
                  "anglais_langue_seconde": "#9b51e0", "activités_thématiques": "#f2994a", "musique": "#e056a0",
                  "francisation": "#00a3a3", "français_langue_seconde": "#c0392b", "autres": "#808080",
                  "culture_et_citoyenneté_québécoise": "#5b6abf", "épreuves_ministérielles": "#b8a000"}
# id: (name, default keys). Qt shows and uses Ctrl as Cmd on macOS.
ACTIONS = {"search": ("Chercher", "Ctrl+F"), "print": ("Imprimer", "Ctrl+P"), "close": ("Fermer la fenêtre du document", "Ctrl+W"),
           "settings": ("Paramètres", "Ctrl+,"), "panel": ("Panneau d’aperçu", "Ctrl+Shift+A"),
           "clear": ("Effacer les filtres", "Ctrl+Shift+X"), "expand": ("Tout déplier", "Ctrl+Shift+E"),
           "collapse": ("Tout replier", "Ctrl+Shift+R"), "export": ("Exporter en PDF", "Ctrl+E"), "dark": ("Mode sombre", "Ctrl+D")}


def keys(action):
    return QKeySequence(CFG["shortcuts"].get(action, ACTIONS[action][1]), QKeySequence.PortableText)


def shortcut_problem(action, text):
    """Why these keys can't be used, or None. text is in portable form."""
    if not text:
        return None
    parts = text.replace("++", "+Plus").split("+")
    mods, key = set(parts[:-1]), parts[-1]
    if re.fullmatch(r"F([1-9]|1[0-2])", key) and not mods - {"Ctrl", "Shift"}:
        pass
    elif "Ctrl" not in mods or mods & {"Alt", "Meta"}:
        return f"Utilise {CMD} avec une autre touche (Ctrl+Alt sert à taper des caractères)."
    if "Ctrl" in mods and (key in ("A", "C", "V", "X", "Z", "Y") and "Shift" not in mods or key == "Z" or key in (
            "Q", "Left", "Right", "Up", "Down", "Home", "End", "PgUp", "PgDown", "Tab", "Backtab", "Space",
            "Return", "Enter", "Esc", "Backspace", "Del", "Ins")):
        return "Cette combinaison est réservée à la saisie ou à la navigation."
    for other, (name, _) in ACTIONS.items():
        if other != action and keys(other).toString(QKeySequence.PortableText) == text:
            return f"Déjà utilisé par « {name} »."


def subject_color(subject):
    return CFG["categories"].get("colors", {}).get(subject, SUBJECT_COLORS.get(subject, "#808080"))


DEFAULTS = {key: default for _, key, _, default, _ in SETTINGS}
CFG = dict(DEFAULTS)
BASE_LOOK = []  # palette, style and font before any change


def load_settings(store):
    try:
        saved = json.loads(store.value("cfg", "{}"))
    except ValueError:
        saved = {}
    if not saved:  # settings from the previous version
        saved = {"size": int(store.value("size", 165)), "sort": store.value("sort", "title"),
                 "theme": "dark" if store.value("dark", "0") == "1" else "system"}
    CFG.clear()
    CFG.update(DEFAULTS)
    CFG.update({k: v for k, v in saved.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    CFG["theme"] = {"light": "Clair", "dark": "Sombre"}.get(CFG["theme"], CFG["theme"])


def find_root(folder):
    """The folder holding index.json and bibliothèque, or None."""
    for root in (folder, folder / "ressources"):
        if (root / "index.json").is_file() and any(nfc(p.name) == nfc("bibliothèque") for p in root.iterdir() if p.is_dir()):
            return root


def create_default_library():
    """Create the first-run library in Documents, outside the bundled application."""
    documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    if not documents:
        raise OSError("Impossible de trouver le dossier Documents.")
    root = Path(documents) / "Bibliotheque"
    root.mkdir(parents=True, exist_ok=True)
    (root / "bibliothèque").mkdir(exist_ok=True)
    index = root / "index.json"
    if not index.exists():
        bundled_index = Path(resource_path("index.json"))
        if not bundled_index.is_file():
            raise FileNotFoundError(f"Ressource intégrée introuvable : {bundled_index}")
        shutil.copy2(bundled_index, index)
    return root


def cache_path(library_root):
    """Return a writable, per-library cache outside the install/resource folder."""
    cache_location = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    if not cache_location:
        raise OSError("Impossible de trouver le dossier de cache de l’application.")
    library_key = hashlib.sha256(os.path.normcase(str(library_root.resolve())).encode("utf-8")).hexdigest()[:16]
    return Path(cache_location) / "libraries" / library_key


def tesseract_status():
    try:
        data = pymupdf.get_tessdata()
    except Exception:
        data = None
    if not data or not os.path.isdir(data):
        return "Tesseract introuvable."
    missing = [l for l in ("fra", "eng") if not (Path(data) / f"{l}.traineddata").exists()]
    return f"Tesseract trouvé, mais langue absente : {', '.join(missing)}" if missing else "Tesseract trouvé."


def app_print_dialog(parent, printer, total):
    """Our own print options, without the Windows 11 dialog."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Imprimer")
    form = QFormLayout(dialog)
    name, paper, turn, sides = QComboBox(), QComboBox(), QComboBox(), QComboBox()
    name.addItems(QPrinterInfo.availablePrinterNames())
    if not name.count():
        QMessageBox.warning(parent, "Impression", "Aucune imprimante trouvée.")
        return False

    def fill_paper():
        info = QPrinterInfo.printerInfo(name.currentText())
        paper.clear()
        for size in info.supportedPageSizes():
            paper.addItem(size.name(), size)
        paper.setCurrentIndex(max(0, paper.findText(info.defaultPageSize().name())))
    name.currentTextChanged.connect(fill_paper)
    name.setCurrentText(QPrinterInfo.defaultPrinterName())
    fill_paper()
    turn.addItem("Portrait", QPageLayout.Portrait)
    turn.addItem("Paysage", QPageLayout.Landscape)
    for text, value in (("Recto", QPrinter.DuplexNone), ("Recto verso, bord long", QPrinter.DuplexLongSide),
                        ("Recto verso, bord court", QPrinter.DuplexShortSide)):
        sides.addItem(text, value)
    copies, gray = QSpinBox(minimum=1, maximum=99), QCheckBox()
    first = QSpinBox(minimum=1, maximum=total)
    last = QSpinBox(minimum=1, maximum=total, value=total)
    for text, widget in (("Imprimante", name), ("Papier", paper), ("Orientation", turn), ("Côtés", sides),
                         ("Copies", copies), ("Noir et blanc", gray), ("De la page", first), ("À la page", last)):
        form.addRow(text, widget)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.Accepted:
        return False
    printer.setPrinterName(name.currentText())
    if paper.currentData():
        printer.setPageSize(paper.currentData())
    printer.setPageOrientation(turn.currentData())
    printer.setDuplex(sides.currentData())
    printer.setCopyCount(copies.value())
    printer.setColorMode(QPrinter.GrayScale if gray.isChecked() else QPrinter.Color)
    ranges = QPageRanges()
    ranges.addRange(first.value(), max(first.value(), last.value()))
    printer.setPageRanges(ranges)
    return True


nfc = lambda s: unicodedata.normalize("NFC", s)
HEADER, DOC, LEVEL = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2

SIZE = QSize(320, 414)
pymupdf.TOOLS.mupdf_display_errors(False)  # also applies in worker processes
getattr(pymupdf.TOOLS, "mupdf_display_warnings", lambda *_: None)(False)


def font_trouble():
    """True if MuPDF reported a font problem since the last call."""
    return "font" in pymupdf.TOOLS.mupdf_warnings().lower()


def work(path, png, want_text):  # runs in a worker process
    pages = []
    font_trouble()
    try:
        with pymupdf.open(path) as pdf:
            if png and not Path(png).exists():
                zoom = SIZE.width() / pdf[0].rect.width
                pdf[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(png + ".tmp.png")
                os.replace(png + ".tmp.png", png)
            for page in pdf if want_text else []:
                text = page.get_text()
                if not text.strip() and page.get_images():
                    try:  # OCR works only if Tesseract is installed
                        text = page.get_text(textpage=page.get_textpage_ocr(language="fra+eng", full=True))
                    except Exception:
                        pass
                pages.append(ligatures(text))
    except Exception:
        return False
    return font_trouble()


def index_job(path, database, name, old_hash, hash_only=False, ocr=True):
    """Worker: (hash, "same" | pages | None if unreadable). OCR is saved page by page."""
    try:
        data = Path(path).read_bytes()
    except OSError:  # locked or being copied: try again later
        return None, None, False
    digest = hashlib.sha1(data).hexdigest()
    font_trouble()
    try:
        if hash_only or digest == old_hash:
            return digest, "same", False
        db = sqlite3.connect(database, timeout=30)
        done = dict(db.execute("SELECT page, body FROM ocr WHERE name=? AND hash=?", (name, digest)))
        pages = []
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            for n, page in enumerate(pdf):
                text = done.get(n) or page.get_text()
                if ocr and not text.strip() and page.get_images():
                    try:  # needs Tesseract
                        text = page.get_text(textpage=page.get_textpage_ocr(language="fra+eng", full=True))
                        with db:
                            db.execute("INSERT INTO ocr VALUES (?,?,?,?)", (name, digest, n, text))
                    except Exception:
                        pass
                pages.append(ligatures(text))
        db.close()
        return digest, pages, font_trouble()
    except Exception:
        return digest, None, font_trouble()


def ligatures(s):
    return s.replace("œ", "oe").replace("Œ", "Oe").replace("æ", "ae").replace("Æ", "Ae")


def norm(s):
    s = unicodedata.normalize("NFKD", ligatures(s).lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in s if not unicodedata.combining(c))))


def label(level):
    return CFG["categories"].get("names", {}).get(level) or default_label(level)


def default_label(level):
    if level == "*best":
        return "Meilleurs résultats"
    if level.startswith("*list:"):
        return "Liste : " + level[6:]
    if level in ("*fav", "*recent"):
        return "★ Favoris" if level == "*fav" else "Ouverts récemment"
    kind, _, n = level.partition("_")
    if kind == "primaire" and n:
        return f"Primaire, {n}{'re' if n == '1' else 'e'} année"
    return level.replace("_", " ").capitalize()


def order(level):
    if level.startswith("*"):
        return {"*best": 0, "*fav": 1, "*recent": 2}.get(level, 3), 0, level
    custom = CFG["categories"].get("order", [])
    everything = custom + [l for l in LEVELS if l not in custom]
    return 4, everything.index(level) if level in everything else len(everything), level


def dots_rect(item, box=None):
    bottom = box.bottom() if box else item.y() + 8 + int((item.width() - 20) * 1.3)
    return QRect(item.right() - 36, bottom - 30, 26, 26)


def star_rect(item):
    return QRect(item.right() - 36, item.y() + 12, 26, 26)


class Delegate(QStyledItemDelegate):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def sizeHint(self, option, index):
        line = option.fontMetrics.lineSpacing()
        if index.data(HEADER):
            return QSize(self.window.view.viewport().width() - 24, int(line * 1.6) + 14)
        text = line * CFG["lines"] + 10 if CFG["titles"] else 0
        return QSize(self.window.size_px + 20, int(self.window.size_px * 1.3) + 20 + text)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        r, level, colors = option.rect, index.data(HEADER), scheme(self.window.scheme_name)
        font = painter.font()
        is_dark = QColor(colors["window"]).lightness() < 128
        hairline = QColor("#363b45" if is_dark else "#dcdfe4")

        if level:
            # Clean typographic section header with a subtle bottom hairline
            font.setBold(CFG["bold"])
            font.setPointSize(max(10, font.pointSize() + 1))
            painter.setFont(font)
            painter.setPen(QColor(colors["text"]))
            arrow = "▾" if level in self.window.active else "▸"
            painter.drawText(r.adjusted(10, 6, -10, -4), Qt.AlignVCenter, f"{arrow}  {index.data()}")
            painter.setPen(hairline)
            painter.drawLine(r.x() + 10, r.bottom() - 2, r.right() - 10, r.bottom() - 2)
        else:
            selected = bool(option.state & QStyle.State_Selected)
            hover = bool(option.state & QStyle.State_MouseOver)

            # Subtle flat wash only when hovered or selected — no permanent card box
            if selected or hover:
                wash = QColor(colors["selection"] if selected else colors["hover"])
                wash.setAlpha(180 if selected else 110)
                painter.setPen(Qt.NoPen)
                painter.setBrush(wash)
                painter.drawRoundedRect(r.adjusted(4, 2, -4, -2), 5, 5)

            doc = self.window.docs[index.data(DOC)]
            pix = self.window.thumbnail(doc)
            box = QRect(r.x() + 10, r.y() + 8, self.window.size_px, int(self.window.size_px * 1.3))

            # Crisp cover frame with 3px corners
            clip_path = QPainterPath()
            clip_path.addRoundedRect(box, 3, 3)
            painter.save()
            painter.setClipPath(clip_path)
            if pix and not pix.isNull():
                painter.drawPixmap(box.x() + (box.width() - pix.width()) // 2, box.y(), pix)
            else:
                painter.fillRect(box, QColor(colors["field"]))
            painter.restore()

            # Hairline border around the PDF cover itself
            painter.setPen(QColor(colors["accent"]) if selected else hairline)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box, 3, 3)

            # Minimal subject dots tucked into the top-left of the cover
            for n, subject in enumerate(doc["subjects"]):
                painter.setPen(QColor(colors["window"]))
                painter.setBrush(QColor(subject_color(subject)))
                painter.drawEllipse(box.x() + 6 + n * 13, box.y() + 6, 9, 9)

            if CFG["titles"]:
                painter.setPen(QColor(colors["text"]))
                metrics = painter.fontMetrics()
                group = index.data(LEVEL) or ""
                times = self.window.copies.get(group[6:], {}).get(doc["key"], 1) if group.startswith("*list:") else 1
                shown = f"×{times} · {doc['title']}" if times > 1 else doc["title"]
                for n, line in enumerate(title_lines(shown, metrics, box.width(), CFG["lines"])):
                    painter.drawText(
                        QRect(box.x(), box.bottom() + 6 + n * metrics.lineSpacing(), box.width(), metrics.lineSpacing()),
                        Qt.AlignHCenter | Qt.AlignVCenter,
                        line,
                    )

            fav = doc["key"] in self.window.favs
            for show, spot, mark, color in (
                (fav or hover, star_rect(r), "★" if fav else "☆", colors["star"]),
                (hover, dots_rect(r, box), "⋮", colors["text"]),
            ):
                if show:
                    bg = QColor(colors["field"])
                    bg.setAlpha(220)
                    painter.setPen(hairline)
                    painter.setBrush(bg)
                    painter.drawRoundedRect(spot, 4, 4)
                    painter.setPen(QColor(color))
                    icon_font = QFont(font)
                    icon_font.setPixelSize(15)
                    painter.setFont(icon_font)
                    painter.drawText(spot, Qt.AlignCenter, mark)
        painter.restore()

def progress(parent, text, total):
    box = QProgressDialog(text, "Annuler", 0, total, parent)
    box.setWindowModality(Qt.WindowModal)
    box.setMinimumDuration(0)
    box.setValue(0)
    return box


def page_image(path, n, dpi, gray):
    with pymupdf.open(path) as pdf:
        pix = pdf[n].get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
    fmt = QImage.Format_Grayscale8 if gray else QImage.Format_RGB888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def fitted(image, area):
    size = image.size().scaled(area.size(), Qt.KeepAspectRatio)
    return QRect(area.topLeft(), size)


def impose(pages, mode):
    """Printed sides, each a list of cells. mode: "one", "two" or "book"."""
    if mode == "one":
        return [[p] for p in pages]
    units = []
    for page in pages:  # "two" keeps copies of a document together; "book" keeps each copy apart
        if not units or page[0] != units[-1][-1][0] or (mode == "book" and page[1] == 0):
            units.append([])
        units[-1].append(page)
    sides = []
    for unit in units:
        if mode == "two":
            sides += [(unit[i:i + 2] + [None])[:2] for i in range(0, len(unit), 2)]
        else:
            unit = unit + [None] * (-len(unit) % 4)
            n = len(unit)
            for i in range(n // 4):
                sides += [[unit[n - 1 - 2 * i], unit[2 * i]], [unit[2 * i + 1], unit[n - 2 - 2 * i]]]
    return sides


def filter_print_pages(pages, corrected_pages, content):
    if content == "all":
        return pages
    if content == "answers":
        return [page for page in pages if page[1] + 1 in corrected_pages.get(str(page[0]), set())]
    return [page for page in pages if page[1] + 1 not in corrected_pages.get(str(page[0]), set())]


def draw_side(painter, area, cells, dpi, gray):
    width = area.width() // len(cells)
    for i, item in enumerate(cells):
        if item:
            image = page_image(*item, dpi, gray)
            cell = QRect(area.x() + i * width, area.y(), width, area.height())
            target = fitted(image, cell)
            target.moveCenter(cell.center())
            painter.drawImage(target, image)


class Preview(QDialog):
    """Renders only the sheet on screen."""
    def __init__(self, parent, paths, corrected_pages=None):
        super().__init__(parent)
        self.setWindowTitle("Aperçu avant impression")
        self.resize(800, 900)
        self.corrected_pages = corrected_pages or {}
        self.pages = []
        for path in paths:
            with pymupdf.open(path) as pdf:
                self.pages += [(path, n) for n in range(len(pdf))]
        self.printer = QPrinter(QPrinter.HighResolution)  # native format
        self.sheet = QSpinBox(minimum=1, prefix="Page ")
        self.zoom = QSpinBox(minimum=50, maximum=300, value=100, singleStep=25, suffix=" %")
        self.count = QLabel()
        self.mode = QComboBox()
        for text, value in (("1 page par face", "one"), ("2 pages par face", "two"), ("Livret", "book")):
            self.mode.addItem(text, value)
        self.content = QComboBox()
        for text, value in (("Tout", "all"), ("Exercices", "exercises"), ("Corrigé", "answers")):
            self.content.addItem(text, value)
        self.canvas = QLabel(alignment=Qt.AlignCenter)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.canvas)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self.mode)
        bar.addWidget(QLabel("Imprimer :"))
        for widget in (self.content, self.sheet, self.count, self.zoom):
            bar.addWidget(widget)
        bar.addStretch()
        layout.addLayout(bar)
        layout.addWidget(scroll)
        nav = QHBoxLayout()
        nav.setSpacing(10)
        for text, step in (("◀ Page précédente", -1), ("Page suivante ▶", 1)):
            arrow = QPushButton(text, autoDefault=False)
            arrow.clicked.connect(lambda _, step=step: self.sheet.stepBy(step))
            nav.addWidget(arrow)
        nav.addStretch()
        button = QPushButton("Imprimer…")
        button.setObjectName("primary")
        button.setMinimumWidth(140)
        button.clicked.connect(self.start)
        nav.addWidget(button)
        layout.addLayout(nav)
        for box in (self.sheet, self.zoom):
            box.valueChanged.connect(self.show_sheet)
        self.mode.currentIndexChanged.connect(self.show_sheet)
        self.content.currentIndexChanged.connect(self.show_sheet)
        QShortcut(keys("print"), self, self.start)
        QShortcut(keys("close"), self, self.reject)
        self.show_sheet()

    def selected_pages(self):
        return filter_print_pages(self.pages, self.corrected_pages, self.content.currentData())

    def parent_report(self, path):
        widget = self.parent()
        while widget and not hasattr(widget, "report"):
            widget = widget.parent()
        if widget:
            widget.report(path)

    def show_sheet(self):
        mode = self.mode.currentData()
        self.printer.setPageOrientation(QPageLayout.Portrait if mode == "one" else QPageLayout.Landscape)
        pages = self.selected_pages()
        plan = impose(pages, mode)
        self.sheet.setMaximum(max(1, len(plan)))
        self.count.setText(f"sur {len(plan)}")
        layout = self.printer.pageLayout()
        full, paint = layout.fullRectPoints(), layout.paintRectPoints()
        scale = 550 * self.zoom.value() / 100 / full.width()
        paper = QPixmap(int(full.width() * scale), int(full.height() * scale))
        paper.fill(Qt.white)
        item = plan[self.sheet.value() - 1] if plan else None
        if item:
            try:
                area = QRect(int(paint.x() * scale), int(paint.y() * scale), int(paint.width() * scale), int(paint.height() * scale))
                painter = QPainter(paper)
                draw_side(painter, area, item, int(72 * scale) + 1, False)
                painter.end()
                if font_trouble():
                    self.parent_report(next(c for c in item if c)[0])
            except Exception as error:
                self.count.setText(f"Aperçu impossible : {error}")
        self.canvas.setPixmap(paper)

    def start(self):
        pages = self.selected_pages()
        if not pages:
            return QMessageBox.warning(self, "Impression", "Aucune page à imprimer.")
        if CFG["print_dialog"] == "app":
            if app_print_dialog(self, self.printer, len(pages)) and self.send(self.printer):
                self.accept()
            return
        dialog = QPrintDialog(self.printer, self)
        dialog.setMinMax(1, len(pages))
        dialog.setOption(QPrintDialog.PrintPageRange, True)
        if dialog.exec() == QDialog.Accepted and self.send(self.printer):
            self.accept()

    def sheets(self, printer):
        """Sides to draw, following the dialog's choices; None is a blank back side."""
        ranges = printer.pageRanges()
        chosen = [page for number, page in enumerate(self.selected_pages(), 1) if ranges.isEmpty() or ranges.contains(number)]
        duplex = printer.duplex() != QPrinter.DuplexNone
        out, before = [], None
        for side in impose(chosen, self.mode.currentData()):
            first = next((c for c in side if c), None)
            new = first and before and (first[0] != before[0] or (first[1] == 0 and self.mode.currentData() == "one"))
            if duplex and new and len(out) % 2:
                out.append(None)
            out.append(side)
            before = next((c for c in reversed(side) if c), before)
        if not printer.supportsMultipleCopies() and printer.copyCount() > 1:
            if printer.collateCopies():
                if duplex and len(out) % 2:
                    out.append(None)
                out = out * printer.copyCount()
            else:
                out = [page for page in out for _ in range(printer.copyCount())]
        return out

    def send(self, printer):
        gray = printer.colorMode() == QPrinter.GrayScale
        if self.mode.currentData() != "one":
            printer.setPageOrientation(QPageLayout.Landscape)
        if self.mode.currentData() == "book":
            printer.setDuplex(QPrinter.DuplexShortSide)
        sheets = self.sheets(printer)
        if not sheets:
            QMessageBox.warning(self, "Impression", "Aucune page dans l’intervalle choisi.")
            return False
        painter, box, ok = QPainter(), progress(self, "Impression…", len(sheets)), False
        try:
            if not painter.begin(printer):
                raise RuntimeError("L’imprimante n’a pas pu démarrer.")
            for done, item in enumerate(sheets):
                QApplication.processEvents()
                if box.wasCanceled():
                    printer.abort()
                    return False
                if done and not printer.newPage():
                    raise RuntimeError("Impossible d’ajouter une page.")
                if item:
                    draw_side(painter, painter.viewport(), item, 200, gray)
                    if font_trouble():
                        self.parent_report(next(c for c in item if c)[0])
                box.setValue(done + 1)
            ok = True
        except Exception as error:
            QMessageBox.warning(self, "Impression", f"Échec de l’impression.\n{error}")
        finally:
            if painter.isActive():
                painter.end()
            box.close()
        return ok


def print_files(parent, paths, corrected_pages=None):
    try:
        dialog = Preview(parent, paths, corrected_pages)
    except Exception as error:
        return QMessageBox.warning(parent, "Impression", f"Aperçu impossible.\n{error}")
    dialog.exec()
    dialog.deleteLater()


def highlighted(path, terms):
    """Bytes of a copy with matching words painted yellow, or None."""
    try:
        with pymupdf.open(path) as pdf:
            for page in pdf:
                for x0, y0, x1, y1, word, *_ in page.get_text("words"):
                    if any(w == t or (len(t) > 2 and w.startswith(t)) for w in norm(word).split() for t in terms if len(t) > 1):
                        page.draw_rect((x0, y0, x1, y1), color=None, fill=(1, 0.9, 0), fill_opacity=0.4)
            return pdf.tobytes()
    except Exception:
        return None


class Viewer(QDialog):
    def __init__(self, parent, doc, hit=None, terms=()):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.path = doc["path"]
        self.setWindowTitle(doc["title"])
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(900, 950)
        self.pdf = QPdfDocument(self)
        self.pdf.load(str(self.path))
        view = QPdfView(self)
        view.setDocument(self.pdf)
        view.setPageMode(QPdfView.PageMode.MultiPage)
        view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        corrected_pages = {str(self.path): set(doc.get("corrige_pages", []))}
        for idx, (text, action) in enumerate((
            (f"Imprimer ({keys('print').toString(QKeySequence.NativeText)})",
             lambda: print_files(self, [self.path], corrected_pages)),
            ("Ouvrir avec mon lecteur PDF", self.open_external),
            ("★ Favori", lambda: parent.toggle_fav(doc)),
        )):
            button = QPushButton(text, autoDefault=False)
            if idx == 0:
                button.setObjectName("primary")
            button.clicked.connect(action)
            bar.addWidget(button)
        bar.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(bar)
        if hit:
            banner = QLabel(f"Page {hit[0] + 1} : {hit[1]}", wordWrap=True, textFormat=Qt.PlainText)
            banner.setStyleSheet("padding: 8px 12px; border-radius: 6px; border: 1px solid rgba(128,128,128,0.35);")
            layout.addWidget(banner)
            QTimer.singleShot(100, self, lambda: view.pageNavigator().jump(hit[0], QPointF(), 0))
        layout.addWidget(view)
        if terms:
            job = parent.paint_submit(highlighted, str(self.path), set(terms))
            timer = QTimer(self, interval=200)

            def swap():
                if job.done():
                    timer.stop()
                    if not job.exception() and job.result():
                        position = view.verticalScrollBar().value()
                        self.buffer = QBuffer(self)
                        self.buffer.setData(QByteArray(job.result()))
                        self.buffer.open(QIODevice.ReadOnly)
                        self.pdf.load(self.buffer)
                        QTimer.singleShot(100, self, lambda: view.verticalScrollBar().setValue(position))
            timer.timeout.connect(swap)
            timer.start()
        QShortcut(keys("print"), self, lambda: print_files(self, [self.path], corrected_pages))
        QShortcut(keys("close"), self, self.reject)

    def done(self, result):
        self.pdf.close()
        super().done(result)

    def open_external(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.resolve()))):
            QMessageBox.warning(self, "Ouverture", "Impossible d’ouvrir le fichier.")


class FlowLayout(QLayout):
    """Places widgets left to right and wraps to the next line."""
    def __init__(self):
        super().__init__()
        self.items = []

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, True)

    def arrange(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self.items:
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + 8, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), size))
            x, line = x + size.width() + 8, max(line, size.height())
        return y + line - rect.y()


class View(QListView):
    header_press = False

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
        if (not window.panel.isHidden() and event.button() == Qt.LeftButton and index.isValid() and not index.data(HEADER)
                and not star_rect(self.visualRect(index)).contains(point) and not dots_rect(self.visualRect(index)).contains(point)):
            QTimer.singleShot(0, self, lambda: window.open(self.currentIndex()))


class Library(QWidget):
    def __init__(self, root):
        super().__init__()
        self.start_folder = root
        if not (root / "index.json").exists():
            root = root / "ressources"
        self.root = root
        self.lib = lib = next(p for p in root.iterdir() if nfc(p.name) == nfc("bibliothèque"))
        self.cache = cache_path(root)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.settings = QSettings("bibliotheque", "bureau")
        self.favs = set(json.loads(self.settings.value("favs", "[]")))
        self.recent = json.loads(self.settings.value("recent", "[]"))
        self.opened = set(json.loads(self.settings.value("opened", "[]")))
        load_settings(self.settings)
        self.size_px = CFG["size"]
        self.docs, self.words, self.pixmaps, self.queue, self.running, self.hits = [], {}, {}, {}, {}, {}
        self.lists = json.loads(self.settings.value("lists", "{}"))
        self.copies = json.loads(self.settings.value("copies", "{}"))
        self.temp, self.filter_key, self.picked, self.terms = set(), None, set(), set()
        self.opens = json.loads(self.settings.value("opens", "{}"))
        self.open_database()

        self.search = QLineEdit(placeholderText="Chercher un titre, un mot, une matière…", clearButtonEnabled=True)
        self.search.setMinimumHeight(34)
        self.year, self.cycle, self.subject = QComboBox(), QComboBox(), QComboBox()
        self.year.addItem("Toutes les années", "")
        for n in range(1, 7):
            self.year.addItem(f"{n}{'re' if n == 1 else 'e'} année", str(n))
        for value in ("préscolaire", "petite_enfance", "autres"):
            self.year.addItem(label(value), value)
        for text, value in (("Primaire et secondaire", ""), ("Primaire", "primaire"), ("Secondaire", "secondaire")):
            self.cycle.addItem(text, value)
        self.subject.addItem("Toutes les matières", "")

        self.view = View()
        self.view.setObjectName("covers")
        self.scheme_name = "Clair"
        self.view.setViewMode(QListView.IconMode)
        self.view.setMovement(QListView.Static)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.view.setMouseTracking(True)
        self.view.setEditTriggers(QListView.NoEditTriggers)
        self.view.setItemDelegate(Delegate(self))
        self.view.clicked.connect(self.clicked)
        self.view.setSelectionMode(QListView.ExtendedSelection)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.menu)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self.search, 1)
        self.sort = QComboBox()
        for text, value in (("Trier : titre", "title"), ("Trier : date d’ajout", "added"), ("Trier : plus ouverts", "opens")):
            self.sort.addItem(text, value)
        self.sort.setCurrentIndex(max(0, self.sort.findData(CFG["sort"])))
        filters = FlowLayout()
        for box in (self.year, self.cycle, self.subject, self.sort):
            box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            filters.addWidget(box)
            box.currentIndexChanged.connect(self.refresh)
        self.sort.currentIndexChanged.connect(lambda: self.set_setting("sort", self.sort.currentData()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addLayout(bar)
        layout.addLayout(filters)
        self.tools = tools = FlowLayout()
        self.controls = {}
        for key, action in (("panel", self.toggle_panel), ("clear", self.clear), ("expand", lambda: self.expand(True)),
                            ("collapse", lambda: self.expand(False)), ("print", self.print_selection),
                            ("export", self.export), ("plist", self.choose_list), ("backup", self.backup),
                            ("dark", self.toggle_dark), ("settings", self.open_settings)):
            self.controls[key] = button = QPushButton(BUTTONS[key], self)
            button.clicked.connect(lambda _, a=action: a())
        sizer = QWidget()
        row = QHBoxLayout(sizer)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(6)
        slider = QSlider(Qt.Horizontal, minimum=100, maximum=300, value=self.size_px)
        slider.setFixedWidth(140)
        slider.valueChanged.connect(lambda v: self.set_setting("size", v))
        self.slider = slider
        row.addWidget(QLabel("Taille"))
        row.addWidget(slider)
        self.controls["size"] = sizer
        self.build_toolbar()
        self.bar = QProgressBar(format="Indexation : %v / %m")
        self.bar.hide()
        layout.addWidget(self.bar)
        self.empty = QLabel("Aucun résultat. Essaie un autre mot ou efface les filtres.", alignment=Qt.AlignCenter)
        self.empty.setStyleSheet("padding: 24px; font-size: 14px; opacity: 0.85;")
        layout.addWidget(self.empty)
        self.panel = QScrollArea(widgetResizable=True, minimumWidth=280)
        self.panel.setVisible(self.settings.value("panel", "0") == "1")
        self.previewed = None
        self.preview_delay = QTimer(self, singleShot=True, interval=150, timeout=self.show_preview)
        split = QSplitter()
        split.setHandleWidth(8)
        split.addWidget(self.view)
        split.addWidget(self.panel)
        split.setStretchFactor(0, 1)
        layout.addWidget(split, 1)
        layout.addLayout(tools)
        self.setAcceptDrops(True)
        self.search.setAcceptDrops(False)
        self.delay = QTimer(self, singleShot=True, interval=200, timeout=self.refresh)
        self.search.textChanged.connect(lambda: self.delay.start())
        self.scan()
        for name, box in (("year", self.year), ("cycle", self.cycle), ("subject", self.subject)):
            box.setCurrentIndex(max(0, box.findData(self.settings.value(name, "") if CFG["restore_search"] else "")))
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.search.clear)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), self.view, lambda: self.open(self.view.currentIndex()), context=Qt.WidgetShortcut)
        self.search.returnPressed.connect(self.focus_first)
        if not BASE_LOOK:
            BASE_LOOK.extend([QApplication.palette(), QApplication.style().name(), QApplication.font()])
        self.light, self.light_style, self.font_base = BASE_LOOK
        self.system_dark = self.light.color(QPalette.Window).lightness() < 128
        self.apply_theme()
        self.apply_text()
        self.shortcuts = {}
        for action, run in (("search", lambda: (self.search.setFocus(), self.search.selectAll())), ("print", self.print_selection),
                            ("settings", self.open_settings), ("panel", self.toggle_panel), ("clear", self.clear),
                            ("expand", lambda: self.expand(True)), ("collapse", lambda: self.expand(False)),
                            ("export", self.export), ("dark", self.toggle_dark)):
            self.shortcuts[action] = QShortcut(keys(action), self, lambda run=run: run())
        self.thumbs = QTimer(self, interval=50, timeout=self.render)
        self.collector = QTimer(self, interval=500, timeout=self.collect)
        self.collector.start()
        self.watcher = QTimer(self, interval=5000, timeout=self.check_folder)
        self.watcher.start()
        if CFG["restore_search"]:
            self.search.setText(self.settings.value("query", ""))
        self.refresh()
        if CFG["sections"] != "restore":
            self.expand(CFG["sections"] == "open")
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self.apply_theme_auto)
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))

    def add_words(self, i, text):
        for w in text.split():
            self.words.setdefault(w, set()).add(i)

    def open_database(self):
        self.db = sqlite3.connect(self.cache / "library.db")
        if self.db.execute("PRAGMA user_version").fetchone()[0] != 2:  # one-time re-index
            self.db.executescript("DROP TABLE IF EXISTS vocab; DROP TABLE IF EXISTS pages;"
                                  "DROP TABLE IF EXISTS files; PRAGMA user_version = 2;")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS ocr(name TEXT, hash TEXT, page INTEGER, body TEXT);
          CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY, mtime INTEGER, first INTEGER, last INTEGER);
          CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(name UNINDEXED, page UNINDEXED, body,
            tokenize='unicode61 remove_diacritics 2');
          CREATE VIRTUAL TABLE IF NOT EXISTS vocab USING fts5vocab(pages, 'row');""")
        columns = [r[1] for r in self.db.execute("PRAGMA table_info(files)")]
        for column in ("hash TEXT", "failed INTEGER DEFAULT 0"):
            if column.split()[0] not in columns:
                self.db.execute("ALTER TABLE files ADD COLUMN " + column)
        self.pool, self.painter_pool = ProcessPoolExecutor(2), ProcessPoolExecutor(2)
        self.jobs, self.tries, self.total = {}, {}, 0
        self.retry, self.reported = {}, set()
        self.saved = time.monotonic()

    def signature(self):
        with os.scandir(self.lib) as entries:
            found = {e.name: (e.stat().st_mtime_ns, e.stat().st_size, getattr(e.stat(), "st_birthtime", e.stat().st_ctime)) for e in entries if e.name.lower().endswith(".pdf") and not e.name.startswith("._")}
        found["index.json"] = (self.root / "index.json").stat().st_mtime_ns,
        return found

    def report(self, path):
        if path.name not in self.reported:
            self.reported.add(path.name)
            print(f"Problème de police (à vérifier à l’écran et à l’impression) : {path.name}", flush=True)

    def paint_submit(self, *args):
        try:
            return self.painter_pool.submit(*args)
        except RuntimeError:  # a worker crashed: start a new pool
            self.painter_pool = ProcessPoolExecutor(2)
            return self.painter_pool.submit(*args)

    def check_folder(self):
        for key in list(self.retry):
            self.submit(self.retry.pop(key), "retry after locked file")
        try:
            if self.signature() != self.seen:
                self.tries.clear()
                self.scan()
                self.redraw()
        except OSError:
            pass  # file being moved: try again at the next tick

    def scan(self):
        seen, meta = self.signature(), {}
        try:
            for v in json.loads((self.root / "index.json").read_text(encoding="utf-8")).values():
                if isinstance(v, dict):
                    meta.update({nfc(f): v for f in v["fichiers"]})
        except ValueError:
            if self.filter_key:
                return  # index.json is being written
            raise
        self.seen, self.docs, self.words = seen, [], {}
        try:
            self.edits = json.loads((self.root / "modifications.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.edits = {}
        except (OSError, ValueError):
            self.edits = None  # unreadable: never overwrite it
        for filename in sorted((n for n in seen if n != "index.json"), key=norm):
            path, mtime = self.lib / filename, seen[filename][0]
            mine = (self.edits or {}).get(nfc(filename), {})
            saved_corrections = mine.get("corrige_pages", [])
            corrected_pages = {page for page in saved_corrections if type(page) is int} if isinstance(saved_corrections, list) else set()
            info = {**meta.get(nfc(filename), {}), **mine}
            title = re.sub(r"_\d+$", "", nfc(path.stem)).replace("_", " ").replace("-", " ")
            title = mine.get("title") or title
            levels, subjects = info.get("niveaux") or ["autres"], info.get("matieres") or ["autres"]
            years = [f"{n}{'re 1ere' if n == '1' else 'e'} annee" for n in (l.rsplit("_", 1)[-1] for l in levels) if n.isdigit()]
            years += norm(" ".join([title, *mine.get("tags", []), mine.get("notes", "")])).split()
            self.docs.append(dict(path=path, key=nfc(filename), mtime=mtime, png=self.cache / f"{path.stem}.{mtime}.png",
                                  added=seen[filename][2], meta=set(norm(" ".join([*levels, *subjects, *years])).split()), title=title, levels=levels, subjects=subjects, name=set(norm(title).split()),
                                  corrige_pages=corrected_pages))
            self.add_words(len(self.docs) - 1, norm(" ".join([path.stem, *levels, *subjects, *years])))
        self.number = {d["key"]: i for i, d in enumerate(self.docs)}

        valid = {d["png"].name for d in self.docs}
        for png in self.cache.glob("*.png"):
            if re.fullmatch(r".*\.\d{12,}\.png", png.name) and png.name not in valid:
                png.unlink(missing_ok=True)
        known = {r[0]: r[1:] for r in self.db.execute("SELECT name, mtime, hash, failed FROM files")}
        gone = [n for n in known if n not in self.number]
        for name in gone:
            self.forget(name)
        if gone:
            self.db.execute("INSERT INTO pages(pages) VALUES ('optimize')")  # purge vocabulary
        self.db.commit()
        for d in self.docs:
            row = known.get(d["key"])
            if row is None:
                self.submit(d, "new")
            elif row[0] != d["mtime"]:
                self.submit(d, "previously failed, file changed" if row[2] else "modified date changed", row[1])
            elif row[1] is None:
                self.submit(d, "previously locked" if row[2] else None)  # entry from the old version: only record its hash

        current = self.subject.currentData()
        self.subject.blockSignals(True)
        self.subject.clear()
        self.subject.addItem("Toutes les matières", "")
        for s in sorted({s for d in self.docs for s in d["subjects"]}):
            self.subject.addItem(default_label(s), s)
        self.subject.setCurrentIndex(max(0, self.subject.findData(current)))
        self.subject.blockSignals(False)

    def forget(self, name):
        row = self.db.execute("SELECT first, last FROM files WHERE name = ?", (name,)).fetchone()
        if row:
            self.db.execute("DELETE FROM pages WHERE rowid BETWEEN ? AND ?", row)
            self.db.execute("DELETE FROM files WHERE name = ?", (name,))

    def submit(self, d, reason, old_hash=None):
        old = self.jobs.get(d["key"])
        if old and old[0]["mtime"] == d["mtime"]:
            return
        if reason:
            print(f"Indexing {d['key']}: {reason}", flush=True)
        args = (index_job, str(d["path"]), str(self.cache / "library.db"), d["key"], old_hash, reason is None, CFG["ocr"])
        try:
            job = self.pool.submit(*args)
        except RuntimeError:  # a worker crashed: start a new pool
            self.pool = ProcessPoolExecutor(2)
            job = self.pool.submit(*args)
        self.jobs[d["key"]] = d, job, reason, old_hash
        if reason:
            self.total += 1

    def collect(self):
        for key, (d, job, reason, old_hash) in list(self.jobs.items()):
            if not job.done():
                continue
            del self.jobs[key]
            try:
                digest, pages, warned = job.result()
            except Exception:  # the worker died, not necessarily because of this file
                self.tries[key] = self.tries.get(key, 0) + 1
                if self.tries[key] < 3:
                    self.submit(d, reason, old_hash)
                continue
            if key not in self.number:
                continue
            if digest is None:
                self.retry[key] = d
                continue
            if warned:
                self.report(d["path"])
            if pages == "same":
                self.db.execute("UPDATE files SET mtime=?, hash=? WHERE name=?", (d["mtime"], digest, key))
            else:
                self.forget(key)
                first = last = None
                if pages is not None:
                    first = self.db.execute("SELECT coalesce(max(last), 0) + 1 FROM files").fetchone()[0]
                    last = first + len(pages) - 1
                    self.db.executemany("INSERT INTO pages(rowid, name, page, body) VALUES (?, ?, ?, ?)",
                                        [(first + n, key, n, t) for n, t in enumerate(pages)])
                self.db.execute("INSERT INTO files VALUES (?,?,?,?,?,?)",
                                (key, d["mtime"], first, last, digest, int(pages is None)))
                self.db.execute("DELETE FROM ocr WHERE name=?", (key,))
            self.db.commit()  # saved as soon as it is done
        left = sum(1 for j in self.jobs.values() if j[2])
        if not left:
            self.total = 0
        self.bar.setVisible(bool(left))
        self.bar.setMaximum(max(1, self.total))
        self.bar.setValue(self.total - left)

    def lookup(self, word):
        self.terms.add(word)
        self.current.add(word)
        ids = set().union(*(v for k, v in self.words.items() if word == k or (len(word) > 2 and word in k)))
        sql = "SELECT name, page, snippet(pages, 2, '', '', '…', 12) FROM pages WHERE pages MATCH ?" + ("" if CFG["content"] else " AND 0")
        for name, page, text in self.db.execute(sql, (f'"{word}"*',)):
            if name in self.number:
                ids.add(self.number[name])
                self.hits.setdefault(self.number[name], (page, " ".join(text.split())))
        return ids

    def matches(self, query):
        """Every word must match; typo correction only when a word finds nothing."""
        self.hits, self.terms, found, self.variants = {}, set(), None, {}
        for w in query.split():
            self.current = self.variants[w] = set()
            ids = self.lookup(w)
            if not ids and len(w) > 3 and CFG["typos"]:
                vocab = set(self.words)
                if CFG["content"]:
                    vocab |= {r[0] for r in self.db.execute("SELECT term FROM vocab")}
                for close, *_ in process.extract(w, vocab, scorer=fuzz.ratio, score_cutoff=75, limit=10):
                    ids |= self.lookup(close)
            found = ids if found is None else found & ids
        return found

    def score(self, i, query):
        """(tier, number of inexact words, title length): smaller is better."""
        d = self.docs[i]
        title = norm(d["title"])
        words = title.split()
        if title == query:
            return 1, 0, 0
        in_title, inexact = 0, 0
        for w in query.split():
            exact = w in words
            partial = any(v in t if len(v) > 2 else v == t for v in self.variants[w] for t in words)
            in_title += exact or partial
            inexact += not (exact or (not partial and w in d["meta"]))
        total = len(query.split())
        if in_title == total:
            return 2, inexact, len(title)
        if in_title:
            return 3, inexact, total - in_title
        in_meta = any(v in m for vs in self.variants.values() for v in vs for m in d["meta"])
        return (4 if in_meta else 5), inexact, 0

    def refresh(self):
        self.delay.stop()
        query = norm(self.search.text())
        year, cycle, subject = (b.currentData() for b in (self.year, self.cycle, self.subject))
        key = (query, year, cycle, subject)
        new_filter = key != self.filter_key
        if new_filter:
            self.filter_key, self.temp, self.picked = key, set(), set()
        typed = re.search(r"\b([1-6]) ?(?:re|ere|er|e|eme) annee\b", query)
        if typed:
            query, year = query.replace(typed[0], "").strip(), year or typed[1]
        ids = self.matches(query)
        query = " ".join(query.split())
        scores = {}
        if ids is None:
            order_by = self.sort.currentData()
            ids = list(range(len(self.docs)))
            if order_by == "added":
                ids.sort(key=lambda i: -self.docs[i]["added"])
            elif order_by == "opens":
                ids.sort(key=lambda i: -self.opens.get(self.docs[i]["key"], 0))
        else:
            scores = {i: self.score(i, query) for i in ids}
            ids = sorted(ids, key=lambda i: (scores[i], i))
        groups, shown = {}, set()
        for i in ids:
            d = self.docs[i]
            if subject and subject not in d["subjects"]:
                continue
            levels = [l for l in d["levels"] if (not cycle or l.startswith(cycle))
                      and (not year or l == year or l.endswith("_" + year))]
            if not levels:
                continue
            levels = [l for l in levels if l not in CFG["categories"].get("hidden", [])]
            if not query:
                for group, keys in ([("*fav", self.favs)] if CFG["show_fav"] else []) + ([("*recent", self.recent[:CFG["recent_count"]])] if CFG["show_recent"] else []) + [("*list:" + n, k) for n, k in self.lists.items()]:
                    if d["key"] in keys:
                        groups.setdefault(group, []).append(i)
                        shown.add(i)
            if levels:
                shown.add(i)
            for level in levels:
                groups.setdefault(level, []).append(i)
        for name, keys in self.lists.items():
            if "*list:" + name in groups:
                groups["*list:" + name].sort(key=lambda i: keys.index(self.docs[i]["key"]))
        if new_filter and any(key) and len(shown) <= 60:
            self.temp.update(groups)
        if scores and shown and CFG["best"]:
            groups["*best"] = [i for i in ids if i in shown][:6]
            if new_filter:
                self.temp.add("*best")
        if "*recent" in groups:
            groups["*recent"].sort(key=lambda i: self.recent.index(self.docs[i]["key"]))
        self.shown_levels = set(groups)
        self.empty.setVisible(not shown)
        old, old_selection = self.view.model(), self.view.selectionModel()
        if old and not new_filter:  # remember the selection, including in closed sections
            rows = [old.index(r, 0) for r in range(old.rowCount())]
            self.picked -= {self.pair(x) for x in rows}
            self.picked |= {self.pair(x) for x in old_selection.selectedIndexes()}
        model = QStandardItemModel(self)
        for level in sorted(groups, key=lambda g: (g != "*best", scores[groups[g][0]] if scores else (), order(g))):
            header = QStandardItem(f"{label(level)} ({len(groups[level])})")
            header.setData(level, HEADER)
            header.setSelectable(False)
            model.appendRow(header)
            if level in self.active:
                for i in groups[level]:
                    item = QStandardItem()
                    item.setData(i, DOC)
                    item.setData(level, LEVEL)
                    hit = self.hits.get(i)
                    item.setToolTip(self.docs[i]["title"] + (f"\np. {hit[0] + 1} : {hit[1]}" if hit else ""))
                    model.appendRow(item)
        self.view.setModel(model)
        self.view.selectionModel().currentChanged.connect(lambda *_: self.preview_delay.start())
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if not index.data(HEADER) and self.pair(index) in self.picked:
                self.view.selectionModel().select(index, QItemSelectionModel.Select)
        for stale in (old_selection, old):
            if stale:
                stale.deleteLater()

    @property
    def active(self):
        return self.temp if self.filter_key and any(self.filter_key) else self.opened

    def pair(self, index):
        i = index.data(DOC)
        return None if i is None or i >= len(self.docs) else (index.data(LEVEL), self.docs[i]["key"])

    def toggle(self, level):
        self.active.symmetric_difference_update({level})
        self.redraw()

    def redraw(self):
        position = self.view.verticalScrollBar().value()
        self.refresh()
        self.view.doItemsLayout()
        self.view.verticalScrollBar().setValue(position)

    def clicked(self, index):
        if self.panel.isHidden() and not QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            self.open(index)

    def open(self, index):
        level = index.data(HEADER)
        if level:
            self.toggle(level)
        elif index.isValid():
            i = index.data(DOC)
            key = self.docs[i]["key"]
            self.recent = [key] + [k for k in self.recent if k != key][:29]
            self.opens[key] = self.opens.get(key, 0) + 1
            self.save_state()
            if CFG["open"] == "external":
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.docs[i]["path"].resolve()))):
                    QMessageBox.warning(self, "Ouverture", "Impossible d’ouvrir le fichier.")
                return self.redraw()
            Viewer(self, self.docs[i], self.hits.get(i), self.terms if self.filter_key[0] else ()).exec()
            self.redraw()

    def star(self, index):
        """Toggle a favourite while keeping the clicked cover where it is."""
        pair, y = self.pair(index), self.view.visualRect(index).y()
        self.favs ^= {pair[1]}
        self.save_state()
        self.redraw()
        model = self.view.model()
        for row in range(model.rowCount()):
            other = model.index(row, 0)
            if self.pair(other) == pair:
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() + self.view.visualRect(other).y() - y)
                break

    def toggle_fav(self, doc):
        self.favs ^= {doc["key"]}
        self.save_state()
        self.view.viewport().update()

    def menu(self, point):
        index = self.view.indexAt(point)
        level = index.data(HEADER)
        if level and level.startswith("*list:"):
            name, menu = level[6:], QMenu(self)
            menu.addAction("Imprimer la liste", lambda: self.print_list(name))
            menu.addAction("Renommer la liste…", lambda: self.rename_list(name))
            menu.addAction("Réorganiser la liste…", lambda: self.reorder_list(name))
            menu.addAction("Supprimer la liste", lambda: self.delete_list(name))
            menu.exec(self.view.viewport().mapToGlobal(point + QPoint(4, 4)))
            menu.deleteLater()
        elif index.isValid() and not level:
            menu = QMenu(self)
            menu.addAction("★ Ajouter ou retirer des favoris",
                           lambda: (self.toggle_fav(self.docs[index.data(DOC)]), self.redraw()))
            menu.addAction("Imprimer la sélection" if index in self.view.selectedIndexes() else "Imprimer",
                           lambda: self.print_paths([self.docs[x.data(DOC)]["path"] for x in self.targets(index)]))
            menu.addAction("Ajouter à une liste…", lambda: self.add_to_list(index))
            menu.addAction("Modifier (titre, étiquettes, pages de corrigé)…", lambda: self.edit_document(index.data(DOC)))
            menu.addAction("Mettre à la corbeille…", lambda: self.trash(list(dict.fromkeys(
                self.docs[x.data(DOC)]["path"] for x in self.targets(index)))))
            group = index.data(LEVEL)
            if group.startswith("*list:"):
                key = self.docs[index.data(DOC)]["key"]
                menu.addAction("Nombre d’exemplaires…", lambda: self.set_copies(group[6:], key))
                menu.addAction("Retirer de cette liste", lambda: (self.lists[group[6:]].remove(key), self.save_state(), self.redraw()))
            menu.exec(self.view.viewport().mapToGlobal(point + QPoint(4, 4)))
            menu.deleteLater()

    def targets(self, index):
        chosen = self.view.selectedIndexes()
        return sorted(chosen, key=lambda x: x.row()) if index in chosen else [index]

    def save_state(self):
        for name, value in (("favs", sorted(self.favs)), ("recent", self.recent), ("lists", self.lists), ("opens", self.opens), ("copies", self.copies)):
            self.settings.setValue(name, json.dumps(value))
        self.settings.sync()

    def rename_list(self, name):
        new, ok = QInputDialog.getText(self, "Renommer", "Nouveau nom :", text=name)
        new = new.strip()
        if ok and new and new != name:
            if new in self.lists:
                return QMessageBox.warning(self, "Renommer", "Une liste porte déjà ce nom.")
            self.lists[new] = self.lists.pop(name)
            self.copies[new] = self.copies.pop(name, {})
            self.save_state()
            self.redraw()

    def delete_list(self, name):
        if QMessageBox.question(self, "Supprimer", f"Supprimer la liste « {name} » ?") == QMessageBox.Yes:
            self.lists.pop(name)
            self.copies.pop(name, None)
            self.save_state()
            self.redraw()

    def backup(self):
        target = QFileDialog.getSaveFileName(self, "Sauvegarder", "favoris-et-listes.json", "JSON (*.json)")[0]
        if target:
            try:
                Path(target).write_text(json.dumps({"favs": sorted(self.favs), "lists": self.lists}, ensure_ascii=False), encoding="utf-8")
            except OSError as error:
                QMessageBox.warning(self, "Sauvegarder", str(error))

    def apply_theme_auto(self, *_):
        self.apply_theme()

    def system_is_dark(self):
        hints = QApplication.styleHints()
        if hasattr(hints, "colorScheme") and hints.colorScheme() != Qt.ColorScheme.Unknown:
            return hints.colorScheme() == Qt.ColorScheme.Dark
        return self.light.color(QPalette.Window).lightness() < 128

    def apply_theme(self, preview=None):
        name = preview or CFG["theme"]
        if name == "system":
            name = CFG["dark_scheme" if self.system_is_dark() else "light_scheme"]
        self.scheme_name = name if name in scheme_names() else "Clair"
        c = scheme(self.scheme_name)
        self.dark = QColor(c["window"]).lightness() < 128
        QApplication.setStyle("Fusion")
        palette = QPalette(QColor(c["buttons"]), QColor(c["window"]))
        for role, key in (("Window", "window"), ("WindowText", "text"), ("Text", "text"), ("ButtonText", "text"),
                          ("Base", "field"), ("Button", "buttons"), ("Highlight", "selection"), ("HighlightedText", "text"),
                          ("Midlight", "hover"), ("ToolTipBase", "field"), ("ToolTipText", "text"),
                          ("PlaceholderText", "text"), ("Link", "accent")):
            palette.setColor(getattr(QPalette, role), QColor(c[key]))
        QApplication.setPalette(palette)
        QApplication.instance().setStyleSheet(build_stylesheet(c))
        self.view.viewport().update()

    def toggle_dark(self):
        self.set_setting("theme", "Clair" if self.dark else "Sombre")

    def apply_text(self):
        font = type(self.font_base)(self.font_base)
        if CFG["font"]:
            font.setFamily(CFG["font"])
        if CFG["text"]:
            font.setPointSize(max(7, CFG["text"]))
        QApplication.setFont(font)
        for widget in QApplication.allWidgets():
            widget.setFont(font)

    def build_toolbar(self):
        while self.tools.count():
            self.tools.takeAt(0)
        wanted = [b for b in CFG["buttons"] if b in BUTTONS]
        if "settings" not in wanted:
            wanted.append("settings")
        for key, widget in self.controls.items():
            widget.setVisible(key in wanted)
        for key in wanted:
            self.tools.addWidget(self.controls[key])
        self.tools.invalidate()

    def edit_categories(self, parent):
        dialog = QDialog(parent)
        dialog.setWindowTitle("Catégories")
        dialog.resize(480, 640)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Décocher pour masquer, glisser pour déplacer, double-cliquer pour renommer.", wordWrap=True))
        items = QListWidget(dragDropMode=QListWidget.InternalMove)
        layout.addWidget(items)
        grid, swatches = QGridLayout(), {}
        grid.setSpacing(6)
        layout.addLayout(grid)

        def fill():
            items.blockSignals(True)
            items.clear()
            found = {l for d in self.docs for l in d["levels"]}
            for level in sorted(set(LEVELS) | found, key=order):
                item = QListWidgetItem(label(level), items)
                item.setData(Qt.UserRole, level)
                item.setFlags(item.flags() | Qt.ItemIsEditable | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked if level in CFG["categories"].get("hidden", []) else Qt.Checked)
            items.blockSignals(False)
            for subject, button in swatches.items():
                button.setStyleSheet(f"border-left: 16px solid {subject_color(subject)}; padding: 6px 10px")

        def changed(*_):
            rows = [items.item(i) for i in range(items.count())]
            names = {x.data(Qt.UserRole): x.text().strip() for x in rows
                     if x.text().strip() not in ("", default_label(x.data(Qt.UserRole)))}
            self.set_setting("categories", {**CFG["categories"], "names": names,
                             "order": [x.data(Qt.UserRole) for x in rows],
                             "hidden": [x.data(Qt.UserRole) for x in rows if x.checkState() == Qt.Unchecked]})

        def pick(subject):
            color = QColorDialog.getColor(QColor(subject_color(subject)), dialog, default_label(subject))
            if color.isValid():
                colors = {**CFG["categories"].get("colors", {}), subject: color.name()}
                self.set_setting("categories", {**CFG["categories"], "colors": colors})
                fill()

        for n, subject in enumerate(sorted({x for d in self.docs for x in d["subjects"]})):
            swatches[subject] = button = QPushButton(default_label(subject), autoDefault=False)
            button.clicked.connect(lambda _, x=subject: pick(x))
            grid.addWidget(button, n // 2, n % 2)

        def reset():
            self.set_setting("categories", {})
            fill()
        buttons = QDialogButtonBox(QDialogButtonBox.Reset | QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Reset).setText("Réinitialiser")
        buttons.button(QDialogButtonBox.Reset).clicked.connect(reset)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        fill()
        items.itemChanged.connect(changed)
        items.model().rowsMoved.connect(changed)
        dialog.exec()
        dialog.deleteLater()

    def edit_colors(self, parent):
        snapshot = {k: CFG[k] for k in ("schemes", "theme", "light_scheme", "dark_scheme")}
        dialog = QDialog(parent)
        dialog.setWindowTitle("Couleurs")
        layout, names, warning = QVBoxLayout(dialog), QComboBox(), QLabel(wordWrap=True)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(names)
        grid, swatches = QGridLayout(), {}
        grid.setSpacing(6)
        layout.addLayout(grid)

        def show(name=None):
            name = name or names.currentText()
            names.blockSignals(True)
            names.clear()
            names.addItems(scheme_names())
            names.setCurrentText(name)
            names.blockSignals(False)
            colors = scheme(name)
            for key, button in swatches.items():
                button.setText(colors[key])
                ink = "#000000" if contrast(colors[key], "#000000") > contrast(colors[key], "#ffffff") else "#ffffff"
                button.setStyleSheet(f"background:{colors[key]};color:{ink};border-radius:6px;padding:6px 10px")
            hard = [COLORS[k] for k in ("window", "buttons", "field", "header", "hover", "selection")
                    if contrast(colors["text"], colors[k]) < 4.5]
            if contrast(colors["star"], colors["buttons"]) < 3:
                hard.append("Étoile favori")
            warning.setText("⚠ Difficile à lire sur : " + ", ".join(hard) if hard else "")
            self.apply_theme(preview=name)

        def store(name, colors):
            CFG["schemes"] = {**CFG["schemes"], name: colors}
            show(name)

        def pick(key):
            name = names.currentText()
            color = QColorDialog.getColor(QColor(scheme(name)[key]), dialog, COLORS[key])
            if color.isValid():
                store(name, {**scheme(name), key: color.name()})

        def ask(default):
            name, ok = QInputDialog.getText(dialog, "Schéma", "Nom :", text=default)
            name = name.strip()
            if ok and name in scheme_names() + ["system"]:
                QMessageBox.warning(dialog, "Schéma", "Ce nom est déjà utilisé.")
            elif ok:
                return name

        def add(source):
            name = ask("Mon schéma")
            if name:
                store(name, scheme(source))

        def remove(rename):
            old = names.currentText()
            if old in BUILTIN:
                return QMessageBox.information(dialog, "Schéma", "Les schémas intégrés ne peuvent être ni renommés ni supprimés.")
            new = ask(old) if rename else None
            if rename and not new:
                return
            if not rename and QMessageBox.question(dialog, "Supprimer", f"Supprimer « {old} » ?") != QMessageBox.Yes:
                return
            others = {k: v for k, v in CFG["schemes"].items() if k != old}
            CFG["schemes"] = {**others, new: scheme(old)} if new else others
            for key in ("theme", "light_scheme", "dark_scheme"):
                if CFG[key] == old:
                    CFG[key] = new or DEFAULTS[key]
            show(new or "Clair")

        def reset():
            CFG["schemes"] = {k: v for k, v in CFG["schemes"].items() if k != names.currentText() or k not in BUILTIN}
            show()

        def export():
            name = names.currentText()
            target = QFileDialog.getSaveFileName(dialog, "Exporter", "schema.json", "JSON (*.json)")[0]
            if target:
                try:
                    Path(target).write_text(json.dumps({"name": name, "colors": scheme(name)}, ensure_ascii=False), encoding="utf-8")
                except OSError as error:
                    QMessageBox.warning(dialog, "Exporter", str(error))

        def load():
            source = QFileDialog.getOpenFileName(dialog, "Importer", "", "JSON (*.json)")[0]
            if not source:
                return
            try:
                data = json.loads(Path(source).read_text(encoding="utf-8"))
                base, colors = str(data["name"]), {k: QColor(data["colors"][k]) for k in COLORS}
                if not all(c.isValid() for c in colors.values()):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError):
                return QMessageBox.warning(dialog, "Importer", "Fichier de schéma non valide.")
            name, n = base, 2
            while name in scheme_names() + ["system"]:
                name, n = f"{base} ({n})", n + 1
            store(name, {k: c.name() for k, c in colors.items()})

        for i, (key, text) in enumerate(COLORS.items()):
            swatches[key] = QPushButton(autoDefault=False)
            swatches[key].clicked.connect(lambda _, k=key: pick(k))
            grid.addWidget(QLabel(text), i, 0)
            grid.addWidget(swatches[key], i, 1)
        actions = QGridLayout()
        actions.setSpacing(6)
        for i, (text, action) in enumerate((("Ajouter", lambda: add("Clair")), ("Dupliquer", lambda: add(names.currentText())),
                                            ("Renommer", lambda: remove(True)), ("Supprimer", lambda: remove(False)),
                                            ("Couleurs d’origine", reset), ("Importer…", load), ("Exporter…", export))):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _, a=action: a())
            actions.addWidget(button, i // 3, i % 3)
        layout.addWidget(warning)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        names.currentTextChanged.connect(lambda name: show(name))
        show(self.scheme_name)
        if dialog.exec() != QDialog.Accepted:
            CFG.update(snapshot)
        self.settings.setValue("cfg", json.dumps(CFG))
        self.settings.sync()
        self.apply_theme()
        dialog.deleteLater()

    def set_setting(self, key, value):
        if CFG[key] == value:
            return
        CFG[key] = value
        self.settings.setValue("cfg", json.dumps(CFG))
        self.settings.sync()
        if key in ("theme", "light_scheme", "dark_scheme", "schemes"):
            self.apply_theme()
        elif key == "buttons":
            self.build_toolbar()
        elif key == "shortcuts":
            for action, shortcut in self.shortcuts.items():
                shortcut.setKey(keys(action))
            return
        elif key == "categories":
            for n in range(self.year.count()):
                if self.year.itemData(n) in LEVELS:
                    self.year.setItemText(n, label(self.year.itemData(n)))
            self.redraw()
        elif key in ("titles", "lines", "bold"):
            self.redraw()
            self.view.doItemsLayout()
        elif key in ("text", "font"):
            self.apply_text()
        elif key == "size":
            self.slider.setValue(value)
            self.resize_thumbs(value)
        elif key == "sort":
            self.sort.setCurrentIndex(self.sort.findData(value))
        elif key == "library":
            QTimer.singleShot(0, self, self.switch_library)
            return
        elif key == "ocr" and value:  # redo documents that had no text
            names = [r[0] for r in self.db.execute(
                "SELECT name FROM files WHERE failed = 0 AND name NOT IN (SELECT name FROM pages WHERE trim(body) <> '')")]
            for name in names:
                self.forget(name)
            self.db.commit()
            self.scan()
        self.redraw()

    def switch_library(self):
        folder = Path(CFG["library"]) if CFG["library"] else self.start_folder
        if find_root(folder) is None:
            QMessageBox.warning(self, "Bibliothèque", "Ce dossier n’a pas index.json et bibliothèque.")
            return
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QDialog):
                widget.close()
        self.close()
        QApplication.instance().window = window = Library(find_root(folder))
        window.start_folder = self.start_folder
        window.show()

    def reindex(self):
        for d, job, *_ in self.jobs.values():
            job.cancel()
        self.jobs, self.total = {}, 0
        try:
            for table in ("pages", "files", "ocr"):
                self.db.execute(f"DELETE FROM {table}")
            self.db.commit()
        except sqlite3.OperationalError:
            self.db.rollback()
            return QMessageBox.warning(self, "Index", "L’index est occupé. Réessaie dans un instant.")
        self.scan()
        self.redraw()

    def clear_cache(self):
        question = "Effacer les vignettes et l’index ? Les PDF, favoris et listes sont conservés."
        if QMessageBox.question(self, "Vider le cache", question) != QMessageBox.Yes:
            return
        for png in self.cache.glob("*.png"):
            if re.fullmatch(r".*\.\d{12,}\.png", png.name):
                png.unlink(missing_ok=True)
        self.pixmaps.clear()
        self.reindex()

    def open_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Paramètres")
        dialog.resize(640, 480)
        layout, tabs, forms = QVBoxLayout(dialog), QTabWidget(), {}
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(tabs)
        loaders = []
        for tab, key, text, _, choices in SETTINGS:
            if tab not in forms:
                page = QWidget()
                form = QFormLayout(page)
                form.setContentsMargins(14, 14, 14, 14)
                form.setVerticalSpacing(10)
                forms[tab] = form
                tabs.addTab(page, tab)
            if choices is bool:
                widget = QCheckBox()
                loaders.append(lambda w=widget, k=key: w.setChecked(CFG[k]))
                loaders[-1]()
                widget.toggled.connect(lambda v, k=key: self.set_setting(k, v))
            elif choices == "folder":
                widget = QPushButton(CFG[key] or "Choisir…", autoDefault=False)

                def choose(_, k=key, button=widget):
                    folder = QFileDialog.getExistingDirectory(dialog, "Dossier de la bibliothèque")
                    if folder and find_root(Path(folder)) is None:
                        QMessageBox.warning(dialog, "Bibliothèque", "Ce dossier n’a pas index.json et bibliothèque.")
                    elif folder:
                        button.setText(folder)
                        self.set_setting(k, folder)
                widget.clicked.connect(choose)
                loaders.append(lambda w=widget, k=key: w.setText(CFG[k] or "Choisir…"))
            elif isinstance(choices, tuple):
                widget = QSpinBox(minimum=choices[0], maximum=choices[1])
                loaders.append(lambda w=widget, k=key: w.setValue(CFG[k]))
                loaders[-1]()
                widget.valueChanged.connect(lambda v, k=key: self.set_setting(k, v))
            elif choices == "editor":
                widget = QPushButton("Modifier les couleurs…", autoDefault=False)

                def edit(_):
                    self.edit_colors(dialog)
                    for load in loaders:
                        load()
                widget.clicked.connect(edit)
            elif choices == "categories":
                widget = QPushButton("Modifier…", autoDefault=False)
                widget.clicked.connect(lambda _: self.edit_categories(dialog))
            elif choices == "shortcuts":
                widget = QWidget()
                rows, edits = QFormLayout(widget), {}

                def fill(e=edits):
                    for action, edit in e.items():
                        edit.setKeySequence(keys(action))

                def assign(action, edit):
                    chosen = edit.keySequence()
                    chosen = QKeySequence(chosen[0]) if chosen.count() else chosen
                    text = chosen.toString(QKeySequence.PortableText)
                    problem = shortcut_problem(action, text)
                    if problem:
                        QMessageBox.warning(dialog, "Raccourci", problem)
                    else:
                        self.set_setting("shortcuts", {**CFG["shortcuts"], action: text})
                    edit.setKeySequence(keys(action))
                    edit.clearFocus()
                for action, (name, _) in ACTIONS.items():
                    edits[action] = edit = QKeySequenceEdit()
                    edit.editingFinished.connect(lambda a=action, w=edit: assign(a, w))
                    rows.addRow(name, edit)
                restore = QPushButton("Raccourcis par défaut", autoDefault=False)

                def defaults(_, f=fill):
                    self.set_setting("shortcuts", {})
                    f()
                restore.clicked.connect(defaults)
                rows.addRow(restore)
                fill()
                loaders.append(fill)
            elif choices == "buttons":
                widget = QListWidget(dragDropMode=QListWidget.InternalMove, minimumHeight=260)

                def fill(w=widget):
                    w.blockSignals(True)
                    w.clear()
                    for name in CFG["buttons"] + [b for b in BUTTONS if b not in CFG["buttons"]]:
                        item = QListWidgetItem(BUTTONS.get(name, name), w)
                        item.setData(Qt.UserRole, name)
                        if name != "settings":
                            item.setCheckState(Qt.Checked if name in CFG["buttons"] else Qt.Unchecked)
                    w.blockSignals(False)

                def changed(*_, w=widget):
                    items = [w.item(i) for i in range(w.count())]
                    self.set_setting("buttons", [x.data(Qt.UserRole) for x in items
                                     if x.data(Qt.UserRole) == "settings" or x.checkState() == Qt.Checked])
                fill()
                loaders.append(fill)
                widget.itemChanged.connect(changed)
                widget.model().rowsMoved.connect(changed)
            else:
                widget = QComboBox()

                def fill(w=widget, k=key, c=choices):
                    w.blockSignals(True)
                    w.clear()
                    if c in ("theme", "scheme"):
                        pairs = ([("Système", "system")] if c == "theme" else []) + [(n, n) for n in scheme_names()]
                    elif c == "font":
                        pairs = [("Système", "")] + [(n, n) for n in QFontDatabase.families()]
                    else:
                        pairs = c
                    for label_, value in pairs:
                        w.addItem(label_, value)
                    w.setCurrentIndex(w.findData(CFG[k]))
                    w.blockSignals(False)
                fill()
                loaders.append(fill)
                widget.currentIndexChanged.connect(lambda _, w=widget, k=key: self.set_setting(k, w.currentData()))
            widget.setObjectName(key)
            forms[tab].addRow(text, widget)
        for text, action in (("Chercher les doublons…", self.show_duplicates), ("Réindexer", self.reindex), ("Vider le cache…", self.clear_cache)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(action)
            forms["Bibliothèque"].addRow(button)
        forms["Indexation"].addRow(QLabel(tesseract_status(), wordWrap=True))

        def reset():
            for key, value in DEFAULTS.items():
                if key == "schemes":  # keep personal schemes, restore built-in colours
                    value = {k: v for k, v in CFG[key].items() if k not in BUILTIN}
                self.set_setting(key, value)
            for load in loaders:
                load()
        buttons = QDialogButtonBox(QDialogButtonBox.RestoreDefaults | QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.RestoreDefaults).setText("Valeurs par défaut")
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(reset)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def toggle_panel(self):
        self.panel.setVisible(self.panel.isHidden())
        self.previewed = None
        self.preview_delay.start()

    def show_preview(self):
        index = self.view.currentIndex()
        if self.panel.isHidden():
            return
        i = index.data(DOC) if index.isValid() else None
        doc = self.docs[i] if i is not None and i < len(self.docs) else None
        if doc and doc["png"] == self.previewed:
            return
        self.previewed = doc["png"] if doc else None
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        title = QLabel(doc["title"] if doc else "Clique sur un document. Double-clic pour l’ouvrir.", wordWrap=True)
        title.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(title)
        if doc:
            try:
                with pymupdf.open(doc["path"]) as pdf:
                    widths = [pdf[n].rect.width for n in range(min(3, len(pdf)))]
                for n, width in enumerate(widths):
                    image = page_image(doc["path"], n, int(72 * 500 / width), False)
                    page = QLabel(alignment=Qt.AlignCenter)
                    page.setPixmap(QPixmap.fromImage(image).scaledToWidth(240, Qt.SmoothTransformation))
                    page.setStyleSheet("border: 1px solid rgba(128,128,128,0.25); border-radius: 6px; padding: 4px;")
                    layout.addWidget(page)
            except Exception:
                self.previewed = None
                layout.addWidget(QLabel("Aperçu impossible pour le moment."))
        layout.addStretch()
        self.panel.setWidget(content)

    def reorder_list(self, name):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Glisse les documents : {name}")
        dialog.resize(450, 500)
        items = QListWidget()
        items.setDragDropMode(QListWidget.InternalMove)
        for key in self.lists[name]:
            items.addItem(key)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(items)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            self.lists[name] = [items.item(r).text() for r in range(items.count())]
            self.save_state()
            self.redraw()
        dialog.deleteLater()

    def dragEnterEvent(self, event):
        if event.source() is None and any(u.toLocalFile().lower().endswith(".pdf") for u in event.mimeData().urls()):
            event.setDropAction(Qt.CopyAction)  # never move the original
            event.accept()

    def dropEvent(self, event):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")]
        paths = [p for p in paths if not p.name.startswith("._")]
        event.setDropAction(Qt.CopyAction)
        event.accept()
        QTimer.singleShot(0, self, lambda: self.ask_import(paths))  # let Explorer finish the drop

    def ask_import(self, paths):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Ajouter {len(paths)} PDF")
        dialog.resize(520, 420)
        layout, row = QVBoxLayout(dialog), QHBoxLayout()
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        levels = ["petite_enfance", "préscolaire"] + [f"primaire_{n}" for n in range(1, 7)] + [f"secondaire_{n}" for n in range(1, 6)]
        subjects = {"français", "mathématique", "sciences", "anglais_langue_seconde", "musique", "activités_thématiques"}
        subjects |= {x for d in self.docs for x in d["subjects"]}
        boxes = []
        for values in (levels, sorted(subjects - {"autres"})):
            box = QListWidget(selectionMode=QListWidget.MultiSelection)
            for value in values:
                box.addItem(label(value))
                box.item(box.count() - 1).setData(Qt.UserRole, value)
            row.addWidget(box)
            boxes.append(box)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(QLabel("Choisis l’année et la matière (rien = « autres »)."))
        layout.addLayout(row)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            chosen = [[x.data(Qt.UserRole) for x in b.selectedItems()] or ["autres"] for b in boxes]
            added, skipped = self.import_files(paths, *chosen)
            QMessageBox.information(self, "Ajout", f"{len(added)} PDF ajouté(s)." + ("\nNon ajoutés :\n" + "\n".join(skipped) if skipped else ""))
        dialog.deleteLater()

    def import_files(self, paths, levels, subjects):
        """Copy PDFs into the library and record them. Returns (added names, problems)."""
        index, added, skipped = self.root / "index.json", [], []
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            shutil.copy2(index, self.root / f"index.backup-{time.time_ns()}.json")
        except (OSError, ValueError) as error:
            return [], [f"index.json illisible ou non sauvegardé : {error}"]
        taken = {nfc(f).casefold() for v in data.values() if isinstance(v, dict) for f in v["fichiers"]}
        taken |= {nfc(p.name).casefold() for p in self.lib.iterdir()}
        for source in paths:
            target = None
            try:
                if source.resolve().parent == self.lib.resolve():
                    raise ValueError("déjà dans la bibliothèque")
                with pymupdf.open(source) as pdf:
                    if not pdf.is_pdf or not len(pdf):
                        raise ValueError("PDF vide ou invalide")
                name, n = source.stem + ".pdf", 2
                while nfc(name).casefold() in taken:
                    name, n = f"{source.stem} ({n}).pdf", n + 1
                with open(source, "rb") as original, open(self.lib / name, "xb") as copy:  # "x": never overwrite
                    target = self.lib / name
                    shutil.copyfileobj(original, copy)
                taken.add(nfc(name).casefold())
                added.append(name)
                data["local:" + name] = {"fichiers": [name], "niveaux": levels, "matieres": subjects}
            except Exception as error:
                if target:
                    target.unlink(missing_ok=True)
                skipped.append(f"{source.name} : {error}")
        if added:
            try:
                temp = self.root / "index.json.tmp"
                temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(temp, index)
            except OSError as error:
                for name in added:
                    (self.lib / name).unlink(missing_ok=True)
                return [], skipped + [f"index.json non mis à jour : {error}"]
            self.scan()
            self.redraw()
        return added, skipped

    def edit_document(self, i):
        if self.edits is None:
            return QMessageBox.warning(self, "Modifier", "modifications.json est illisible : corrige-le ou renomme-le.")
        doc = self.docs[i]
        key, mine = doc["key"], self.edits.get(doc["key"], {})
        dialog = QDialog(self)
        dialog.setWindowTitle("Modifier le document")
        dialog.resize(1150, 750)
        layout, editor = QHBoxLayout(dialog), QWidget()
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        form, row = QFormLayout(editor), QHBoxLayout()
        title, tags = QLineEdit(doc["title"]), QLineEdit(", ".join(mine.get("tags", [])))
        notes = QPlainTextEdit(mine.get("notes", ""))
        pdf = QPdfDocument(dialog)
        pdf.load(str(doc["path"]))
        page_count = pdf.pageCount()
        saved_corrections = mine.get("corrige_pages", [])
        corrected_pages = {page for page in saved_corrections
                           if type(page) is int and 1 <= page <= page_count} if isinstance(saved_corrections, list) else set()
        preview, preview_layout = QWidget(), QVBoxLayout()
        preview.setLayout(preview_layout)
        page_bar = QHBoxLayout()
        page_number = QSpinBox(minimum=1, maximum=max(1, page_count), suffix=f" / {page_count}")
        page_type = QCheckBox("Page de corrigé")
        page_bar.addWidget(QLabel("Page"))
        page_bar.addWidget(page_number)
        page_bar.addWidget(page_type)
        preview_layout.addLayout(page_bar)
        page_view = QPdfView(preview)
        page_view.setDocument(pdf)
        page_view.setPageMode(QPdfView.PageMode.SinglePage)
        page_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        preview_layout.addWidget(page_view)
        dialog.finished.connect(pdf.close)

        def show_page(number):
            page_type.blockSignals(True)
            page_type.setChecked(number in corrected_pages)
            page_type.blockSignals(False)
            if page_count:
                page_view.pageNavigator().jump(number - 1, QPointF(), 0)

        def mark_page(checked):
            if checked:
                corrected_pages.add(page_number.value())
            else:
                corrected_pages.discard(page_number.value())

        page_number.setEnabled(bool(page_count))
        page_type.setEnabled(bool(page_count))
        page_view.setVisible(bool(page_count))
        if not page_count:
            preview_layout.addWidget(QLabel("Aperçu PDF indisponible."))
        page_number.valueChanged.connect(show_page)
        page_type.toggled.connect(mark_page)
        show_page(page_number.value())
        boxes = []
        everything = (LEVELS, sorted(set(SUBJECT_COLORS) | {x for d in self.docs for x in d["subjects"]}))
        for values, chosen, text in zip(everything, (doc["levels"], doc["subjects"]), (label, default_label)):
            box = QListWidget(selectionMode=QListWidget.MultiSelection)
            for value in dict.fromkeys([*values, *chosen]):
                item = QListWidgetItem(text(value), box)
                item.setData(Qt.UserRole, value)
                item.setSelected(value in chosen)
            row.addWidget(box)
            boxes.append(box)
        form.addRow("Titre", title)
        form.addRow(row)
        form.addRow("Étiquettes (virgules)", tags)
        form.addRow("Notes", notes)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        layout.addWidget(editor)
        layout.addWidget(preview, 1)
        if dialog.exec() == QDialog.Accepted:
            levels, subjects = ([x.data(Qt.UserRole) for x in b.selectedItems()] or ["autres"] for b in boxes)
            edits = {**self.edits, key: {"title": title.text().strip(), "niveaux": levels, "matieres": subjects,
                     "tags": [t.strip() for t in tags.text().split(",") if t.strip()], "notes": notes.toPlainText().strip(),
                     "corrige_pages": sorted(corrected_pages)}}
            try:
                temp = self.root / "modifications.json.tmp"
                temp.write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(temp, self.root / "modifications.json")
                self.scan()
                self.redraw()
            except OSError as error:
                QMessageBox.warning(self, "Modifier", f"Non enregistré : {error}")
        dialog.deleteLater()

    def trash(self, paths):
        names = "\n".join(p.name for p in paths[:10]) + ("\n…" if len(paths) > 10 else "")
        if QMessageBox.question(self, "Corbeille", f"Envoyer {len(paths)} PDF à la corbeille ?\n{names}") != QMessageBox.Yes:
            return
        failed = [p.name for p in paths if not QFile(str(p)).moveToTrash()]
        if failed:
            QMessageBox.warning(self, "Corbeille", "Impossible de déplacer (fichier ouvert ?) :\n" + "\n".join(failed))
        self.scan()
        self.redraw()

    def duplicate_groups(self):
        """Byte-identical PDFs, from the hashes saved while indexing."""
        groups = {}
        for name, digest in self.db.execute("SELECT name, hash FROM files WHERE hash IS NOT NULL"):
            if name in self.number:
                groups.setdefault(digest, []).append(name)
        return [sorted(g) for g in groups.values() if len(g) > 1]

    def show_duplicates(self):
        groups = self.duplicate_groups()
        if not groups:
            later = " L’indexation n’est pas terminée." if self.jobs else ""
            return QMessageBox.information(self, "Doublons", "Aucun doublon trouvé." + later)
        dialog = QDialog(self)
        dialog.setWindowTitle("Doublons : coche les copies à retirer")
        dialog.resize(560, 520)
        layout, items = QVBoxLayout(dialog), QListWidget()
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(items)
        for n, group in enumerate(groups):
            for name in group:
                item = QListWidgetItem(f"Groupe {n + 1} : {name}", items)
                item.setData(Qt.UserRole, (n, name))
                item.setCheckState(Qt.Unchecked)
        button = QPushButton("Mettre à la corbeille…")
        button.setObjectName("primary")
        layout.addWidget(button)

        def remove():
            picked = [items.item(r).data(Qt.UserRole) for r in range(items.count()) if items.item(r).checkState() == Qt.Checked]
            if any(sum(p[0] == n for p in picked) == len(g) for n, g in enumerate(groups)):
                return QMessageBox.warning(dialog, "Doublons", "Garde au moins une copie de chaque groupe.")
            if picked:
                dialog.accept()
                self.trash([self.docs[self.number[name]]["path"] for _, name in picked])
        button.clicked.connect(remove)
        dialog.exec()
        dialog.deleteLater()

    def set_copies(self, name, key):
        current = self.copies.get(name, {}).get(key, 1)
        number, ok = QInputDialog.getInt(self, "Exemplaires", f"Exemplaires dans « {name} » :", current, 1, 99)
        if ok:
            self.copies[name] = {**self.copies.get(name, {}), key: number}
            self.save_state()
            self.redraw()

    def selection(self):
        rows = sorted(self.view.selectedIndexes(), key=lambda x: x.row())
        paths = list(dict.fromkeys(self.docs[x.data(DOC)]["path"] for x in rows))
        if not paths:
            QMessageBox.information(self, "Sélection", f"Sélectionne des documents avec {CMD}clic.")
        return paths

    def print_selection(self):
        paths = self.selection()
        if paths:
            self.print_paths(paths)

    def print_paths(self, paths):
        corrected_pages = {str(doc["path"]): doc["corrige_pages"] for doc in self.docs if doc["path"] in paths}
        print_files(self, paths, corrected_pages)

    def add_to_list(self, index):
        keys = [self.docs[x.data(DOC)]["key"] for x in self.targets(index)]
        name, ok = QInputDialog.getItem(self, "Liste", "Nom de la liste :", sorted(self.lists), 0, True)
        if ok and name.strip():
            entries = self.lists.setdefault(name.strip(), [])
            entries.extend(k for k in dict.fromkeys(keys) if k not in entries)
            self.save_state()
            self.redraw()

    def print_list(self, name):
        counts = self.copies.get(name, {})
        found = [k for k in self.lists[name] if k in self.number]
        paths = [self.docs[self.number[k]]["path"] for k in found for _ in range(counts.get(k, 1))]
        missing = len(self.lists[name]) - len(found)
        if missing:
            QMessageBox.warning(self, "Liste", f"{missing} document(s) introuvable(s) seront ignorés.")
        if paths:
            self.print_paths(paths)

    def choose_list(self):
        if not self.lists:
            return QMessageBox.information(self, "Listes", "Fais un clic droit sur un document pour créer une liste.")
        name, ok = QInputDialog.getItem(self, "Imprimer", "Liste :", sorted(self.lists), 0, False)
        if ok:
            self.print_list(name)

    def export(self):
        paths = self.selection()
        if not paths:
            return
        target = QFileDialog.getSaveFileName(self, "Exporter", "selection.pdf", "PDF (*.pdf)")[0]
        if not target:
            return
        if Path(target).resolve().parent == self.lib.resolve():
            return QMessageBox.warning(self, "Exporter", "Choisis un dossier hors de la bibliothèque.")
        box = progress(self, "Exportation…", len(paths))
        try:
            with pymupdf.open() as out:
                for n, path in enumerate(paths):
                    QApplication.processEvents()
                    if box.wasCanceled():
                        return
                    with pymupdf.open(path) as source:
                        out.insert_pdf(source)
                    box.setValue(n + 1)
                out.save(target)
        except Exception as error:
            QMessageBox.warning(self, "Exporter", f"Échec de l’exportation.\n{error}")
        finally:
            box.close()

    def clear(self):
        self.search.clear()
        for box in (self.year, self.cycle, self.subject):
            box.setCurrentIndex(0)

    def expand(self, everything):
        self.active.clear()
        if everything:
            self.active.update(self.shown_levels)
        self.redraw()

    def focus_first(self):
        self.refresh()
        model = self.view.model()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if index.data(HEADER):
                if index.data(HEADER) not in self.active:
                    self.active.add(index.data(HEADER))
                    return self.focus_first()
            else:
                self.view.setCurrentIndex(index)
                return self.view.setFocus()

    def resize_thumbs(self, value):
        self.size_px = value
        self.pixmaps.clear()
        self.view.doItemsLayout()
        self.view.viewport().update()

    def thumbnail(self, doc):
        path = doc["png"]
        if path not in self.pixmaps and path not in self.running:
            self.queue[path] = doc
            self.thumbs.start()
        return self.pixmaps.get(path)

    def render(self):
        for path, (doc, job) in list(self.running.items()):
            if job.done():
                del self.running[path]
                if job.exception() or not doc["png"].exists():
                    self.tries[path] = self.tries.get(path, 0) + 1
                    if self.tries[path] < 3:
                        continue  # asked again at the next repaint
                elif job.result():
                    self.report(doc["path"])
                box = QSize(self.size_px, int(self.size_px * 1.3))
                pix = QPixmap(str(doc["png"]))
                self.pixmaps[path] = pix if pix.isNull() else pix.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.view.viewport().update()
        while self.queue and len(self.running) < 4:
            path, doc = self.queue.popitem()  # newest first: what is on screen now
            self.running[path] = doc, self.paint_submit(work, str(doc["path"]), str(doc["png"]), False)
        if not self.running and not self.queue:
            self.thumbs.stop()

    def closeEvent(self, event):
        for name, value in (("favs", json.dumps(sorted(self.favs))), ("recent", json.dumps(self.recent)),
                            ("opened", json.dumps(sorted(self.opened))), ("lists", json.dumps(self.lists)),
                            ("geometry", self.saveGeometry()), ("query", self.search.text()), ("panel", "0" if self.panel.isHidden() else "1"), ("opens", json.dumps(self.opens)), ("year", self.year.currentData()),
                            ("cycle", self.cycle.currentData()), ("subject", self.subject.currentData())):
            self.settings.setValue(name, value)
        self.watcher.stop()
        self.collector.stop()
        self.collect()  # keep results that are already finished
        self.thumbs.stop()
        for pool in (self.pool, self.painter_pool):
            # kill workers so a long OCR job cannot block closing
            for process_ in list((pool._processes or {}).values()):
                process_.terminate()
            pool.shutdown(wait=True, cancel_futures=True)
        self.db.commit()
        event.accept()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    app = QApplication(sys.argv)
    app.setOrganizationName("bibliotheque")
    app.setApplicationName("bureau")
    icon_path = Path(resource_path("assets/images/biblio.png"))
    app_icon = QIcon(str(icon_path))
    if app_icon.isNull():
        QMessageBox.critical(None, "Bibliothèque", f"Icône de l’application introuvable ou illisible :\n{icon_path}")
        sys.exit(1)
    app.setWindowIcon(app_icon)
    try:
        start = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
        store = QSettings("bibliotheque", "bureau")
        load_settings(store)
        chosen = Path(CFG["library"]) if CFG["library"] and len(sys.argv) == 1 else None
        root = (chosen and chosen.is_dir() and find_root(chosen)) or find_root(start)
        if root is None:
            root = create_default_library()
        app.window = window = Library(root)
        window.start_folder = root
    except (OSError, StopIteration, ValueError) as error:
        QMessageBox.critical(None, "Bibliothèque", f"index.json ou le dossier bibliothèque est introuvable ou illisible.\n{error}")
        sys.exit(1)
    if not window.settings.value("geometry"):
        window.resize(1150, 800)
    window.show()
    if (not any(path.suffix.lower() == ".pdf" for path in window.lib.iterdir())
            and not store.value("pdf_setup_prompted", False, type=bool)):
        pdf_folder = window.lib
        answer = QMessageBox.question(
            window,
            "Bibliothèque prête",
            f"Votre bibliothèque a été créée.\n\n"
            f"Ajoutez vos fichiers PDF ici :\n{pdf_folder}\n\n"
            "L’application détectera automatiquement les PDF ajoutés.\n"
            "Voulez-vous ouvrir ce dossier dans l’Explorateur ?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf_folder))):
            QMessageBox.warning(window, "Bibliothèque", f"Impossible d’ouvrir le dossier :\n{pdf_folder}")
        store.setValue("pdf_setup_prompted", True)
    sys.exit(app.exec())