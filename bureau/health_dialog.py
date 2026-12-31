"""The library health report, and its two repairs: relinking a moved file and reading a file
again. Both show what will happen and ask first. Nothing is ever removed."""
# Path from repository root: bureau/health_dialog.py
import os
import shutil
import time

from . import filetypes, groups, health, lifecycle, sources, reveal
from ._qt import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, Qt, QTreeWidget,
                  QTreeWidgetItem, QVBoxLayout)
from .i18n import tr

TITLE = tr("Santé de la bibliothèque")
BACKUPS = "sauvegardes_liens"


def saved_state(window):
    return {name: getattr(window, name) for name in ("favs", "recent", "opens", "lists", "copies", "planner", "agenda")}


def walk_errors(window, step):
    """What the scans could not read, as [(path, reason)]."""
    if window.home:
        errors = list(window.home_errors)
    else:
        errors = []

        def cancelled():
            health.check(step)
            return False
        try:
            filetypes.scan(window.lib, lambda path, error: errors.append((str(path), str(error))), cancelled=cancelled)
        except OSError as error:
            errors.append((str(window.lib), str(error)))
    if window.last_scan:
        errors += window.last_scan.errors
    return errors


def collect_report(window, step=None):
    docs = [{"key": d["key"], "path": d["path"], "mtime": d["mtime"], "kind": d["kind"],
             "offline": d["key"] in window.offline, "indexable": window.readable(d)} for d in window.docs]
    records = {name: (mtime, digest, 0, False) for name, mtime, digest in
               window.db.execute("SELECT name, mtime, hash FROM gone")}
    records.update((name, (mtime, digest, failed, True)) for name, mtime, digest, failed in
                   window.db.execute("SELECT name, mtime, hash, failed FROM files"))
    used, errors = health.references(window.root, saved_state(window))
    report = health.diagnose(window.root, window.lib, docs, used, records, window.roots, step)
    errors += walk_errors(window, step)
    listed = {os.path.normcase(str(window.lib / key)) for key, _ in report["unreadable"]}
    report["unreadable"] += [(path, why) for path, why in dict(errors).items() if os.path.normcase(path) not in listed]
    if not window.indexing:  # indexing is a choice: not having done it is not a fault
        report["pending"] = []
    return report


def relink(window, old, new):
    """Give the information of the missing file `old` to the listed file `new`. Returns why it
    was not done, or None. Files on disk are not touched; the library's JSON files are copied
    to sauvegardes_liens/ before they are rewritten."""
    outside = os.path.isabs(old)
    if sources.state(window.lib / old, window.roots if outside else [window.lib])[0] != sources.MISSING:
        return tr("Le fichier d’origine n’est plus confirmé manquant.")
    if new not in window.number:
        return tr("Le fichier de destination n’est plus là.")
    path = window.docs[window.number[new]]["path"]
    if health.open_error(path):
        return tr("Le fichier de destination ne peut pas être lu.")
    outside = outside or os.path.isabs(new)  # saved groups only follow moves within the library
    try:
        clash = health.conflicts(window.root, old, new)
        if clash:
            return tr("La destination a déjà ses propres informations : ") + ", ".join(clash) + "."
        changes = groups.rekey(window.root, lambda k: new if k == old else k)
        if changes:
            backup = window.root / BACKUPS / str(time.time_ns())
            backup.mkdir(parents=True)
            for file, *_ in changes:
                shutil.copy2(file, backup / file.name)
        done = []
        try:
            for file, before, after in changes:
                groups.write(file, after)
                done.append((file, before))
        except OSError:
            for file, before in done:
                groups.write(file, before)
            raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return tr("Informations non modifiées : {0}").format(error)

    merge_saved(window, old, new)
    if window.db.execute("SELECT 1 FROM files WHERE name=?", (new,)).fetchone():
        window.forget(old)  # the destination already has its own, current, text
    window.db.execute("DELETE FROM gone WHERE name=?", (old,))

    def renamed(key):
        return new if key == old else key
    if outside:
        window.follow(renamed)
        window.renamed_on_disk(renamed)
    else:
        window.follow_move(old, new, old.rpartition("/")[0], window.level_of(new.rpartition("/")[0]))
    window.archived = lifecycle.archived(window.root)


def merge_saved(window, old, new):
    """Join what both keys have in the settings, so that renaming old to new loses nothing."""
    if old in window.opens and new in window.opens:
        window.opens[new] += window.opens.pop(old)
    for names in [window.recent, *window.lists.values(),
                  *(day for week in window.planner.values() for day in week.values())]:
        if old in names and new in names:
            names.remove(old)
    for counts in window.copies.values():
        if old in counts and new in counts:
            counts[new] = max(counts[new], counts.pop(old))
    for week in window.agenda.values():
        for slots in week.get("times", {}).values():
            if old in slots and new in slots:
                slots.pop(old)  # the time already set for the destination stays


def reindex(window, keys):
    """Read these files again. Their current text stays searchable until the new one is ready."""
    count = 0
    for key in keys:
        if key in window.number and window.readable(window.docs[window.number[key]]):
            window.tries.pop(key, None)
            window.submit(window.docs[window.number[key]], "requested from the health check")
            count += 1
    return count


PATH = Qt.UserRole + 1  # the file a line is about


class Report(QDialog):
    def __init__(self, window, report, parent):
        super().__init__(parent)
        self.window_, self.again = window, False
        self.setWindowTitle(TITLE)
        self.resize(860, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        intro = QLabel(tr("La vérification ne modifie et ne supprime rien. Coche les éléments à réparer : "
                       "un aperçu et une confirmation précèdent chaque action."), wordWrap=True)
        layout.addWidget(intro)
        if window.source_scan or window.home_scan or window.jobs:
            layout.addWidget(QLabel(tr("Une analyse ou une indexation est en cours : ce rapport peut être incomplet."),
                                    wordWrap=True))
        self.tree = QTreeWidget()
        reveal.attach(self.tree, lambda item: item.data(0, PATH))
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(TITLE)
        layout.addWidget(self.tree)
        self.links, self.reads = [], []  # (item, old, new, how) and (item, key)
        self.fill(report)
        row = QHBoxLayout()
        self.link_button = QPushButton(tr("Relier les éléments cochés…"), autoDefault=False)
        self.link_button.setVisible(bool(self.links))
        self.read_button = QPushButton(tr("Réindexer les éléments cochés…"), autoDefault=False)
        self.read_button.setVisible(bool(self.reads))
        refresh = QPushButton(tr("Vérifier de nouveau"), autoDefault=False)
        close = QPushButton(tr("Fermer"), autoDefault=False)
        for button, action in ((self.link_button, self.relink_checked), (self.read_button, self.reindex_checked),
                               (refresh, self.refresh), (close, self.reject)):
            button.clicked.connect(lambda _, a=action: a())
            row.addWidget(button)
        layout.addLayout(row)

    def name(self, key):
        return str(self.window_.lib / key)

    def row(self, owner, text, path=None):
        item = QTreeWidgetItem(owner, [text])
        item.setToolTip(0, text)
        item.setData(0, PATH, path)
        return item

    def section(self, name, title, help_text, count):
        head = self.row(self.tree, f"{title} : {count}")
        head.setData(0, Qt.UserRole, name)
        self.row(head, help_text)
        head.setExpanded(True)
        return head

    def checkable(self, item):
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(0, Qt.Unchecked)
        return item

    def fill(self, report):
        if not any(report.values()):
            return self.row(self.tree, tr("Aucun problème trouvé."))

        def used(entry):
            uses = entry["uses"] + ([tr("texte indexé")] if entry["indexed"] else [])
            return tr("  ·  conservé : {0}").format(', '.join(uses)) if uses else ""

        if report["missing"]:
            head = self.section("missing", tr("Fichiers manquants ou déplacés"),
                                tr("Leur dossier est lisible et ils n’y sont plus. Leurs informations sont conservées."),
                                len(report["missing"]))
            for entry in report["missing"]:
                item = self.row(head, self.name(entry["key"]) + used(entry), self.name(entry["key"]))
                for new, how in entry["candidates"]:
                    sure = tr("contenu identique") if how == health.IDENTICAL else tr("même nom, contenu NON vérifié")
                    child = self.row(item, tr("Relier à {0}  ({1})").format(self.name(new), sure), self.name(new))
                    if entry["conflicts"][new]:
                        child.setText(0, child.text(0) + tr("  ·  impossible, la destination a déjà : ")
                                      + ", ".join(entry["conflicts"][new]))
                        child.setToolTip(0, child.text(0))
                    else:
                        self.links.append((self.checkable(child), entry["key"], new, sure))
                if not entry["candidates"]:
                    self.row(item, tr("Aucun fichier correspondant trouvé. Remets-le en place pour le retrouver."))
                item.setExpanded(True)
        for name, title, help_text in (
                ("unavailable", tr("Temporairement inaccessibles"),
                 tr("Rien ne prouve qu’ils ont été supprimés. Rebranche le disque ou rétablis l’accès.")),
                ("unlisted", tr("Présents mais plus affichés"),
                 tr("Hors des dossiers analysés ou ignorés. Leurs informations sont conservées."))):
            if report[name]:
                head = self.section(name, title, help_text, len(report[name]))
                for entry in report[name]:
                    why = f"  ·  {entry['reason']}" if entry.get("reason") else ""
                    self.row(head, self.name(entry["key"]) + why + used(entry), self.name(entry["key"]))
        if report["unreadable"]:
            head = self.section("unreadable", tr("Éléments illisibles"),
                                tr("Droits insuffisants, fichier verrouillé ou erreur de lecture. Corrige l’accès, "
                                "puis vérifie de nouveau."), len(report["unreadable"]))
            for key, why in report["unreadable"]:
                self.row(head, f"{self.name(key)}  ·  {why}", self.name(key))
        for name, title, help_text in (
                ("stale", tr("Index périmé"), tr("Le fichier a changé depuis sa lecture.")),
                ("failed", tr("Impossible à indexer"),
                 tr("Fichier endommagé, protégé, incomplet ou image trop grande. Un texte lu auparavant reste cherchable.")),
                ("pending", tr("Pas encore indexés"), tr("Leur contenu n’est pas encore cherchable."))):
            if report[name]:
                head = self.section(name, title, help_text, len(report[name]))
                for key in report[name]:
                    self.reads.append((self.checkable(self.row(head, self.name(key), self.name(key))), key))

    def refresh(self):
        self.again = True
        self.accept()

    def confirm(self, question):
        return QMessageBox.question(self, TITLE, question) == QMessageBox.Yes

    def relink_checked(self):
        picked = [(old, new, how) for item, old, new, how in self.links if item.checkState(0) == Qt.Checked]
        if not picked:
            return
        for side, what in ((0, tr("fichier manquant")), (1, "destination")):
            if len({x[side] for x in picked}) < len(picked):
                return QMessageBox.warning(self, TITLE, tr("Coche un seul lien par {0}.").format(what))
        lines = "\n".join(f"{old}  →  {new}  ({how})" for old, new, how in picked[:12])
        lines += "\n…" if len(picked) > 12 else ""
        if not self.confirm(tr("Relier {0} élément(s) ?\n\n{1}\n\nLes favoris, listes, étiquettes, notes et signets suivent. "
                "Aucun fichier n’est déplacé ni modifié. Une copie des informations actuelles est gardée "
                "dans « {2} ».").format(len(picked), lines, BACKUPS)):
            return
        window, failed = self.window_, []
        for old, new, _ in picked:
            problem = relink(window, old, new)
            if problem:
                failed.append(f"{old} : {problem}")
        window.save_state()
        window.scan()
        window.redraw()
        if failed:
            QMessageBox.warning(self, TITLE, tr("Non relié :\n") + "\n".join(failed[:12]))
        self.refresh()

    def reindex_checked(self):
        keys = [key for item, key in self.reads if item.checkState(0) == Qt.Checked]
        if not keys:
            return
        lines = "\n".join(map(str, keys[:12])) + ("\n…" if len(keys) > 12 else "")
        if not self.confirm(tr("Lire de nouveau {0} fichier(s) ?\n\n{1}\n\nLes fichiers ne sont pas modifiés. L’ancien texte "
                "reste cherchable tant que la lecture n’a pas réussi.").format(len(keys), lines)):
            return
        count = reindex(self.window_, keys)
        QMessageBox.information(self, TITLE, tr("{0} fichier(s) en cours de lecture. Vérifie de nouveau ensuite.").format(count))
        self.accept()


def show(window):
    parent = QApplication.activeModalWidget() or window
    again = True
    while again:
        if window.home and not window.home_ready:
            return QMessageBox.information(parent, TITLE, tr("L’analyse du dossier n’est pas terminée. Réessaie ensuite."))
        report = window.with_progress(parent, tr("Vérification de la bibliothèque…"),
                                      lambda step: collect_report(window, step))
        if report is None:
            return
        dialog = Report(window, report, parent)
        dialog.exec()
        again = dialog.again
        dialog.deleteLater()
