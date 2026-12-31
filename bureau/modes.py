"""Simple, Advanced and Custom interface modes: which groups of features are shown.
A mode only hides or shows controls. It never changes another setting, an index or a file."""
# Path from repository root: bureau/modes.py
import json

from . import guide, workspaces
from ._qt import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QPushButton, QRadioButton, QVBoxLayout,
                  QWidget)
from .config import read_saved
from .constants import SETTINGS as APP_SETTINGS
from .i18n import tr

FEATURES = {
    "teacher": tr("Enseignement : imprimer le corrigé, les exercices ou un livret, pages de corrigé, outils PDF"),
    "organize": tr("Organisation : listes, marqueurs, déplacements, suivi, archives et corbeille"),
    "search": tr("Recherche avancée : vues enregistrées, filtres d’état, similaires, synonymes, doublons"),
    "output": tr("Impression et export avancés : livret, en-têtes, export PDF, ZIP et sommaires"),
    "ocr": tr("Réglages de reconnaissance de texte (OCR)"),
    "planner": tr("Planificateur de la semaine"),
    "windows": tr("Aperçu détaché et comparaison de documents"),
    "projects": tr("Projets, code et outils PDF"),
    "routing": tr("Choix des applications par format (« Ouvrir avec »)"),
    "customize": tr("Personnalisation : couleurs, police, barre d’outils et raccourcis"),
}
MODES = {
    "simple": (tr("Simple"), tr("Parcourir, chercher, apercevoir et imprimer.")),
    "teacher": (tr("Enseignant"), tr("Corrigés, livrets, listes, planificateur, exports et outils PDF.")),
    "advanced": (tr("Avancé"), tr("Toutes les fonctions.")),
    "custom": (tr("Personnalisé"), tr("Les fonctions que tu coches.")),
}
# The groups of the Enseignant mode
TEACHER = ("teacher", "organize", "search", "output", "ocr", "planner", "windows")
# What needs a feature group. Anything not listed is always shown.
BUTTONS = {"export": "output", "importzip": "output", "plist": "organize", "backup": "organize",
           "restore": "organize", "planner": "planner"}
SETTINGS = {"ocr": "ocr", "synonyms": "search", "best": "search", "ask_app": "routing", "app_routes": "routing",
            "categories": "organize", "buttons": "customize", "schemes": "customize", "light_scheme": "customize",
            "dark_scheme": "customize", "shortcuts": "customize", "font": "customize", "bold": "customize",
            "lines": "customize"}

# How this computer account shows the application, for every workspace and user
CURRENT = {"mode": "advanced", "features": list(FEATURES)}


def load():
    """Unknown or unreadable choices show everything."""
    try:
        saved = json.loads(workspaces.registry().value("interface", "{}"))
        mode, features = saved.get("mode"), saved.get("features")
    except (ValueError, TypeError, AttributeError):
        mode, features = None, None
    CURRENT["mode"] = mode if mode in MODES else "advanced"
    CURRENT["features"] = [f for f in FEATURES if f in features] if isinstance(features, list) else list(FEATURES)


def save(mode, features=None):
    """features: the Custom choice. It is kept while another mode is used."""
    CURRENT["mode"] = mode
    if features is not None:
        CURRENT["features"] = [f for f in FEATURES if f in features]
    store = workspaces.registry()
    store.setValue("interface", json.dumps(CURRENT))
    store.sync()


def visible(feature):
    """True if the group is shown. None is for what is always there."""
    if feature is None or CURRENT["mode"] == "advanced":
        return True
    if CURRENT["mode"] == "teacher":
        return feature in TEACHER
    return CURRENT["mode"] == "custom" and feature in CURRENT["features"]


def teaching():
    """True if the teacher actions are shown. The advanced mode keeps them to the Enseignant workspace."""
    return visible("teacher") and (CURRENT["mode"] != "advanced" or workspaces.is_teacher())


def merge_buttons(before, chosen):
    """The toolbar buttons after editing the ones shown. Hidden ones keep their place."""
    merged = list(chosen)
    for at, name in enumerate(before):
        if not visible(BUTTONS.get(name)) and name not in merged:
            merged.insert(min(at, len(merged)), name)
    return merged


class Choice(QWidget):
    """The modes and the Custom groups. changed(mode, features) is called on a click."""
    def __init__(self, changed=None):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.changed, self.modes, self.boxes = changed, {}, {}
        for key, (name, about) in MODES.items():
            self.modes[key] = button = QRadioButton(f"{name} : {about}")
            button.setChecked(key == CURRENT["mode"])
            button.clicked.connect(lambda _: self.apply())
            layout.addWidget(button)
        self.details = QWidget()
        column = QVBoxLayout(self.details)
        column.setContentsMargins(24, 0, 0, 0)
        for key, text in FEATURES.items():
            self.boxes[key] = box = QCheckBox(text)
            box.setChecked(key in CURRENT["features"])
            box.clicked.connect(lambda _: self.apply())
            column.addWidget(box)
        layout.addWidget(self.details)
        self.details.setVisible(self.mode() == "custom")

    def mode(self):
        return next(key for key, button in self.modes.items() if button.isChecked())

    def features(self):
        return [key for key, box in self.boxes.items() if box.isChecked()]

    def apply(self):
        self.details.setVisible(self.mode() == "custom")
        if self.changed:
            self.changed(self.mode(), self.features())


def needs_onboarding():
    """True on a first installation. Call before the workspaces are set up. An installation
    that predates the modes keeps showing everything, without being asked."""
    registry = workspaces.registry()
    if registry.value("interface", ""):
        return False
    if workspaces.all_spaces() or workspaces.store_for("enseignant", workspaces.primary_user()).allKeys():
        save("advanced")
        return False
    return True


def scope_choice():
    """The "Analyser" setting of the library, without the choice that needs a list of folders."""
    choices = next(choices for _, key, _, _, choices in APP_SETTINGS if key == "scope")
    box = QComboBox()
    for text, value in choices:
        if value != "custom":
            box.addItem(text, value)
    return box


def save_scope(value):
    """Written where the settings dialog writes it, for the current workspace."""
    store = workspaces.store_for()
    if value != "library":  # the default needs nothing saved
        store.setValue("cfg", json.dumps({**read_saved(store), "scope": value}))
        store.sync()


def welcome(parent=None):
    """The one first-run dialog: what the application does, the interface mode and what is analysed."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Bienvenue"))
    dialog.setMinimumWidth(560)
    layout = QVBoxLayout(dialog)

    def text(content):
        layout.addWidget(label := QLabel(content, wordWrap=True))
        return label
    text(tr("Bibliothèque sert à <b>chercher dans tes fichiers</b>, les <b>apercevoir avant de les ouvrir</b> "
         "(barre d’espace) et les <b>organiser sans risque</b> : l’indexation et l’aperçu ne les modifient jamais."))
    text(tr("Quelle interface veux-tu ? Le choix ne change que ce qui est affiché. "
         "Tu peux en changer dans Paramètres › Interface."))
    load()
    CURRENT["mode"] = "teacher" if workspaces.is_teacher() else "simple"  # suggested to newcomers
    dialog.choice = Choice()
    layout.addWidget(dialog.choice)
    dialog.scope = None
    if workspaces.is_home():
        text(tr("Cet espace montre tout ton dossier personnel. L’application demandera avant d’indexer son contenu."))
    else:
        question = text(tr("Que faut-il analyser ?"))
        dialog.scope = scope_choice()
        question.setBuddy(dialog.scope)
        dialog.scope.setAccessibleName(tr("Dossiers à analyser"))
        layout.addWidget(dialog.scope)
        text(tr("Les PDF trouvés sont indexés sur cet ordinateur. Pour choisir d’autres dossiers : "
             "Paramètres › Bibliothèque."))
    text(guide.summary())
    more = QPushButton(tr("Formats et outils facultatifs…"), autoDefault=False)
    more.clicked.connect(lambda _: guide.show(dialog))
    layout.addWidget(more)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok)
    buttons.button(QDialogButtonBox.Ok).setText(tr("Commencer"))
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    return dialog


def onboard(parent=None):
    dialog = welcome(parent)
    if dialog.exec() == QDialog.Accepted:
        save(dialog.choice.mode(), dialog.choice.features())
        if dialog.scope:
            save_scope(dialog.scope.currentData())
    else:  # closed without choosing: show everything, analyse the library only
        save("advanced")
    dialog.deleteLater()
