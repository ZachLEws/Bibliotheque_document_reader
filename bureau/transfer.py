"""Copy, cut, paste and drop between the library, folders and other applications: the questions
asked, the progress shown, and the information that follows the files that moved."""
# Path from repository root: bureau/transfer.py
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

from . import fileops, filetypes, groups, lifecycle
from ._qt import (QApplication, QByteArray, QCheckBox, QFile, QLabel, QMenu, QMessageBox, QMimeData, QPoint, Qt,
                  QUrl)
from .config import SEP
from .fileops import COPY, MOVE
from .paths import nfc
from .printing import progress
from .sources import inside
from .i18n import tr

JOURNAL = "transfert_en_cours.jsonl"
CHOICES = {fileops.REPLACE: tr("Remplacer"), fileops.MERGE: tr("Fusionner les dossiers"),
           fileops.RENAME: tr("Garder les deux"), fileops.SKIP: tr("Ignorer")}
# how each system says that the files of the clipboard were cut, not copied
WINDOWS_EFFECT = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
GNOME, KDE = "x-special/gnome-copied-files", "application/x-kde-cutselection"


# --- clipboard and drag data -----------------------------------------------------
def mime_for(paths, cut=False):
    """Files as other applications expect them."""
    data = QMimeData()
    urls = [QUrl.fromLocalFile(str(p)) for p in paths]
    data.setUrls(urls)
    data.setData(WINDOWS_EFFECT, QByteArray((2 if cut else 5).to_bytes(4, "little")))
    data.setData(GNOME, QByteArray("\n".join(["cut" if cut else "copy", *(u.toString(QUrl.FullyEncoded)
                                                                         for u in urls)]).encode()))
    if cut:
        data.setData(KDE, QByteArray(b"1"))
    return data


def paths_in(data):
    return [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data else []


def was_cut(data):
    effect = bytes(data.data(WINDOWS_EFFECT))
    if len(effect) >= 4:
        return bool(int.from_bytes(effect[:4], "little") & 2)
    return bytes(data.data(GNOME)).startswith(b"cut") or bytes(data.data(KDE)) == b"1"


def to_clipboard(paths, cut=False):
    if paths:
        QApplication.clipboard().setMimeData(mime_for(paths, cut))


def from_clipboard():
    """(paths, True if they were cut)."""
    data = QApplication.clipboard().mimeData()
    paths = paths_in(data)
    return paths, bool(paths) and was_cut(data)


# --- what was cut shows grey until it is pasted or given up --------------------------
CUT_OPACITY = 0.4


def place(path):
    """A path written one way, to compare."""
    return os.path.normcase(os.path.abspath(path))


def cut_places():
    paths, cut = from_clipboard()
    return {place(p) for p in paths} if cut else set()


def cancel_cut():
    """True if something was cut: it no longer is."""
    if not from_clipboard()[1]:
        return False
    QApplication.clipboard().clear()
    return True


def drag_preview(drag, paths):
    """The name, or the number of files, follows the pointer."""
    label = QLabel(Path(paths[0]).name if len(paths) == 1 else tr("{0} éléments").format(len(paths)))
    label.setTextFormat(Qt.PlainText)
    label.setProperty("verbatim", True)
    label.setStyleSheet("padding: 4px 10px; border: 1px solid palette(highlight); border-radius: 4px;")
    label.adjustSize()
    drag.setPixmap(label.grab())
    drag.setHotSpot(QPoint(-12, -8))


def ask_mode(position, parent=None):
    """After a drop: COPY, MOVE or None. Never guessed."""
    menu = QMenu(parent)
    copy = menu.addAction(tr("Copier ici"))
    move = menu.addAction(tr("Déplacer ici"))
    menu.addSeparator()
    menu.addAction(tr("Annuler"))
    chosen = menu.exec(position)
    menu.deleteLater()
    return COPY if chosen == copy else MOVE if chosen == move else None


def drop_mode(modifiers, position, parent=None):
    """Ctrl copies, Shift moves, else the choice is asked."""
    if modifiers & Qt.ControlModifier:
        return COPY
    if modifiers & Qt.ShiftModifier:
        return MOVE
    return ask_mode(position, parent)


# --- keys and places --------------------------------------------------------------
def real(path):
    """The real folder holding path, and its own name: a link is not followed."""
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def key_of(library, path, resolved=False):
    """The key under which information about this file is kept. resolved: the folder of path
    is already a real path."""
    path = path if resolved else real(path)
    lib = str(library.lib)
    if inside(path, lib) and os.path.normcase(path) != os.path.normcase(lib):
        return nfc(Path(os.path.relpath(path, lib)).as_posix())
    return nfc(Path(path).as_posix())


def in_library(library, path):
    return inside(real(path), str(library.lib))


def app_data(library, path):
    """True for the files the application keeps beside the library."""
    path, root = real(path), os.path.realpath(library.root)
    return inside(path, root) and (library.home or not inside(path, str(library.lib)))


def source_problem(library, source, mode):
    """Why this file or folder must stay where it is, or None."""
    from . import workspaces
    if mode != MOVE:
        return None
    path = real(source)
    if app_data(library, path) or os.path.normcase(path) == os.path.normcase(str(library.lib)):
        return tr("l’application en a besoin à cet endroit")
    for root in workspaces.other_roots():
        root = os.path.realpath(root)
        if inside(path, root) and not inside(os.path.realpath(library.root), root):
            return (tr("il appartient à la bibliothèque d’un autre espace ou utilisateur : "
                    "copie-le, ou déplace-le depuis cet espace"))
    if os.path.isdir(path) and (why := library.protected(path)):
        return why
    if any(inside(str(window.path), path) for window in library.editors):
        return tr("il est ouvert dans l’éditeur : ferme-le d’abord")
    return None


def destination_problem(library, folder):
    if not os.path.isdir(folder):
        return tr("Le dossier de destination n’existe pas ou n’est pas accessible.")
    if app_data(library, folder):
        return tr("Ce dossier contient les données de l’application : rien n’y est ajouté.")
    return None


# --- questions ---------------------------------------------------------------------
class Conflicts:
    """Asks about each name already taken, unless the answer is kept for those that follow."""
    def __init__(self, parent):
        self.parent, self.kept = parent, set()

    def __call__(self, source, target, allowed):
        kept = next((x for x in self.kept if x in allowed), None)
        if kept:
            return kept
        box = QMessageBox(self.parent)
        box.setWindowTitle(tr("Ce nom est déjà pris"))
        box.setTextFormat(Qt.PlainText)
        box.setText(tr("« {0} » existe déjà dans :\n{1}\n\nÀ ajouter : {2}\n{3}\n\nDéjà là : {4}").format(target.name, target.parent, source, self.describe(source), self.describe(target)))
        if fileops.REPLACE in allowed:
            box.setInformativeText(tr("Remplacer envoie l’ancien fichier à la corbeille."))
        buttons = {box.addButton(CHOICES[choice], QMessageBox.ActionRole): choice for choice in allowed}
        cancel = box.addButton(tr("Annuler"), QMessageBox.RejectRole)
        box.setEscapeButton(cancel)
        box.setDefaultButton(next(b for b, c in buttons.items() if c == fileops.RENAME))
        every = QCheckBox(tr("Faire de même pour les conflits suivants"))
        box.setCheckBox(every)
        box.exec()
        choice = buttons.get(box.clickedButton())
        if choice and every.isChecked():
            self.kept.add(choice)
        box.deleteLater()
        return choice

    @staticmethod
    def describe(path):
        try:
            info = os.stat(path)
        except OSError:
            return "illisible"
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(info.st_mtime))
        if os.path.isdir(path):
            return tr("dossier, modifié le {0}").format(when)
        return tr("{0:,} octets, modifié le {1}").format(info.st_size, when).replace(",", " ")


def listed(items, limit=10):
    lines = [str(x) for x in items[:limit]]
    return "\n".join(lines) + (tr("\n… et {0} autre(s)").format(len(items) - limit) if len(items) > limit else "")


def confirm(parent, plan):
    """A move or a replacement is only done once confirmed."""
    replaced = [op.target for op in plan.ops if op.replace]
    if plan.mode != MOVE and not replaced:
        return True
    verb = tr("Déplacer") if plan.mode == MOVE else tr("Copier")
    text = tr("{0} {1} élément(s) ?\n\n").format(verb, len(plan.ops)) + listed([f"{op.source}  →  {op.target}" for op in plan.ops])
    if replaced:
        text += tr("\n\n{0} fichier(s) seront remplacés ; les anciens iront à la corbeille.").format(len(replaced))
    box = QMessageBox(QMessageBox.Question, verb, text, QMessageBox.Yes | QMessageBox.No, parent)
    box.setTextFormat(Qt.PlainText)
    box.setDefaultButton(QMessageBox.No)
    answer = box.exec()
    box.deleteLater()
    return answer == QMessageBox.Yes


def report(parent, result, mode):
    """Says what did not happen, and what did before that."""
    if not (result.failed or result.skipped or result.cancelled):
        return
    done = len(result.moved if mode == MOVE else result.copied)
    text = tr("Opération annulée.\n") if result.cancelled else ""
    text += tr("{0} élément(s) {1}.").format(done, tr('déplacé(s)') if mode == MOVE else tr('copié(s)'))
    if result.cancelled and done:
        text += tr(" Ce qui est fait reste fait ; le reste n’a pas bougé.")
    if result.skipped:
        text += tr("\n\nLaissés de côté :\n") + listed([f"{p} : {why}" for p, why in result.skipped])
    if result.failed:
        text += tr("\n\nÉchecs (les originaux concernés sont conservés) :\n") + \
            listed([f"{p} : {why}" for p, why in result.failed])
    box = QMessageBox(QMessageBox.Warning if result.failed else QMessageBox.Information,
                      tr("Déplacement") if mode == MOVE else tr("Copie"), text, QMessageBox.Ok, parent)
    box.setTextFormat(Qt.PlainText)
    box.exec()
    box.deleteLater()


# --- information that follows the files ----------------------------------------------
def renaming(library, moves):
    """The function giving the new key of every key, for moves [(source, target, is folder)]."""
    exact, folders = {}, []
    for source, target, is_dir in moves:
        old, new = key_of(library, source), key_of(library, target)
        exact[old] = new
        if is_dir:  # inside the library keys are relative, outside they are full paths
            folders.append((old, new))
    folders.sort(key=lambda x: -len(x[0]))

    def key(name):
        if name in exact:
            return exact[name]
        for old, new in folders:
            if name.startswith(old + "/"):
                return new + name[len(old):]
        return name
    return key


def level_renaming(library, moves):
    """Saved groups follow the folders of the library that moved."""
    changes = []
    for source, target, is_dir in moves:
        if is_dir and in_library(library, source) and in_library(library, target):
            old = key_of(library, source)
            level = next((l for l, f in library.level_folders.items() if nfc(f) == old), None)
            if level:
                changes.append((level, library.level_of(key_of(library, target))))

    def level(value):
        for old, new in changes:
            value = groups.under(old, new, SEP)(value)
        return value
    return level, bool(changes)


def clear_targets(root, key):
    """A file that takes the place of another, or a name that kept old information: what comes
    with the file wins. A dated copy of the file changed is kept."""
    for name in ("modifications.json", "suivi.json", "signets.json"):
        path = root / name
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        arriving = {key(nfc(k)) for k, v in data.items() if v and key(nfc(k)) != nfc(k)}
        stale = [k for k in data if nfc(k) in arriving and key(nfc(k)) == nfc(k)]
        if stale:
            shutil.copy2(path, root / f"{path.stem}.backup-{time.time_ns()}.json")
            for k in stale:
                del data[k]
            groups.write(path, json.dumps(data, ensure_ascii=False, indent=2))


def follow(library, moves):
    """Favorites, lists, planner, groups, tags, bookmarks and the search index follow the files
    that moved. Raises OSError, ValueError or sqlite3.Error."""
    if not moves:
        return
    key = renaming(library, moves)
    level, levels_changed = level_renaming(library, moves)
    clear_targets(library.root, key)
    for path, _, after in groups.rekey(library.root, key, level if levels_changed else None):
        if path.name == "index.json":
            shutil.copy2(path, library.root / f"index.backup-{time.time_ns()}.json")
        groups.write(path, after)
    library.follow(key)
    library.renamed_on_disk(key)
    for mapping in (library.external, library.discovered):  # an entry that left the outside folders
        for name in [n for n in mapping if not os.path.isabs(n) or not os.path.lexists(n)]:
            del mapping[name]
    for name in [n for n in library.home_found if os.path.isabs(n)]:
        del library.home_found[name]
    # a list that held both a file and the one it replaced names it once
    library.lists = {n: list(dict.fromkeys(v)) for n, v in library.lists.items()}
    for week in library.planner.values():
        for day in week:
            week[day] = list(dict.fromkeys(week[day]))
    for source, target, is_dir in moves:
        if not is_dir and in_library(library, source) and in_library(library, target):
            old, new = key_of(library, source), key_of(library, target)
            if old.rpartition("/")[0] != new.rpartition("/")[0]:
                library.regroup(new, old.rpartition("/")[0], library.level_of(new.rpartition("/")[0]))
    if levels_changed:
        library.rename_levels(level)
    library.archived = lifecycle.archived(library.root)
    library.save_state()


def trash(library, path):
    """Put aside a file that is being replaced. Raises OSError: it is then left alone."""
    file = QFile(str(path))
    if not file.moveToTrash():
        raise OSError(tr("la corbeille n’est pas disponible ici : le fichier existant est conservé"))
    lifecycle.record_trash(library, path.name, file.fileName())


def run(library, parent, plan):
    """Do a plan behind a progress window, then update everything that refers to the files."""
    journal = fileops.Journal(library.root / JOURNAL) if plan.mode == MOVE else None
    moving = [op for op in plan.ops if plan.mode == MOVE or op.replace]
    if moving:  # their windows let go of the files
        touched = [str(op.source) for op in moving] + [str(op.target) for op in moving if op.replace]
        library.close_viewers([d["key"] for d in library.docs
                               if any(inside(real(d["path"]), real(x)) for x in touched)])
    box = progress(parent, tr("Déplacement…") if plan.mode == MOVE else tr("Copie…"), 1000)
    box.setWindowModality(Qt.ApplicationModal)  # no other change to the files meanwhile
    box.setMinimumDuration(400)
    seen = [0.0]

    def step(done, total, name):
        now = time.monotonic()
        if now - seen[0] > 0.05:
            seen[0] = now
            box.setLabelText(f"{tr('Déplacement') if plan.mode == MOVE else tr('Copie')} : {name}")
            box.setValue(min(999, done * 1000 // total) if total else 0)
            QApplication.processEvents()
        return box.wasCanceled()

    # the window must not reread folders halfway through, and take moved files for deleted ones
    timers = [t for t in (library.watcher, library.watch_timer, library.source_timer, library.home_timer,
                          library.project_timer, library.collector) if t.isActive()]
    for timer in timers:
        timer.stop()
    result = None
    library.transferring = True
    try:
        result = fileops.execute(plan, lambda path: trash(library, path), step, journal)
    finally:
        box.reset()
        box.deleteLater()
        try:
            if result:
                for target in result.replaced:  # same name, other content: indexed again
                    library.forget(key_of(library, target))
                library.db.commit()
                follow(library, result.moved)
                if journal:
                    journal.clear()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as error:
            QMessageBox.warning(parent, tr("Informations des fichiers"),
                                tr("Les fichiers ont été déplacés, mais leurs informations n’ont pas toutes suivi.\nCe sera "
                                        "repris au prochain démarrage.\n\n{0}").format(error))
        finally:
            library.transferring = False
            for timer in timers:
                timer.start()
            library.files_changed()
    return result


def transfer(library, sources, folder, mode, parent=None, decide=None):
    """Copy or move files into a folder, after asking what has to be asked.
    Returns the result, None if nothing was started."""
    parent = parent or library
    if library.transferring:  # one at a time
        return None
    folder = Path(folder)
    title = tr("Déplacer") if mode == MOVE else tr("Copier")
    if problem := destination_problem(library, folder):
        QMessageBox.warning(parent, title, problem)
        return None
    into_library = in_library(library, folder)

    def refuse(source):
        if why := source_problem(library, source, mode):
            return why
        if into_library and os.path.isfile(source) and not filetypes.kind_of(source.name):
            return tr("type non pris en charge par la bibliothèque")
    if (library.root / JOURNAL).exists():
        recover(library)
        if (library.root / JOURNAL).exists():
            return None
    try:
        plan = fileops.plan(sources, folder, mode, decide or Conflicts(parent), refuse)
    except fileops.Cancelled:
        return None
    except OSError as error:
        QMessageBox.warning(parent, title, str(error))
        return None
    if not plan.ops:
        result = fileops.Result(skipped=plan.skipped)
        report(parent, result, mode)
        return result
    if mode == MOVE:
        try:  # read first: no file moves if its information could not follow
            groups.rekey(library.root, lambda k: k)
        except (OSError, ValueError) as error:
            QMessageBox.warning(parent, title, tr("Les informations de la bibliothèque sont illisibles : rien n’a été déplacé.\n{0}").format(error))
            return None
    if not confirm(parent, plan):
        return None
    result = run(library, parent, plan)
    report(parent, result, mode)
    return result


def paste(library, folder, parent=None):
    """Paste the files of the clipboard into a folder."""
    paths, cut = from_clipboard()
    if not paths:
        QMessageBox.information(parent or library, tr("Coller"), tr("Le presse-papiers ne contient aucun fichier."))
        return None
    if library.transferring:
        return None
    result = transfer(library, paths, folder, MOVE if cut else COPY, parent)
    if cut:  # pasted or given up: nothing stays cut
        cancel_cut()
    return result


def recover(library):
    """Finish updating the information of a move the application did not get to the end of."""
    journal = fileops.Journal(library.root / JOURNAL)
    try:
        moves, temps = journal.read()
        for temp in temps:  # half-written copies: their originals were never removed
            if temp.name.endswith(fileops.PARTIAL):
                temp.unlink(missing_ok=True)
        done = [(s, t, d) for s, t, d in moves if os.path.lexists(t) and not os.path.lexists(s)]
        follow(library, done)
        journal.clear()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as error:
        QMessageBox.warning(library, tr("Déplacement interrompu"),
                            tr("Impossible de terminer la mise à jour des informations :\n{0}").format(error))
        return
    library.files_changed()
    if done:
        QMessageBox.information(library, tr("Déplacement interrompu"),
                                tr("Un déplacement avait été interrompu. Les informations des {0} élément(s) déjà déplacés "
                                        "ont été mises à jour.").format(len(done)))
