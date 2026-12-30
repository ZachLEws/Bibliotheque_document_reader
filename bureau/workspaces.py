"""Workspace presets, taxonomy packs and wording. Each workspace has its own
settings store and library folder; "enseignant" keeps the original ones."""
# Path from repository root: bureau/workspaces.py
import json
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QStandardPaths
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QInputDialog, QLabel,
                               QLineEdit, QMenu, QPushButton, QTreeWidget, QVBoxLayout, QWidget)

from .config import SEP, chain, label
from .constants import LEVELS, SUBJECT_COLORS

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
}
# Wording outside Enseignant mode. Longer phrases come first.
TERMS = [("Planificateur de la semaine", "Agenda / Programme"), ("Planificateur", "Agenda"),
         ("Nombre d’élèves", "Nombre d’exemplaires"), ("Élèves", "Exemplaires"), ("pages de corrigé", "pages masquées"),
         ("Page de corrigé", "Page masquée (annexe)"), ("Corrigé", "Annexes / Pages masquées"),
         ("Exercices", "Document principal"), ("Toutes les années", "Tous les groupes"), ("Niveaux", "Groupes"),
         ("niveau", "groupe"), ("Matières", "Étiquettes"), ("matières", "étiquettes"), ("Matière", "Étiquette"),
         ("matière", "étiquette")]


def registry():
    return QSettings("bibliotheque", "workspaces")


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


def store_for(space=None):
    space = space or current()
    return QSettings("bibliotheque", "bureau" if space == "enseignant" else f"bureau-{space}")


def apply_taxonomy():
    """Swap the groups and tag colours in place, so every module sees them."""
    preset = all_spaces().get(current(), {}).get("preset", "enseignant")
    _, groups, tags = PRESETS.get(preset, ("", ["Documents"], []))
    if preset == "enseignant":
        levels, colors = TEACHER_LEVELS, TEACHER_SUBJECTS
    else:
        levels = groups + ["autres"]
        colors = {tag: PALETTE[i % len(PALETTE)] for i, tag in enumerate(tags)} | {"autres": "#808080"}
    custom = json.loads(store_for().value("taxonomy", "{}"))
    LEVELS[:] = custom.get("levels", levels)
    SUBJECT_COLORS.clear()
    SUBJECT_COLORS.update(custom.get("colors", colors))


def other_library_root(space):
    """Default folder of a workspace other than enseignant, created on first use."""
    documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    if not documents:
        raise OSError("Impossible de trouver le dossier Documents.")
    root = Path(documents) / f"Bibliotheque-{space}"
    (root / "bibliothèque").mkdir(parents=True, exist_ok=True)
    if not (root / "index.json").exists():
        (root / "index.json").write_text("{}", encoding="utf-8")
    return root


def used_elsewhere(folder):
    """True if another workspace already uses this folder."""
    return any(store_for(k).value("root", "") == str(folder.resolve()) for k in all_spaces() if k != current())


def fill_year_filter(year):
    year.addItem("Tous les groupes", "")
    for level in LEVELS:
        year.addItem("Autres" if level == "autres" else level, level)


def add_missing_groups(year):
    """Put groups the year filter does not list yet, such as ones the user added."""
    for level in LEVELS:
        if year.findData(level) < 0 and (SEP in level or not level.startswith(("primaire_", "secondaire_"))):
            year.addItem(label(level), level)


def paths(text, parent=""):
    """"A/B" gives ["A", "A › B"]. A slash with spaces around it stays in the name."""
    parts = [" ".join(p.replace("_", " ").lstrip("* ").split()) for p in re.split(r"(?<=\S)/(?=\S)|›", text)]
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
        return "Écris un nom de groupe."
    new = [x for x in wanted if x not in LEVELS]
    if not new:
        return "Ce groupe existe déjà."
    for level in new:
        above = level.rpartition(SEP)[0]
        family = [n for n, x in enumerate(LEVELS) if above and above in chain(x)]
        end = LEVELS.index("autres") if "autres" in LEVELS else len(LEVELS)
        LEVELS.insert(family[-1] + 1 if family else end, level)
    store = store_for()
    pack = json.loads(store.value("taxonomy", "{}"))
    store.setValue("taxonomy", json.dumps({**pack, "levels": list(LEVELS)}))
    store.sync()


def installer_choice():
    try:
        text = (Path(sys.executable).parent / "workspaces.txt").read_text(encoding="utf-8-sig")
    except OSError:
        return []
    return [x.strip() for x in text.split(",") if x.strip() in PRESETS] if getattr(sys, "frozen", False) else []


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
    dialog.setWindowTitle("Espaces de travail")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Choisis un ou plusieurs espaces. Tu peux toujours en ajouter ou en retirer plus tard.\n"
                            "Retirer un espace ne supprime aucun fichier.", wordWrap=True))
    boxes = {}
    entries = {k: v[0] for k, v in PRESETS.items()} | {k: v["name"] for k, v in spaces.items()}
    for key, name in entries.items():
        boxes[key] = box = QCheckBox(name)
        box.setChecked(spaces[key]["on"] if key in spaces else not spaces and key == "enseignant")
        layout.addWidget(box)
    custom = QLineEdit(placeholderText="Nom d’un nouvel espace personnalisé (facultatif)")
    layout.addWidget(custom)
    if spaces:
        groups = QPushButton("Modifier les groupes de l’espace actuel…", autoDefault=False)

        def edit():
            apply_taxonomy()
            text, ok = QInputDialog.getMultiLineText(dialog, "Groupes", "Un groupe par ligne :",
                                                     "\n".join(x for x in LEVELS if x != "autres"))
            if ok:
                levels = list(dict.fromkeys(p for x in text.splitlines() if x.strip() != "autres" for p in paths(x)))
                pack = json.loads(store_for().value("taxonomy", "{}"))
                store_for().setValue("taxonomy", json.dumps({**pack, "levels": levels + ["autres"]}))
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


def first_launch():
    if all_spaces():
        return
    chosen = installer_choice()
    if chosen:
        save_spaces(chosen, {})
    elif not manage():
        save_spaces(["enseignant"], {})


class Wording(QObject):
    """Rewords interface text as widgets appear, outside Enseignant mode."""
    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show and isinstance(widget, QWidget) and not is_teacher():
            def neutral(text):
                for old, new in TERMS:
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