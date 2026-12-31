"""Settings state, shortcut rules, labels, and visual configuration."""
# Path from repository root: bureau/config.py
import json
import re

from .constants import ACTIONS, BUILTIN, COLORS, LEVELS, MAC, SETTINGS, SUBJECT_COLORS, CMD

from ._qt import QApplication, QColor, QFont, QFontDatabase, QKeySequence, Qt
from .i18n import school_year, tr

def scheme(name):
    return {**BUILTIN.get(name, BUILTIN["Clair"]), **CFG["schemes"].get(name, {})}

def scheme_names():
    return list(BUILTIN) + [n for n in CFG["schemes"] if n not in BUILTIN]

def build_stylesheet(c):
    is_dark = QColor(c["window"]).lightness() < 128
    hairline = "#33373f" if is_dark else "#e1e4e8"
    edge = "#767d89" if is_dark else "#80868f"  # the outline of a control: 3:1 against the window
    # white or black, whichever reads on the accent
    on_accent = max(("#ffffff", "#000000"), key=lambda ink: contrast(ink, c["accent"]))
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
        border: 1px solid {edge};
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
        border: 1px solid {edge};
        border-radius: 4px;
        padding: 5px 11px;
    }}
    QPushButton:hover {{
        background-color: {c["hover"]};
    }}
    QPushButton:pressed {{
        background-color: {c["selection"]};
    }}
    QPushButton#pill {{
        border-radius: 11px;
        padding: 3px 10px;
    }}
    QPushButton#pill:checked, QPushButton#pill[active="true"] {{
        background-color: {c["selection"]};
        border-color: {c["accent"]};
    }}
    QPushButton#primary {{
        background-color: {c["accent"]};
        color: {on_accent};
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
    /* where the keyboard is: a thicker border, the padding giving back its width */
    QPushButton:focus {{
        border: 2px solid {c["accent"]};
        padding: 4px 10px;
    }}
    QPushButton#pill:focus {{
        padding: 2px 9px;
    }}
    QPushButton#primary:focus {{
        border-color: {c["text"]};
    }}
    /* a background, not a border: a border would cut the end of the text */
    QCheckBox:focus, QRadioButton:focus, QSlider:focus {{
        background-color: {c["selection"]};
    }}
    QListView:focus, QListWidget:focus, QTreeView:focus, QTableView:focus, QTextEdit:focus {{
        border: 2px solid {c["accent"]};
    }}
    QTabBar:focus::tab:selected {{
        background-color: {c["selection"]};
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
    QScrollArea#plain {{
        background-color: {c["window"]};
        border: none;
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
        return tr("Utilise {0} avec une autre touche (Ctrl+Alt sert à taper des caractères).").format(CMD)
    if "Ctrl" in mods and (key in ("A", "C", "V", "X", "Z", "Y") and "Shift" not in mods or key == "Z" or key in (
            "Q", "Left", "Right", "Up", "Down", "Home", "End", "PgUp", "PgDown", "Tab", "Backtab", "Space",
            "Return", "Enter", "Esc", "Backspace", "Del", "Ins")):
        return tr("Cette combinaison est réservée à la saisie ou à la navigation.")
    for other, (name, _) in ACTIONS.items():
        if other != action and keys(other).toString(QKeySequence.PortableText) == text:
            return tr("Déjà utilisé par « {0} ».").format(name)

def subject_color(subject):
    return CFG["categories"].get("colors", {}).get(subject, SUBJECT_COLORS.get(subject, "#808080"))

DEFAULTS = {key: default for _, key, _, default, _ in SETTINGS}

CFG = dict(DEFAULTS)

BASE_LOOK = []

def style_font(widget, role=None):
    """Give a widget a font that follows the text settings. role: "mono", "title" or "heading".
    Without one, the widget's recorded role is applied again."""
    if role:
        widget.setProperty("fontRole", role)
    role = widget.property("fontRole")
    font = QFont(QApplication.font())
    if role == "mono":
        mono, size = QFontDatabase.systemFont(QFontDatabase.FixedFont), font.pointSizeF()
        if size > 0:
            mono.setPointSizeF(size)
        font = mono
    elif role in ("title", "heading"):
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * (1.25 if role == "title" else 1.15))
        font.setBold(role == "title")
    widget.setFont(font)

def read_saved(store):
    """The settings saved in a workspace's store, as written there."""
    try:
        saved = json.loads(store.value("cfg", "{}"))
    except ValueError:
        saved = {}
    if not saved:  # settings from the previous version
        saved = {"size": int(store.value("size", 165)), "sort": store.value("sort", "title"),
                 "theme": "dark" if store.value("dark", "0") == "1" else "system"}
    return saved

def load_settings(store):
    saved = read_saved(store)
    CFG.clear()
    CFG.update(DEFAULTS)
    CFG.update({k: v for k, v in saved.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    CFG["theme"] = {"light": "Clair", "dark": "Sombre"}.get(CFG["theme"], CFG["theme"])
    if not store.value("planner_buttons", False, type=bool):  # show the new buttons once to existing users
        new = [b for b in ("planner", "importzip") if b not in CFG["buttons"]]
        at = CFG["buttons"].index("backup") if "backup" in CFG["buttons"] else len(CFG["buttons"])
        CFG["buttons"] = CFG["buttons"][:at] + new + CFG["buttons"][at:]
        if "buttons" in saved:
            store.setValue("cfg", json.dumps(CFG))
        store.setValue("planner_buttons", True)
    if not store.value("restore_buttons", False, type=bool):
        buttons = [b for b in CFG["buttons"] if b not in ("addpdf", "restore")]
        buttons.insert(1 if buttons[:1] == ["panel"] else 0, "addpdf")
        buttons.insert(buttons.index("backup") + 1 if "backup" in buttons else len(buttons), "restore")
        CFG["buttons"] = buttons
        if "buttons" in saved:
            store.setValue("cfg", json.dumps(CFG))
        store.setValue("restore_buttons", True)
    if not store.value("newfile_button", False, type=bool):
        if "newfile" not in CFG["buttons"]:
            at = CFG["buttons"].index("addpdf") + 1 if "addpdf" in CFG["buttons"] else 0
            CFG["buttons"] = CFG["buttons"][:at] + ["newfile"] + CFG["buttons"][at:]
            if "buttons" in saved:
                store.setValue("cfg", json.dumps(CFG))
        store.setValue("newfile_button", True)
    if not store.value("newgroup_button", False, type=bool):
        if "newgroup" not in CFG["buttons"]:
            at = CFG["buttons"].index("newfile") + 1 if "newfile" in CFG["buttons"] else 0
            CFG["buttons"] = CFG["buttons"][:at] + ["newgroup"] + CFG["buttons"][at:]
            if "buttons" in saved:
                store.setValue("cfg", json.dumps(CFG))
        store.setValue("newgroup_button", True)

SEP = " › "  # between a category and its sub-category
# "literal": groups are the folders of the user's home, shown and sorted under their real names
FOLDERS = {"literal": False}


def chain(level):
    """The category and its parents: ["A", "A › B", "A › B › C"]."""
    if level.startswith("*"):
        return [level]
    parts = level.split(SEP)
    return [SEP.join(parts[:n]) for n in range(1, len(parts) + 1)]


def label(level):
    if FOLDERS["literal"] and not level.startswith("*"):
        return tr("Autres") if level == "autres" else level
    custom = CFG["categories"].get("names", {}).get(level)
    if SEP in level and not level.startswith("*"):
        parent, _, leaf = level.rpartition(SEP)
        # A custom name replaces the last part only (older settings stored the whole path)
        return label(parent) + SEP + (custom.split(SEP)[-1] if custom else default_label(leaf))
    return custom or default_label(level)

def level_color(level):
    """The colour of a group, or of its closest parent that has one. None if there is none."""
    colors = CFG["categories"].get("level_colors", {})
    if level.startswith("*"):
        return None
    return next((colors[x] for x in reversed(chain(level)) if x in colors), None)

def default_label(level):
    if level == "*best":
        return tr("Meilleurs résultats")
    if level.startswith("*list:"):
        return tr("Liste : ") + level[6:]
    if level in ("*fav", "*recent"):
        return tr("★ Favoris") if level == "*fav" else tr("Ouverts récemment")
    if level == "autres":
        return tr("Autres")
    kind, _, n = level.partition("_")
    if kind == "primaire" and n:
        return tr("Primaire") + ", " + school_year(int(n))
    text = level.replace("_", " ")
    return text[:1].upper() + text[1:]

def order(level):
    if level.startswith("*"):
        return {"*best": 0, "*fav": 1, "*recent": 2}.get(level, 3), 0, level
    if FOLDERS["literal"]:  # alphabetical, and fast with thousands of folders
        return 4, level == "autres", level.casefold()
    custom = CFG["categories"].get("order", [])
    everything = custom + [l for l in LEVELS if l not in custom]
    return 4, everything.index(level) if level in everything else len(everything), level