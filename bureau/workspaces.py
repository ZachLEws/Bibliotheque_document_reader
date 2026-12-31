"""Workspace presets, taxonomy packs and wording. Each workspace has its own
settings store and library folder; "enseignant" keeps the original ones."""
# Path from repository root: bureau/workspaces.py
import getpass
import json
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QStandardPaths
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QInputDialog, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPushButton, QTreeWidget, QVBoxLayout, QWidget)

from . import groups
from .config import FOLDERS, SEP, chain, label
from .constants import LEVELS, SUBJECT_COLORS
from .i18n import language, tr

TEACHER_LEVELS, TEACHER_SUBJECTS = list(LEVELS), dict(SUBJECT_COLORS)
PALETTE = ["#d9534f", "#2f80ed", "#27ae60", "#9b51e0", "#f2994a", "#00a3a3"]
# id: (name, groups, tags)
PRESETS = {
    "enseignant": ("Enseignant", None, None),
    "personnel": ("Personnel / Maison", ["Factures & Reçus", "Impôts & Finances", "Garanties & Manuels", "Maison & Plans",
                  "Assurances", "Santé", "Voyages", "Recettes", "Véhicule", "État civil / Contrats", "Divers"],
                  ["à payer", "à classer", "important"]),
    "etudes": ("Études / Recherche", ["Cours & Diapos", "Travaux & TP", "Examens & Solutions", "Articles & Lectures",
               "Notes & Fiches", "Mémoire / Projets", "Bibliographie"], ["à lire", "à remettre", "important"]),
    "creatif": ("Créatif / Design", ["Références & Moodboards", "Typographie & Palettes", "Projets clients",
                "Maquettes & Briefs", "Partitions / Scripts", "Imprimables & Zines", "Ressources"],
                ["inspiration", "en cours", "livré"]),
    "admin": ("Admin / Juridique", ["Contrats & Avenants", "Facturation & Devis", "Conformité & Politiques",
              "RH & Procédures (SOP)", "Dossiers clients", "Correspondance", "Archives fiscales"],
              ["à signer", "urgent", "confidentiel"]),
    "programmeur": ("Programmeur", ["Projets", "Scripts & Outils", "Extraits", "Configuration", "Documentation",
                    "Apprentissage"], ["application", "bibliothèque", "outil", "expérimentation"]),
    "utilisateur": ("Utilisateur (tout mon dossier)", [], ["important", "à classer"]),  # groups are its folders
}
# Wording outside Enseignant mode. Longer phrases come first.
TERMS = [("Planificateur de la semaine", "Agenda / Programme"), ("Planificateur", "Agenda"),
         ("Nombre d’élèves", "Nombre d’exemplaires"), ("Élèves", "Exemplaires"), ("pages de corrigé", "pages masquées"),
         ("Page de corrigé", "Page masquée (annexe)"), ("Corrigé", "Annexes / Pages masquées"),
         ("Exercices", "Document principal"), ("Toutes les années", "Tous les groupes"), ("Niveaux", "Groupes"),
         ("niveau", "groupe"), ("Matières", "Étiquettes"), ("matières", "étiquettes"), ("Matière", "Étiquette"),
         ("matière", "étiquette")]


ENGLISH_TERMS = [("Weekly planner", "Agenda / Programme"), ("Planner", "Agenda"), ("Number of students", "Number of copies"),
                 ("Students", "Copies"), ("answer-key pages", "hidden pages"), ("Answer-key page", "Hidden page (appendix)"),
                 ("Answer key", "Appendices / Hidden pages"), ("answer key", "appendices"), ("Exercises", "Main document"),
                 ("All years", "All groups"), ("Levels", "Groups"), ("level", "group"), ("Subjects", "Tags"),
                 ("subjects", "tags"), ("Subject", "Tag"), ("subject", "tag")]


# Set in the process of a project window: {"folder", "data", "roots"}
PROJECT = None
FileSettings = QSettings  # settings in a given file


def temporary(name):
    return FileSettings(str(PROJECT["data"] / f"{name}.ini"), FileSettings.IniFormat)


def enter_project(folder, data):
    """Make this process a temporary workspace over one project folder. Nothing it records
    outlives the folder `data`; the real settings are only read."""
    global PROJECT
    from . import appearance  # imports this module
    real = store_for()
    look = appearance.snapshot(real)
    cfg = json.loads(real.value("cfg", "{}"))
    interface = registry().value("interface", "")
    roots = [x for x in (*other_roots(), real.value("root", "")) if x]  # real libraries stay protected
    PROJECT = {"folder": Path(folder), "data": Path(data), "roots": roots}
    save_spaces(["utilisateur"], {})
    registry().setValue("interface", interface)
    registry().setValue(appearance.record_key(), json.dumps(look))
    if cfg:  # same look and behaviour; group names and colours belong to the other workspace
        cfg["categories"] = {k: v for k, v in cfg.get("categories", {}).items() if k in ("subjects", "removed", "marks")}
        store_for().setValue("cfg", json.dumps(cfg))
    store_for().setValue("opened", json.dumps(["autres"]))  # the files at the top of the project


def registry():
    return temporary("registry") if PROJECT else QSettings("bibliotheque", "workspaces")


def all_spaces():
    """{id: {"name", "preset", "on"}}, empty before the first launch."""
    return json.loads(registry().value("spaces", "{}"))


def current():
    spaces = all_spaces()
    chosen = registry().value("current", "enseignant")
    if chosen not in spaces or not spaces[chosen]["on"]:
        chosen = next((k for k, v in spaces.items() if v["on"]), "enseignant")
    return chosen


def is_teacher():
    return all_spaces().get(current(), {}).get("preset", "enseignant") == "enseignant"


def primary_user():
    """The first user, who keeps the library and settings from before users existed."""
    name = registry().value("primary_user", "")
    if not name:
        try:
            name = clean_user(getpass.getuser())
        except (OSError, KeyError, ImportError):
            name = ""
        name = name or "moi"
        registry().setValue("primary_user", name)
    return name


def clean_user(name):
    return " ".join(re.sub(r"[^\w\- ]", " ", name).split())[:40]


def users():
    first = primary_user()
    return [first, *(u for u in json.loads(registry().value("users", "[]")) if u != first)]


def current_user():
    chosen = registry().value("user", "")
    return chosen if chosen in users() else primary_user()


def add_user(name):
    """Add a user and switch to them. Returns a problem, or None."""
    name = clean_user(name)
    if not name:
        return tr("Écris un nom d’utilisateur.")
    if name.casefold() in {u.casefold() for u in users()}:
        return tr("Cet utilisateur existe déjà.")
    if name.casefold() in PRESETS:  # its library folder would be a workspace's
        return tr("Ce nom est réservé à un espace de travail.")
    store = registry()
    store.setValue("users", json.dumps([*users()[1:], name]))
    store.setValue("user", name)
    store.sync()


def store_for(space=None, user=None):
    space, user = space or current(), user or current_user()
    name = "bureau" if space == "enseignant" else f"bureau-{space}"
    if PROJECT:
        return temporary(name)
    return QSettings("bibliotheque", name if user == primary_user() else f"{name}-user-{user}")


def is_home():
    """True in the workspace that shows the whole user folder."""
    return all_spaces().get(current(), {}).get("preset") == "utilisateur"


def apply_taxonomy():
    """Swap the groups and tag colours in place, so every module sees them."""
    preset = all_spaces().get(current(), {}).get("preset", "enseignant")
    _, groups, tags = PRESETS.get(preset, ("", [tr("Documents")], []))
    if preset == "enseignant":
        levels, colors = TEACHER_LEVELS, TEACHER_SUBJECTS
    else:
        levels = groups + ["autres"]
        colors = {tag: PALETTE[i % len(PALETTE)] for i, tag in enumerate(tags)} | {"autres": "#808080"}
    FOLDERS["literal"] = preset == "utilisateur"
    custom = {} if FOLDERS["literal"] else json.loads(store_for().value("taxonomy", "{}"))
    LEVELS[:] = custom.get("levels", levels)
    SUBJECT_COLORS.clear()
    SUBJECT_COLORS.update(custom.get("colors", colors))


def other_library_root(space):
    """Default folder of a workspace other than enseignant, created on first use."""
    documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    if not documents:
        raise OSError(tr("Impossible de trouver le dossier Documents."))
    name = [] if space == "enseignant" else [space]
    if current_user() != primary_user():
        name.append(current_user())
    root = Path(documents) / "-".join(["Bibliotheque", *name])
    (root / "bibliothèque").mkdir(parents=True, exist_ok=True)
    if not (root / "index.json").exists():
        (root / "index.json").write_text("{}", encoding="utf-8")
    return root


def other_roots():
    """The library folders of every other workspace and user."""
    if PROJECT:
        return PROJECT["roots"]
    here = (current(), current_user())
    found = (store_for(k, u).value("root", "") for u in users() for k in all_spaces() or ["enseignant"] if (k, u) != here)
    return [root for root in found if root]


def used_elsewhere(folder):
    """True if another workspace or user already uses this folder."""
    return str(folder.resolve()) in other_roots()


def fill_year_filter(year):
    year.addItem(tr("Tous les groupes"), "")
    for level in LEVELS:
        year.addItem(tr("Autres") if level == "autres" else level, level)


def add_missing_groups(year):
    """Put groups the year filter does not list yet, such as ones the user added."""
    for level in LEVELS:
        if FOLDERS["literal"] and SEP in level:
            continue  # thousands of sub-folders: the top ones are enough here
        if year.findData(level) < 0 and (SEP in level or not level.startswith(("primaire_", "secondaire_"))):
            year.addItem(label(level), level)


def paths(text, parent=""):
    """"A/B" gives ["A", "A › B"]. A slash with spaces around it stays in the name."""
    parts = [p.strip() if FOLDERS["literal"] else " ".join(p.replace("_", " ").lstrip("* ").split()) for p in re.split(r"(?<=\S)/(?=\S)|›", text)]
    out = []
    for part in filter(None, parts):
        parent = next((x for x in LEVELS if x.casefold() == (parent + SEP + part if parent else part).casefold()),
                      parent + SEP + part if parent else part)
        out.append(parent)
    return out


def add_group(name, parent=""):
    """Add a group or sub-category to the current workspace. Returns a problem, or None."""
    wanted = paths(name, parent)
    if not wanted:
        return tr("Écris un nom de groupe.")
    new = [x for x in wanted if x not in LEVELS]
    if not new:
        return tr("Ce groupe existe déjà.")
    for level in new:
        above = level.rpartition(SEP)[0]
        family = [n for n, x in enumerate(LEVELS) if above and above in chain(x)]
        end = LEVELS.index("autres") if "autres" in LEVELS else len(LEVELS)
        LEVELS.insert(family[-1] + 1 if family else end, level)
    if FOLDERS["literal"]:
        return  # the folders are the only record
    store = store_for()
    pack = json.loads(store.value("taxonomy", "{}"))
    store.setValue("taxonomy", json.dumps({**pack, "levels": list(LEVELS)}))
    store.sync()


def make_folders(parent, library, levels):
    """The empty folder of each new group."""
    problems = []
    for level in levels:
        try:
            (library / groups.folder_for(level)).mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            problems.append(str(error))
    if problems:
        QMessageBox.warning(parent, tr("Groupes"), tr("Dossier non créé :\n") + "\n".join(problems))


def installer_choice():
    try:
        text = (Path(sys.executable).parent / "workspaces.txt").read_text(encoding="utf-8-sig")
    except OSError:
        return []
    return [x.strip() for x in text.split(",") if x.strip() in PRESETS] if getattr(sys, "frozen", False) else []


def shown_name(key, name):
    """A preset workspace still under its own name is shown translated; a chosen name is not."""
    return tr(name) if key in PRESETS and name == PRESETS[key][0] else name


def save_spaces(chosen, spaces):
    for key in chosen:
        if key not in spaces:  # a custom workspace is already there
            spaces[key] = {"name": PRESETS[key][0], "preset": key}
    for key, space in spaces.items():
        space["on"] = key in chosen
    store = registry()
    store.setValue("spaces", json.dumps(spaces))
    store.sync()


def manage(parent=None):
    """Add, remove or create workspaces. Returns True if OK was pressed."""
    spaces = all_spaces()
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Espaces de travail"))
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(tr("Choisis un ou plusieurs espaces. Tu peux toujours en ajouter ou en retirer plus tard.\n"
                            "Retirer un espace ne supprime aucun fichier."), wordWrap=True))
    boxes = {}
    entries = {k: v[0] for k, v in PRESETS.items()} | {k: v["name"] for k, v in spaces.items()}
    for key, name in entries.items():
        boxes[key] = box = QCheckBox(shown_name(key, name))
        box.setChecked(spaces[key]["on"] if key in spaces else not spaces and key == "enseignant")
        layout.addWidget(box)
    custom = QLineEdit(placeholderText=tr("Nom d’un nouvel espace personnalisé (facultatif)"))
    layout.addWidget(custom)
    if spaces and not is_home():
        groups = QPushButton(tr("Modifier les groupes de l’espace actuel…"), autoDefault=False)

        def edit():
            apply_taxonomy()
            text, ok = QInputDialog.getMultiLineText(dialog, tr("Groupes"), tr("Un groupe par ligne :"),
                                                     "\n".join(x for x in LEVELS if x != "autres"))
            if ok:
                levels = list(dict.fromkeys(p for x in text.splitlines() if x.strip() != "autres" for p in paths(x)))
                pack = json.loads(store_for().value("taxonomy", "{}"))
                store_for().setValue("taxonomy", json.dumps({**pack, "levels": levels + ["autres"]}))
                root = store_for().value("root", "")
                new = [x for x in levels if x not in LEVELS]
                if root and new:
                    make_folders(dialog, Path(root) / "bibliothèque", new)
        groups.clicked.connect(edit)
        layout.addWidget(groups)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.Accepted:
        return False
    chosen = [k for k, box in boxes.items() if box.isChecked()]
    if custom.text().strip():
        key = f"perso{time.time_ns()}"
        spaces[key] = {"name": custom.text().strip(), "preset": "custom"}
        chosen.append(key)
    save_spaces(chosen or ["enseignant"], spaces)
    return True


def add_home_space():
    """Once: offer the user-folder workspace to installations that predate it."""
    spaces = all_spaces()
    if spaces and "utilisateur" not in spaces:
        store = registry()
        entry = {"name": PRESETS["utilisateur"][0], "preset": "utilisateur", "on": True}
        store.setValue("spaces", json.dumps({**spaces, "utilisateur": entry}))
        store.sync()


def first_launch():
    if all_spaces():
        return add_home_space()
    chosen = installer_choice()
    if chosen:
        save_spaces(chosen, {})
    elif not manage():
        save_spaces(["enseignant"], {})
    add_home_space()


class Wording(QObject):
    """Rewords interface text as widgets appear, outside Enseignant mode."""
    def eventFilter(self, widget, event):
        # "verbatim": the widget shows the name of a file or folder, never reworded
        if event.type() == QEvent.Show and isinstance(widget, QWidget) and not is_teacher() \
                and not widget.property("verbatim"):
            def neutral(text):
                for old, new in ENGLISH_TERMS if language() == "en" else TERMS:
                    text = text.replace(old, new)
                return text
            if widget.isWindow():
                widget.setWindowTitle(neutral(widget.windowTitle()))
            if isinstance(widget, (QLabel, QAbstractButton)):
                widget.setText(neutral(widget.text()))
            if isinstance(widget, QComboBox) and widget.objectName() != "workspaces":
                for i in range(widget.count()):
                    widget.setItemText(i, neutral(widget.itemText(i)))
            if isinstance(widget, QMenu):
                for action in widget.actions():
                    action.setText(neutral(action.text()))
            if isinstance(widget, QTreeWidget):
                head = widget.headerItem()
                for i in range(widget.columnCount()):
                    head.setText(i, neutral(head.text(i)))
            widget.setToolTip(neutral(widget.toolTip()))
        return False