"""PDF tools (copies by default), trash history and archived documents."""
# Path from repository root: bureau/lifecycle.py
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pymupdf
from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QVBoxLayout)

from .filetypes import is_pdf


def load(path):
    """A list. Raises if unreadable, so that the file is never overwritten."""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path.name} : format inattendu")
    return data


def save(path, data):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def archived(root):
    try:
        return set(map(str, load(root / "archives.json")))
    except (OSError, ValueError):
        return set()


def set_archived(library, keys, on):
    path = library.root / "archives.json"
    try:
        old = set(load(path))
        new = old | set(keys) if on else old - set(keys)
        save(path, sorted(new))
    except (OSError, ValueError, TypeError) as error:
        return QMessageBox.warning(library, "Archives", str(error))
    library.archived = new
    library.redraw()


def record_trash(library, name, place):
    path = library.root / "historique.json"
    try:
        entry = {"name": name, "when": datetime.now().isoformat(" ", "minutes"), "place": place}
        save(path, (load(path) + [entry])[-200:])
    except (OSError, ValueError) as error:
        QMessageBox.warning(library, "Historique", f"Non enregistré.\n{error}")


def open_trash():
    if sys.platform == "win32":
        QProcess.startDetached("explorer.exe", ["shell:RecycleBinFolder"])
    elif sys.platform == "darwin":
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path.home() / ".Trash")))
    else:
        QProcess.startDetached("gio", ["open", "trash:///"])


def history(library):
    try:
        entries = load(library.root / "historique.json")
        lines = [f"{e['when']} · {e['name']}" + (f"  ({e['place']})" if e.get("place") else "")
                 for e in reversed(entries)]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return QMessageBox.warning(library, "Historique", str(error))
    dialog = QDialog(library)
    dialog.setWindowTitle("Corbeille / Historique")
    dialog.resize(700, 450)
    layout, found = QVBoxLayout(dialog), QListWidget()
    found.addItems(lines or ["Aucun document envoyé à la corbeille depuis cette application."])
    layout.addWidget(found)
    button = QPushButton("Ouvrir la corbeille (puis « Restaurer » ou « Remettre »)", autoDefault=False)
    button.clicked.connect(lambda _: open_trash())
    layout.addWidget(button)
    dialog.exec()
    dialog.deleteLater()


def pages_in(text, total):
    """"1, 3-5" gives [0, 2, 3, 4]. Raises ValueError."""
    out = []
    for part in text.split(","):
        first, _, last = part.partition("-")
        first, last = int(first), int(last or first)
        if not 1 <= first <= last <= total:
            raise ValueError(f"pages hors limites : {part.strip()} (le PDF en a {total})")
        out += range(first - 1, last)
    return list(dict.fromkeys(out))


def is_blank(page):
    """No text and almost no dark pixels, ignoring the edges left by a scanner."""
    if page.get_text().strip():
        return False
    r = page.rect
    clip = r + (r.width * .05, r.height * .05, -r.width * .05, -r.height * .05)
    pixels = page.get_pixmap(dpi=40, colorspace=pymupdf.csGRAY, clip=clip).samples
    return len(pixels) - len(pixels.translate(None, bytes(range(200)))) < len(pixels) * .002


def free_name(source, suffix):
    target, n = source.with_name(f"{source.stem} ({suffix}).pdf"), 2
    while target.exists():
        target, n = source.with_name(f"{source.stem} ({suffix} {n}).pdf"), n + 1
    return target


def write_pages(source, numbers, target):
    with pymupdf.open() as out:
        for n in numbers:
            out.insert_pdf(source, from_page=n, to_page=n)
        out.save(target, garbage=3, deflate=True)


def rotate(path, numbers, angle, backups):
    """backups: a folder to overwrite the original, or None to write a copy."""
    with pymupdf.open(path) as pdf:
        for n in numbers:
            pdf[n].set_rotation((pdf[n].rotation + angle) % 360)
        if backups is None:
            target = free_name(path, "pivoté")
            pdf.save(target)
            return target
        backups.mkdir(exist_ok=True)
        shutil.copy2(path, backups / f"{datetime.now():%Y%m%d-%H%M%S-%f} {path.name}")
        temp = path.with_name(path.name + ".tmp")
        pdf.save(temp)
    os.replace(temp, path)
    return path


def tools(library, i, parent=None):
    parent = parent or library
    path = Path(library.docs[i]["path"])
    if not is_pdf(path):
        return QMessageBox.information(parent, "Outils PDF", "Ces outils ne s’appliquent qu’aux PDF.")
    try:
        with pymupdf.open(path) as pdf:
            if pdf.needs_pass:
                raise ValueError("PDF protégé par mot de passe")
            total, toc = len(pdf), pdf.get_toc()
    except Exception as error:
        return QMessageBox.warning(parent, "Outils PDF", str(error))
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"Outils PDF : {path.name} ({total} pages)")
    dialog.resize(560, 220)
    form = QFormLayout(dialog)
    action, pages, angle = QComboBox(), QLineEdit(f"1-{total}"), QComboBox()
    for text, value in (("Pivoter des pages", "rotate"), ("Retirer les pages blanches (copie)", "blank"),
                        ("Extraire des pages (nouveau PDF)", "extract"), ("Séparer en plusieurs PDF", "split")):
        action.addItem(text, value)
    for degrees in (90, 180, 270):
        angle.addItem(f"{degrees}° (sens horaire)", degrees)
    replace = QCheckBox("Modifier l’original (une sauvegarde est faite avant)")
    run = QPushButton("Exécuter", autoDefault=False)
    for label, widget in (("Action", action), ("Pages", pages), ("Rotation", angle), ("", replace), ("", run)):
        form.addRow(label, widget)

    def changed(*_):
        what = action.currentData()
        angle.setEnabled(what == "rotate")
        replace.setEnabled(what == "rotate")
        replace.setChecked(False)
        pages.setText(f"1-{total}")
        pages.setToolTip("Exemple : 1, 3-5")
        try:
            with pymupdf.open(path) as pdf:
                if what == "blank":
                    pages.setText(", ".join(str(n + 1) for n, p in enumerate(pdf) if is_blank(p)))
                    pages.setPlaceholderText("Aucune page blanche détectée")
                elif what == "split":  # one file per part, parts separated by ";"
                    starts = sorted({1, *(p for level, _, p in toc if level == 1 and 1 <= p <= total)})
                    pages.setText("; ".join(f"{a}-{b - 1}" for a, b in zip(starts, starts[1:] + [total + 1])))
                    pages.setToolTip("Un fichier par partie, séparées par « ; ». Exemple : 1-3; 4-8")
        except Exception as error:
            QMessageBox.warning(dialog, "Outils PDF", str(error))

    def apply():
        what, made = action.currentData(), []
        try:
            if what == "split":
                groups = [pages_in(part, total) for part in pages.text().split(";") if part.strip()]
                if len(groups) < 2:
                    raise ValueError("indique au moins deux parties séparées par « ; »")
            else:
                numbers = pages_in(pages.text(), total)
            if what == "rotate":
                backups = library.root / "sauvegardes_pdf" if replace.isChecked() else None
                made.append(rotate(path, numbers, angle.currentData(), backups))
            else:
                with pymupdf.open(path) as source:
                    if what == "blank":
                        groups = [[n for n in range(total) if n not in numbers]]
                        if not groups[0]:
                            raise ValueError("toutes les pages seraient retirées")
                    elif what == "extract":
                        groups = [numbers]
                    for group in groups:
                        target = free_name(path, {"blank": "nettoyé", "extract": "extrait", "split": "partie"}[what])
                        write_pages(source, group, target)
                        made.append(target)
        except Exception as error:
            done = "\nDéjà créés : " + ", ".join(p.name for p in made) if made else ""
            QMessageBox.warning(dialog, "Outils PDF", f"{error}{done}")
        else:
            QMessageBox.information(dialog, "Outils PDF", "Enregistré :\n" + "\n".join(p.name for p in made))
            dialog.accept()
        if made:
            library.scan()
            library.redraw()

    action.currentIndexChanged.connect(changed)
    run.clicked.connect(lambda _: apply())
    changed()
    dialog.exec()
    dialog.deleteLater()