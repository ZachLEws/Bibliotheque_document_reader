"""`Bibliotheque --self-test [report file]`: check that a package holds what it needs.

It opens no window and reads or writes no setting or library. The exit code is 0 when all is
well; a windowed build has no console, hence the report file."""
# Path from repository root: bureau/selftest.py
import importlib
import json
import pkgutil
from pathlib import Path

from . import version
from .paths import resource_path


def problems():
    found = []
    import bureau
    for module in pkgutil.iter_modules(bureau.__path__):
        if module.name != "__main__":
            try:
                importlib.import_module(f"bureau.{module.name}")
            except Exception as error:  # any failure makes the package unusable
                found.append(f"import bureau.{module.name}: {type(error).__name__}: {error}")
    try:
        json.loads(Path(resource_path("index.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        found.append(f"index.json: {error}")
    import pymupdf
    from ._qt import QApplication, QImage
    app = QApplication.instance() or QApplication([])
    for picture in ("assets/images/biblio.png", "assets/filetypes/pdf.svg", "assets/languages/python.svg"):
        if QImage(resource_path(picture)).isNull():
            found.append(f"unreadable: {picture}")
    try:
        with pymupdf.open() as document:
            document.new_page().get_pixmap()
    except Exception as error:
        found.append(f"PyMuPDF: {error}")
    app.processEvents()
    return found


def run(arguments):
    found = problems()
    text = "\n".join([f"version {version.VERSION}", *(found or ["OK"])]) + "\n"
    if arguments:
        Path(arguments[0]).write_text(text, encoding="utf-8")
    elif __debug__:
        print(text, end="")
    return 1 if found else 0
