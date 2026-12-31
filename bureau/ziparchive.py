"""Reading ZIP archives that may come from anyone: listing, bounded reads and safe extraction.
No Qt, so it is easy to test. Names in an archive are data, never paths, until checked here."""
# Path from repository root: bureau/ziparchive.py
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from . import filetypes
from .i18n import tr

# Listing. zipfile holds the whole central directory in memory, so it is measured first.
MAX_DIRECTORY = 16 * 1024 ** 2  # bytes of the central directory
MAX_ENTRIES = 50_000
MAX_DEPTH, MAX_NAME = 32, 255  # folders in folders, characters of one name
# Extraction
MAX_FILES = 10_000
MAX_TOTAL = 2 * 1024 ** 3
MAX_RATIO, RATIO_FLOOR = 200, 10 * 1024 ** 2  # a file over the floor may not expand more than this
CHUNK = 64 * 1024
# bzip2 and LZMA are left out: zipfile expands them without limit, whatever is asked for
METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)

RESERVED = frozenset(("con", "prn", "aux", "nul", "clock$", "conin$", "conout$",
                      *(f"{port}{n}" for port in ("com", "lpt") for n in "0123456789¹²³")))
FORBIDDEN = re.compile(r'[<>:"|?*\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]')


class ArchiveError(Exception):
    """Why an archive or an entry can't be used, in words for the user."""


class Cancelled(Exception):
    pass


class Entry:
    """One record of the archive. parts is None when its name may not be used as a path;
    problem then says why. A problem with parts set means: listed, but never read."""
    def __init__(self, index, info):
        self.index, self.name, self.folder = index, info.filename, info.filename.endswith(("/", "\\"))
        self.size, self.packed, self.crc = info.file_size, info.compress_size, info.CRC
        self.encrypted = bool(info.flag_bits & 0x1)
        try:
            self.modified = datetime(*info.date_time)
        except (ValueError, TypeError):
            self.modified = None
        self.parts, self.problem = split(info.filename)
        mode = info.external_attr >> 16
        if self.problem:
            pass
        elif stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
            self.problem = tr("lien symbolique ou fichier spécial")
        elif self.encrypted:
            self.problem = tr("chiffré (protégé par un mot de passe)")
        elif info.compress_type not in METHODS:
            self.problem = tr("méthode de compression non prise en charge")
        elif too_dense(self.size, self.packed):
            self.problem = tr("compression anormale (plus de {0} fois) : possible « bombe ZIP »").format(MAX_RATIO)

    @property
    def path(self):
        return "/".join(self.parts) if self.parts else printable(self.name)

    @property
    def kind(self):
        """The type, from the name: the content is only read for a preview."""
        if self.folder:
            return tr("Dossier")
        kind = filetypes.kind_of(self.parts[-1] if self.parts else "")
        suffix = os.path.splitext(self.name)[1].lower()
        label = filetypes.KINDS[kind][0] if kind else tr("Fichier")
        return f"{label} ({suffix})" if suffix and kind != filetypes.PDF else label


def too_dense(size, packed):
    return size > RATIO_FLOOR and size > MAX_RATIO * max(packed, 1)


def printable(name):
    """A name that can be shown: control and text-direction characters are spelled out."""
    return "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in name)


def split(name):
    """(parts, None) for a name that stays inside any destination on every system, else
    (None, why). Backslashes count as separators everywhere."""
    path = name.replace("\\", "/")
    if path.startswith("/"):
        return None, tr("chemin absolu")
    if re.match(r"[A-Za-z]:", path):
        return None, tr("chemin avec une lettre de lecteur")
    parts = path[:-1].split("/") if path.endswith("/") else path.split("/")
    parts = [x for x in parts if x != "."]
    if not parts or "" in parts:
        return None, tr("nom vide")
    if ".." in parts:
        return None, tr("chemin qui sort du dossier (..)")
    if len(parts) > MAX_DEPTH:
        return None, tr("trop de dossiers imbriqués")
    for part in parts:
        if FORBIDDEN.search(part):
            return None, tr("caractère interdit dans le nom")
        if part.endswith((".", " ")):
            return None, tr("nom terminé par un point ou une espace")
        if part.split(".")[0].rstrip().casefold() in RESERVED:
            return None, tr("nom réservé par Windows")
        if len(part) > MAX_NAME:
            return None, tr("nom trop long")
    return tuple(parts), None


def signature(path):
    info = os.stat(path)
    return info.st_size, info.st_mtime_ns


def open_zip(path):
    """The archive, open for reading. Refuses one whose directory is too large before
    zipfile loads it."""
    try:
        info = os.stat(path)
        if getattr(info, "st_file_attributes", 0) & filetypes.ONLINE_ONLY:
            raise ArchiveError(tr("Archive en ligne seulement : ouvre-la d’abord pour la télécharger."))
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError(tr("Ce n’est pas un fichier."))
        with open(path, "rb") as file:
            end = zipfile._EndRecData(file)  # the reading zipfile itself relies on
        if not end:
            raise ArchiveError(tr("Ce fichier n’est pas une archive ZIP lisible (endommagée ou incomplète)."))
        if end[zipfile._ECD_SIZE] > MAX_DIRECTORY or end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ENTRIES:
            raise too_many()
        archive = zipfile.ZipFile(path)
    except ArchiveError:
        raise
    except OSError as error:
        raise ArchiveError(tr("Impossible de lire l’archive : {0}").format(error.strerror or error)) from error
    except Exception as error:  # a hostile file can make the parser raise almost anything
        raise ArchiveError(tr("Archive ZIP endommagée ou non prise en charge : {0}").format(error)) from error
    if len(archive.infolist()) > MAX_ENTRIES:
        archive.close()
        raise too_many()
    return archive


def too_many():
    return ArchiveError(tr("Archive trop grande pour être parcourue (plus de {0} éléments). Ouvre-la avec une "
            "application externe.").format(MAX_ENTRIES))


class Listing:
    """What an archive holds. The file is closed again at once, so it is never locked."""
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.signature = signature(path)
        except OSError as error:
            raise ArchiveError(tr("Impossible de lire l’archive : {0}").format(error.strerror or error)) from error
        with open_zip(path) as archive:
            self.entries = [Entry(n, info) for n, info in enumerate(archive.infolist())]
        self.refused = [x for x in self.entries if x.parts is None]
        self.files, self.folders = {}, {(): {}}  # folders[parts] = {name: is a folder}
        self.entry_of = {}  # parts of a file -> the entry kept for it
        for entry in self.entries:
            if entry.parts is None:
                continue
            for depth in range(len(entry.parts)):
                parent, name = entry.parts[:depth], entry.parts[depth]
                folder = depth < len(entry.parts) - 1 or entry.folder
                children = self.folders.setdefault(parent, {})
                children[name] = children.get(name, False) or folder
                if folder:
                    self.folders.setdefault(entry.parts[:depth + 1], {})
            if not entry.folder:
                if entry.parts in self.entry_of:  # the last one wins, as in most tools
                    self.refused.append(self.entry_of[entry.parts])
                    self.entry_of[entry.parts].problem = tr("nom en double dans l’archive")
                    self.entry_of[entry.parts].parts = None
                self.entry_of[entry.parts] = entry
        for parts in [x for x in self.entry_of if x in self.folders]:  # a file and a folder of one name
            entry = self.entry_of.pop(parts)
            entry.problem, entry.parts = tr("même nom qu’un dossier de l’archive"), None
            self.refused.append(entry)

    @property
    def total(self):
        return sum(x.size for x in self.entries if not x.folder)

    def under(self, chosen):
        """The files and empty folders at or below the chosen parts, once each, in order."""
        chosen = set(chosen)

        def inside(parts):
            return any(parts[:n] in chosen for n in range(len(parts) + 1))
        files = [entry for parts, entry in self.entry_of.items() if inside(parts)]
        empty = [parts for parts, children in self.folders.items() if parts and not children and inside(parts)]
        return sorted(files, key=lambda x: x.parts), sorted(empty)

    def check_unchanged(self):
        try:
            same = signature(self.path) == self.signature
        except OSError:
            same = False
        if not same:
            raise ArchiveError(tr("L’archive a été modifiée ou supprimée : ferme cette fenêtre et ouvre-la de nouveau."))


def stream(archive, entry, write, limit=None, step=None):
    """Give the content of an entry to write(chunk), at most `limit` bytes of it. Returns the
    number of bytes. step(n) is told about each chunk and may raise Cancelled."""
    if entry.problem:
        raise ArchiveError(entry.problem.capitalize() + ".")
    wanted = entry.size if limit is None else min(entry.size, limit)
    done = 0
    try:
        with archive.open(archive.infolist()[entry.index]) as source:
            while done < wanted:
                chunk = source.read(min(CHUNK, wanted - done))
                if not chunk:
                    break
                write(chunk)
                done += len(chunk)
                if step:
                    step(len(chunk))
            if limit is None or limit >= entry.size:
                source.read(1)  # the checksum is verified at the end
    except (ArchiveError, Cancelled, OSError):
        raise
    except Exception as error:  # BadZipFile, zlib.error, EOFError…
        raise ArchiveError(tr("Contenu endommagé : {0}").format(error)) from error
    if done != wanted:
        raise ArchiveError(tr("Contenu incomplet : l’archive est endommagée."))
    return done


def read(listing, entry, limit=None, step=None):
    """The content of an entry, or its first `limit` bytes, in memory. Nothing is written."""
    listing.check_unchanged()
    data = bytearray()
    with open_zip(listing.path) as archive:
        stream(archive, entry, data.extend, limit, step)
    return bytes(data)


# --- extraction ---------------------------------------------------------------------------

NEW, EXISTS, REFUSED = "nouveau", tr("existe déjà"), tr("refusé")


class Item:
    def __init__(self, entry, parts, target, state, why=""):
        self.entry, self.parts, self.target, self.state, self.why = entry, parts, target, state, why

    @property
    def size(self):
        return self.entry.size if self.entry else 0


class Plan:
    """What extracting would do, before anything is written. entry None: an empty folder."""
    def __init__(self, listing, root, items):
        self.listing, self.root, self.items = listing, root, items

    def of(self, state):
        return [x for x in self.items if x.state == state]

    @property
    def total(self):
        return sum(x.size for x in self.items if x.state != REFUSED)


def blocked(root, parts, folder=False):
    """Why nothing may be written at root/parts, or None. root is a real path. Links and
    junctions below it are never written through: they can lead anywhere."""
    current = root
    for n, part in enumerate(parts):
        current = os.path.join(current, part)
        if os.path.normcase(os.path.realpath(current)) != os.path.normcase(current):
            return tr("un lien ou un raccourci de dossier se trouve sur le chemin")
        last = n == len(parts) - 1
        if os.path.lexists(current):
            if (not last or folder) and not os.path.isdir(current):
                return tr("un fichier porte le nom d’un dossier à créer")
            if last and not folder and not os.path.isfile(current):
                return tr("un dossier porte déjà ce nom")
    return None


def plan(listing, chosen, destination):
    """chosen: parts of the files and folders picked, () for everything."""
    listing.check_unchanged()
    if not os.path.isdir(destination):
        raise ArchiveError(tr("Le dossier de destination n’existe plus."))
    root = os.path.realpath(destination)
    files, empty = listing.under(chosen)
    refused = listing.refused if () in set(chosen) else []
    if len(files) + len(empty) > MAX_FILES:
        raise ArchiveError(tr("Trop d’éléments à extraire d’un coup (plus de {0}). Choisis des sous-dossiers.").format(MAX_FILES))
    items, taken = [], set()
    for entry, parts in [(x, x.parts) for x in files] + [(None, x) for x in empty]:
        target = Path(root, *parts)
        same = os.path.normcase(str(target)).casefold()
        why = entry.problem if entry else None
        if not why and same in taken:
            why = tr("autre élément de même nom (majuscules mises à part)")
        why = why or blocked(root, parts, entry is None)
        if not why and entry and os.path.exists(target) and os.path.samefile(target, listing.path):
            why = tr("c’est l’archive elle-même")
        taken.add(same)
        state = REFUSED if why else EXISTS if entry and os.path.exists(target) else NEW
        items.append(Item(entry, parts, target, state, why or ""))
    items += [Item(x, None, None, REFUSED, x.problem) for x in refused]
    found = Plan(listing, root, items)
    if found.total > MAX_TOTAL:
        raise ArchiveError(tr("Le contenu choisi dépasse {0} Go une fois décompressé.").format(MAX_TOTAL // 1024 ** 3))
    return found


class Result:
    def __init__(self):
        self.written, self.folders, self.skipped, self.errors, self.cancelled = [], 0, [], [], False


def make_folders(root, parts, created):
    current = root
    for part in parts:
        current = os.path.join(current, part)
        try:
            os.mkdir(current)
            created.append(current)
        except FileExistsError:
            if not os.path.isdir(current):
                raise


def origin(path):
    """The « downloaded from the Internet » mark of a file on Windows, None if it has none."""
    if os.name != "nt":
        return None
    try:
        with open(f"{path}:Zone.Identifier", "rb") as file:
            return file.read(4096)
    except OSError:
        return None


def mark(path, zone):
    if zone:
        try:
            with open(f"{path}:Zone.Identifier", "wb") as file:
                file.write(zone)
        except OSError:  # a disk that can't hold the mark
            pass


def write_file(archive, item, replace, zone, step):
    """Write beside the target, then take its place in one step: a failure or a cancel leaves
    what was there."""
    handle, temp = tempfile.mkstemp(prefix=".extraction-", suffix=".tmp", dir=item.target.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            stream(archive, item.entry, out.write, step=step)
        if os.name != "nt":
            os.chmod(temp, 0o644)  # mkstemp allows the owner only; never executable
        mark(temp, zone)
        if item.entry.modified:
            try:
                when = time.mktime(item.entry.modified.timetuple())
                os.utime(temp, (when, when))
            except (OSError, ValueError, OverflowError):
                pass
        if replace:
            os.replace(temp, item.target)
        elif os.path.lexists(item.target):
            raise ArchiveError(tr("Ce fichier est apparu depuis l’aperçu : il n’a pas été remplacé."))
        else:
            os.rename(temp, item.target)
    finally:
        if os.path.lexists(temp):
            os.remove(temp)


def extract(found, overwrite=False, step=None):
    """Carry out a plan. Existing files are replaced only if overwrite, and only those the plan
    listed as existing. step(done, total) returns False to cancel: finished files stay,
    the one being written and the folders left empty are removed."""
    result, created, done, total = Result(), [], 0, found.total

    def advance(count):
        nonlocal done
        done += count
        if step and not step(done, total):
            raise Cancelled
    found.listing.check_unchanged()
    if total > shutil.disk_usage(found.root).free:
        raise ArchiveError(tr("Pas assez d’espace libre dans le dossier de destination."))
    zone = origin(found.listing.path)
    with open_zip(found.listing.path) as archive:
        try:
            for item in found.items:
                name = item.entry.path if item.entry else "/".join(item.parts)
                if item.state == REFUSED:
                    result.errors.append((name, item.why))
                    continue
                if item.state == EXISTS and not overwrite:
                    result.skipped.append(name)
                    continue
                advance(0)
                try:
                    why = blocked(found.root, item.parts, item.entry is None)  # again: things change
                    if why:
                        raise ArchiveError(why)
                    if item.entry is None:
                        make_folders(found.root, item.parts, created)
                        result.folders += 1
                        continue
                    make_folders(found.root, item.parts[:-1], created)
                    write_file(archive, item, item.state == EXISTS, zone, advance)
                    result.written.append(item.target)
                except ArchiveError as error:
                    result.errors.append((name, str(error).rstrip(".")))
                except OSError as error:
                    result.errors.append((name, error.strerror or str(error)))
        except Cancelled:
            result.cancelled = True
        finally:
            if result.cancelled or result.errors:
                kept = {Path(found.root, *x.parts) for x in found.items if x.entry is None and x.state != REFUSED}
                for folder in reversed(created):
                    if Path(folder) not in kept:
                        try:
                            os.rmdir(folder)  # only succeeds when empty
                        except OSError:
                            pass
    return result
