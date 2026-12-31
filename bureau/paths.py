"""Resource, library, cache, and text-normalization helpers."""
# Path from repository root: bureau/paths.py
import hashlib
from functools import lru_cache
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

if "TESSDATA_PREFIX" not in os.environ:
    for folder in (r"C:\Program Files\Tesseract-OCR\tessdata", "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata"):
        if os.path.isdir(folder):
            os.environ["TESSDATA_PREFIX"] = folder
            break

from ._qt import QStandardPaths
from .i18n import tr

def resource_path(relative_path: str | Path) -> str:
    """Return the absolute path to a bundled resource or its source-tree copy."""
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return str(base_path / relative_path)


def find_root(folder):
    """The folder holding index.json and bibliothèque, or None."""
    for root in (folder, folder / "ressources"):
        if (root / "index.json").is_file() and any(nfc(p.name) == nfc("bibliothèque") for p in root.iterdir() if p.is_dir()):
            return root

def create_default_library():
    """Create the first-run library in Documents, outside the bundled application."""
    documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    if not documents:
        raise OSError(tr("Impossible de trouver le dossier Documents."))
    root = Path(documents) / "Bibliotheque"
    root.mkdir(parents=True, exist_ok=True)
    (root / "bibliothèque").mkdir(exist_ok=True)
    index = root / "index.json"
    if not index.exists():
        bundled_index = Path(resource_path("index.json"))
        if not bundled_index.is_file():
            raise FileNotFoundError(tr("Ressource intégrée introuvable : {0}").format(bundled_index))
        shutil.copy2(bundled_index, index)
    return root

def cache_path(library_root):
    """Return a writable, per-library cache outside the install/resource folder."""
    cache_location = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    if not cache_location:
        raise OSError(tr("Impossible de trouver le dossier de cache de l’application."))
    library_key = hashlib.sha256(os.path.normcase(str(library_root.resolve())).encode("utf-8")).hexdigest()[:16]
    return Path(cache_location) / "libraries" / library_key

nfc = lambda s: unicodedata.normalize("NFC", s)

def ligatures(s):
    return s.replace("œ", "oe").replace("Œ", "Oe").replace("æ", "ae").replace("Æ", "Ae")

@lru_cache(maxsize=400_000)  # the same names and words come back at every refresh
def norm(s):
    s = unicodedata.normalize("NFKD", ligatures(s).lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in s if not unicodedata.combining(c))))
