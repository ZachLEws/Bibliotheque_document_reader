"""Optional per-document metadata (suivi.json in the library folder): detectors, reminders, packet."""
# Path from repository root: bureau/trackers.py
import json
import os
import re
from datetime import date, timedelta

import pymupdf
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from . import modes, workspaces, reveal
from .constants import MONTHS
from .filetypes import is_pdf
from .paths import norm
from .pdfout import replacing, target_problem
from ._qt import Qt
from .i18n import tr

SOON = 30  # days
DATE = "AAAA-MM-JJ"
# tab: [(key, label, choices or placeholder)]
TABS = {
    "Finances": [("kind", "Type", ["", "Facture", "Reçu", "Impôts"]), ("date", "Date", DATE),
                 ("amount", "Montant total", ""), ("vendor", "Fournisseur", "")],
    "Lecture": [("reading", "État", ["", "À lire", "En cours", "Terminé"]), ("minutes", "Minutes de lecture", "")],
    "Garanties": [("model", "Appareil / modèle", ""), ("bought", "Date d’achat", DATE),
                  ("expiry", "Échéance / renouvellement", DATE)],
    "Maison": [("every", "Entretien tous les (jours)", ""), ("done", "Fait la dernière fois", DATE),
               ("meter", "Compteur", ["", "Électricité", "Eau", "Gaz"]), ("index", "Relevé", "")],
    "Études": [("module", "Cours / module", ""), ("due", "Remise du travail", DATE),
               ("role", "Examen ou solution", ["", "Examen", "Solution"]), ("pair", "Fichier associé", "")],
    "Admin": [("end", "Fin du contrat", DATE), ("notice", "Préavis (jours)", ""), ("party", "Contrepartie", ""),
              ("ref", "Référence", ""), ("signature", "Signature", ["", "À signer", "Signé"]),
              ("redaction", "Caviardage", ["", "À caviarder", "Caviardé"])],
}
FIRST_TAB = {"personnel": "Finances", "etudes": "Lecture", "admin": "Admin"}


def preset():
    return workspaces.all_spaces().get(workspaces.current(), {}).get("preset", "enseignant")


class Store:
    def __init__(self, root):
        self.path = root / "suivi.json"

    def read(self):
        """Raises if unreadable, so that a damaged file is never overwritten."""
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
            raise ValueError(tr("format inattendu"))
        return data

    def put(self, key, values):
        data = self.read()
        data[key] = {k: v for k, v in values.items() if v}
        if not data[key]:
            del data[key]
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)


def find_dates(text):
    """Valid dates in order of appearance. Numeric dates are read day first."""
    months = {norm(m): n for n, m in enumerate(MONTHS, 1)}
    flat = norm(text)
    found = [(m.start(), m[1], m[2], m[3]) for m in re.finditer(r"\b(20\d\d) (\d\d) (\d\d)\b", flat)]
    found += [(m.start(), m[3], m[2], m[1]) for m in re.finditer(r"\b(\d{1,2}) (\d{1,2}) (20\d\d)\b", flat)]
    found += [(m.start(), m[3], months[m[2]], m[1]) for m in
              re.finditer(rf"\b(\d{{1,2}})(?:er)? ({'|'.join(months)}) (20\d\d)\b", flat)]
    out = []
    for _, y, m, d in sorted(found, key=lambda x: x[0]):
        try:
            out.append(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            pass
    return out


def detect(text):
    """Suggestions only. A value that is not found is left out."""
    if len(text.strip()) < 30:
        return {}
    out, dates = {}, find_dates(text)
    if dates:
        out["date"] = dates[0]
    money = r"(?<![\d.,])(\d{1,3}(?:[ \u00a0\u202f,]\d{3})+|\d+)[.,](\d\d)(?!\d)"
    totals = []
    for line in text.splitlines():
        low = norm(line)
        if re.search(r"\b(total|montant du|a payer|solde)\b", low) and not re.search(r"\bsous total\b", low):
            totals += [float(re.sub(r"\D", "", a) + "." + b) for a, b in re.findall(money, line)]
    if totals:
        out["amount"] = f"{max(totals):.2f}"
    words = norm(text)
    for kind, pattern in (("Impôts", r"\b(impots?|releve 1|t4)\b"), ("Facture", r"\b(facture|invoice)\b"),
                          ("Reçu", r"\b(recu|receipt)\b")):
        if re.search(pattern, words):
            out["kind"] = kind
            break
    if "kind" in out:  # a vendor guess only makes sense on a bill
        for line in text.splitlines()[:8]:
            if len(re.findall(r"[^\W\d_]", line)) >= 3 and not re.match(r"(facture|recu|invoice|receipt|date)\b", norm(line)):
                out["vendor"] = line.strip()[:60]
                break
    return out


def deadlines(values):
    """[(date, what)] for one document."""
    def day(name):
        try:
            return date.fromisoformat(values.get(name, ""))
        except ValueError:
            return None

    def number(name):
        text = values.get(name, "")
        return int(text) if text.isdecimal() and int(text) <= 3650 else 0

    out = []
    if day("expiry"):
        out.append((day("expiry"), tr("échéance")))
    if day("done") and number("every"):
        out.append((day("done") + timedelta(number("every")), "entretien"))
    if day("due") and values.get("reading") != "Terminé":
        out.append((day("due"), "remise"))
    if day("end"):
        out.append((day("end") - timedelta(number("notice")), tr("avis de contrat")))
    return out


def is_soon(values):
    return any(d <= date.today() + timedelta(SOON) for d, _ in deadlines(values))


def read_store(parent, library):
    try:
        return library.tracked.read()
    except (OSError, ValueError) as error:
        QMessageBox.warning(parent, tr("Suivi"), tr("suivi.json est illisible.\n{0}").format(error))


def badge(library, button):
    """Count of documents with a near or passed deadline. Never blocks."""
    if not modes.visible("organize"):
        return button.hide()
    try:
        data = library.tracked.read()
    except (OSError, ValueError):
        return button.setText(tr("Suivi (illisible)"))
    soon = sum(is_soon(v) for k, v in data.items() if k in library.number and k not in library.archived)
    button.setText(tr("Suivi · {0} à échéance").format(soon) if soon else tr("Suivi"))
    button.setVisible(bool(data) or preset() in FIRST_TAB)


def edit(library, i, parent=None):
    parent = parent or library
    data = read_store(parent, library)
    if data is None:
        return
    doc = library.docs[i]
    key, values = doc["key"], dict(data.get(doc["key"], {}))
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Suivi : {0}").format(doc['title']))
    dialog.resize(560, 420)
    layout, tabs, fields = QVBoxLayout(dialog), QTabWidget(), {}
    for title, rows in TABS.items():
        page = QWidget()
        form = QFormLayout(page)
        for name, text, kind in rows:
            if isinstance(kind, list):
                field = fields[name] = QComboBox()
                for value in kind:
                    field.addItem(tr(value) if value else "", value)
                field.setCurrentIndex(max(0, field.findData(values.get(name, ""))))
            else:
                field = fields[name] = QLineEdit(values.get(name, ""), placeholderText=tr(kind) if kind else "")
            form.addRow(tr(text), field)
        tabs.addTab(page, tr(title))
        if title == FIRST_TAB.get(preset()):
            tabs.setCurrentWidget(page)
    layout.addWidget(tabs)

    def body():
        return "\n".join(r[0] for r in library.db.execute("SELECT body FROM pages WHERE name=? ORDER BY page", (key,)))

    words = len(body().split())
    if words:
        fields["minutes"].setPlaceholderText(tr("estimation : {0}").format(max(1, round(words / 220))))

    def analyse():
        found = detect(body())
        filled = 0
        for name, value in found.items():
            field = fields[name]
            if isinstance(field, QComboBox):
                if not field.currentData():
                    field.setCurrentIndex(max(0, field.findData(value)))
                    filled += 1
            elif not field.text():
                field.setText(value)
                filled += 1
        QMessageBox.information(dialog, tr("Analyser"), tr("{0} champ(s) proposé(s). Vérifie-les avant d’enregistrer.").format(filled)
                                if found else tr("Rien détecté : texte absent, trop court ou pas encore indexé."))

    def quote():
        page, ok = QInputDialog.getInt(dialog, tr("Citation"), tr("Page du PDF :"), 1, 1, 99999)
        if not ok:
            return
        text, ok = QInputDialog.getMultiLineText(dialog, tr("Citation"), tr("Extrait :"))
        if ok and text.strip():
            try:  # citations are ordinary bookmarks, so they appear in their export too
                library.bookmarks.put(key, library.bookmarks.get(key) + [{"page": page - 1, "text": text.strip(), "note": ""}])
            except (OSError, ValueError, KeyError, TypeError) as error:
                QMessageBox.warning(dialog, tr("Citation"), str(error))

    def save():
        new = {n: (f.currentData() if isinstance(f, QComboBox) else f.text().strip()) for n, f in fields.items()}
        for rows in TABS.values():
            for name, text, kind in rows:
                if kind == DATE and new[name]:
                    try:
                        date.fromisoformat(new[name])
                    except ValueError:
                        return QMessageBox.warning(dialog, tr("Suivi"), tr("{0} : écris la date ainsi, {1}.").format(tr(text), tr(DATE)))
        try:
            library.tracked.put(key, new)
        except (OSError, ValueError) as error:
            return QMessageBox.warning(dialog, tr("Suivi"), str(error))
        dialog.accept()

    bar = QHBoxLayout()
    actions = [(tr("Analyser"), analyse), (tr("Ajouter une citation…"), quote), (tr("Enregistrer"), save)]
    if not is_pdf(doc["path"]):  # both read the pages of a PDF
        actions = actions[2:]
    for text, action in actions:
        button = QPushButton(text, autoDefault=False)
        button.clicked.connect(lambda _, a=action: a())
        bar.addWidget(button)
    layout.addLayout(bar)
    dialog.exec()
    dialog.deleteLater()


def overview(library):
    data = read_store(library, library)
    if data is None:
        return
    rows = [(k, v) for k, v in sorted(data.items(), key=lambda x: x[1].get("date", "")) if k in library.number]
    groups = {tr("Tous"): lambda v: True, tr("Échéances proches"): is_soon}
    for _, v in rows:
        if v.get("kind") and v.get("date"):
            kind, year = v["kind"], v["date"][:4]
            groups[f"{tr(kind)} {year}"] = lambda x, k=kind, y=year: x.get("kind") == k and x.get("date", "")[:4] == y
            groups[tr("Année {0}").format(year)] = lambda x, y=year: x.get("date", "")[:4] == y
        for name in ("reading", "module", "signature", "redaction", "meter"):
            if v.get(name):
                groups[tr(v[name])] = lambda x, n=name, w=v[name]: x.get(n) == w
    dialog = QDialog(library)
    dialog.setWindowTitle(tr("Suivi des documents"))
    dialog.resize(800, 500)
    layout, choice, found = QVBoxLayout(dialog), QComboBox(), QListWidget()
    reveal.attach(found, lambda item: library.docs[library.number[item.data(Qt.UserRole)]]["path"]
                  if item.data(Qt.UserRole) in library.number else None)
    choice.addItems(groups)
    for widget in (choice, found, QLabel(tr("Double-clic : modifier. Pour ajouter : menu d’un document › Suivi."))):
        layout.addWidget(widget)

    def fill():
        found.clear()
        for k, v in rows:
            if groups[choice.currentText()](v):
                details = [v.get(n, "") for n in ("date", "vendor", "amount", "model", "module", "party", "ref")]
                details += [f"{tr(what)} {d.isoformat()}" for d, what in deadlines(v)]
                item = QListWidgetItem(" · ".join(filter(None, [library.docs[library.number[k]]["title"], *details])), found)
                item.setData(Qt.UserRole, k)

    def open_item(item):
        dialog.accept()
        edit(library, library.number[item.data(Qt.UserRole)])
        badge(library, library.tracked_button)

    def export():
        keys = [found.item(n).data(Qt.UserRole) for n in range(found.count())]
        if not keys:
            return
        target, _ = QFileDialog.getSaveFileName(dialog, tr("Exporter le dossier"), f"{choice.currentText()}.pdf", "PDF (*.pdf)")
        if not target:
            return
        sources = [library.docs[library.number[k]] for k in keys]
        problem = target_problem(target, [d["path"] for d in library.docs], library.lib, library.home)
        if problem:
            return QMessageBox.warning(dialog, tr("Export"), problem)
        failed, toc = [], []
        with pymupdf.open() as out:
            for d in sources:
                if not is_pdf(d["path"]):
                    failed.append(d["title"])
                    continue
                try:
                    with pymupdf.open(d["path"]) as source:
                        start = len(out) + 1
                        out.insert_pdf(source)
                        toc.append([1, d["title"], start])
                except Exception:
                    failed.append(d["title"])
            if not toc:
                return QMessageBox.warning(dialog, tr("Export"), tr("Aucun PDF à réunir dans cette liste."))
            try:
                out.set_toc(toc)
                with replacing(target) as temp:
                    out.save(temp)
            except Exception as error:
                return QMessageBox.warning(dialog, tr("Export"), str(error))
        QMessageBox.information(dialog, tr("Export"), tr("{0} document(s) réunis.").format(len(toc))
                                + (tr("\nIgnorés : {0}").format(', '.join(failed)) if failed else ""))

    choice.currentTextChanged.connect(lambda _: fill())
    found.itemDoubleClicked.connect(open_item)
    button = QPushButton(tr("Exporter la liste affichée en un PDF…"), autoDefault=False)
    button.clicked.connect(lambda _: export())
    layout.addWidget(button)
    fill()
    dialog.exec()
    dialog.deleteLater()