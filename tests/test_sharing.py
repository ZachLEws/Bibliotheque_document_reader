# Path from repository root: tests/test_sharing.py
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from bureau import app, sources, workspaces
from dispose import dispose

FILES = ("lesson.pdf", "sheet.csv", "photo.png", "script.py", "sub/sheet.csv")
EDITS = {"sheet.csv": {"title": "Résultats", "tags": ["bilan", "été"], "notes": "À revoir lundi"}}


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(sources.canonical(temp.name))

        def store(name):
            return QSettings(str(self.base / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda root: self.base / f"cache-{root.name}")):
            self.patch(target, name, value)
        self.told = self.patch(app.QMessageBox, "information")
        self.warned = self.patch(app.QMessageBox, "warning")
        self.asked = self.patch(app.QMessageBox, "question", return_value=QMessageBox.Yes)
        self.target = self.base / "list.zip"

    def patch(self, target, name, *args, **kwargs):
        patcher = mock.patch.object(target, name, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def library(self, name, files=(), edits=None):
        root = self.base / name
        lib = root / "bibliothèque"
        lib.mkdir(parents=True)
        for file in files:
            path = lib / file
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".pdf":
                with pymupdf.open() as document:
                    document.new_page().insert_text((72, 72), file)
                    document.save(path)
            else:
                path.write_text(f"content of {file}", encoding="utf-8")
        (root / "index.json").write_text(json.dumps(
            {"x": {"fichiers": ["sheet.csv"], "niveaux": ["primaire_2"], "matieres": ["math"]}} if files else {}), encoding="utf-8")
        (root / "modifications.json").write_text(json.dumps(edits or {}), encoding="utf-8")
        window = app.Library(root)
        self.addCleanup(dispose, window)
        return window

    def export(self, window, keys, **kwargs):
        window.write_zip(str(self.target), "Ma liste", keys, kwargs.pop("counts", {}), window, **kwargs)

    def contents(self):
        with zipfile.ZipFile(self.target) as archive:
            return sorted(archive.namelist()), json.loads(archive.read("liste.json").decode("utf-8"))

    def message(self):
        return self.told.call_args[0][2]

    def snapshot(self, window):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in window.lib.rglob("*") if p.is_file()}

    def test_manifest_and_files_of_every_type(self):
        window = self.library("mine", (*FILES, "tool/pyproject.toml"), EDITS)
        before = self.snapshot(window)
        self.export(window, [*FILES, "tool"], counts={"sheet.csv": 3}, missing=["gone.docx"])
        names, manifest = self.contents()
        self.assertEqual(names, ["files/photo.png", "files/script.py", "files/sheet (2).csv", "files/sheet.csv",
                                 "liste.json", "pdf/lesson.pdf"])
        self.assertEqual((manifest["format"], manifest["version"], manifest["name"]), ("bureau-liste", 1, "Ma liste"))
        entries = {d["file"]: d for d in manifest["documents"]}
        sheet = entries["sheet.csv"]
        self.assertEqual((sheet["title"], sheet["filename"], sheet["type"], sheet["tags"], sheet["notes"], sheet["copies"]),
                         ("Résultats", "sheet.csv", "spreadsheet", ["bilan", "été"], "À revoir lundi", 3))
        self.assertEqual((sheet["niveaux"], sheet["matieres"]), (["primaire_2"], ["math"]))
        self.assertEqual(entries["sheet (2).csv"]["filename"], "sheet.csv")
        self.assertNotIn("notes", entries["photo.png"])
        self.assertNotIn(self.base.name, json.dumps(manifest))
        for text in ("5 fichier(s)", "gone.docx : introuvable", "tool : dossier de projet"):
            self.assertIn(text, self.message())
        self.assertEqual(self.snapshot(window), before)

    def test_round_trip_keeps_metadata_and_replaces_no_file(self):
        self.export(self.library("mine", FILES, EDITS), list(FILES), counts={"sheet.csv": 3})
        other = self.library("other")
        (other.lib / "script.py").write_text("my own script", encoding="utf-8")
        other.scan()
        name, added, reused, skipped = other.read_zip(str(self.target))
        self.assertEqual((name, added, reused, skipped), ("Ma liste", 5, 0, []))
        self.assertEqual((other.lib / "script.py").read_text(encoding="utf-8"), "my own script")
        self.assertEqual((other.lib / "script (2).py").read_text(encoding="utf-8"), "content of script.py")
        keys = other.lists[name]
        sheet = next(k for k in keys if other.docs[other.number[k]]["title"] == "Résultats")
        doc = other.docs[other.number[sheet]]
        self.assertEqual((doc["tags"], doc["notes"], doc["subjects"]), (["bilan", "été"], "À revoir lundi", ["math"]))
        self.assertIn("primaire_2", doc["levels"])
        self.assertEqual(other.copies[name], {sheet: 3})
        # a second import finds every file already there and keeps my own settings
        other.edits[sheet]["notes"] = "mine"
        (other.root / "modifications.json").write_text(json.dumps(other.edits), encoding="utf-8")
        other.scan()
        count = len(self.snapshot(other))
        self.assertEqual(other.read_zip(str(self.target))[1:], (0, 5, []))
        self.assertEqual(len(self.snapshot(other)), count)
        self.assertEqual(other.docs[other.number[sheet]]["notes"], "mine")

    def test_notes_are_shared_only_when_accepted(self):
        window = self.library("mine", FILES, EDITS)
        self.asked.return_value = QMessageBox.No
        self.export(window, ["sheet.csv"])
        self.assertNotIn("notes", self.contents()[1]["documents"][0])
        self.target.unlink()
        self.asked.return_value = QMessageBox.Cancel
        self.export(window, ["sheet.csv"])
        self.assertFalse(self.target.exists())

    def test_old_format_still_imports(self):
        source = self.library("mine", ("lesson.pdf",))
        with zipfile.ZipFile(self.target, "w") as archive:
            archive.writestr("liste.json", json.dumps({"format": "bureau-liste", "version": 1, "name": "Ancienne", "documents": [
                {"file": "group/old.pdf", "title": "Vieux titre", "niveaux": ["primaire_1"], "matieres": ["math"],
                 "tags": ["dys"], "corrige_pages": [1], "copies": 2}]}))
            archive.write(source.lib / "lesson.pdf", "pdf/group/old.pdf")
        other = self.library("other")
        self.assertEqual(other.read_zip(str(self.target)), ("Ancienne", 1, 0, []))
        key = other.lists["Ancienne"][0]
        doc = other.docs[other.number[key]]
        self.assertEqual((doc["path"].name, doc["title"], doc["tags"], doc["notes"], doc["corrige_pages"]),
                         ("old.pdf", "Vieux titre", ["dys"], "", {1}))
        self.assertEqual(other.copies["Ancienne"], {key: 2})

    def test_missing_files_are_named_and_the_rest_is_exported(self):
        window = self.library("mine", FILES)
        (window.lib / "photo.png").unlink()  # gone since the last scan
        self.export(window, ["lesson.pdf", "photo.png"])
        self.assertEqual(self.contents()[0], ["liste.json", "pdf/lesson.pdf"])
        self.assertIn("photo.png : introuvable", self.message())
        # nothing left to include: the ZIP already there is kept
        before = self.target.read_bytes()
        self.export(window, ["photo.png"])
        self.assertEqual(self.target.read_bytes(), before)
        self.assertIn("Aucun ZIP créé", self.message())
        self.assertEqual(list(self.base.glob("*.tmp")), [])

    def test_import_names_entries_missing_from_the_zip_or_unsupported(self):
        with zipfile.ZipFile(self.target, "w") as archive:
            archive.writestr("liste.json", json.dumps({"format": "bureau-liste", "version": 1, "name": "x", "documents": [
                {"file": "absent.csv"}, {"file": "setup.exe"}, {"file": "../../out.txt"}, {"file": "here.txt"}]}))
            archive.writestr("files/here.txt", "here")
            archive.writestr("files/setup.exe", "no")
        other = self.library("other")
        _, added, _, skipped = other.read_zip(str(self.target))
        self.assertEqual(added, 1)
        self.assertEqual([x.split(" : ")[0] for x in skipped], ["absent.csv", "setup.exe", "../../out.txt"])
        self.assertEqual([p.name for p in other.lib.rglob("*") if p.is_file()], ["here.txt"])
        self.assertFalse((self.base / "out.txt").exists())

    def test_overwrite_needs_confirmation(self):
        window = self.library("mine", FILES)
        self.target.write_bytes(b"keep me")
        stray = self.base / "list.zip.tmp"
        stray.write_bytes(b"not ours")
        self.asked.return_value = QMessageBox.No
        self.export(window, ["lesson.pdf"])
        self.assertEqual(self.target.read_bytes(), b"keep me")
        self.asked.return_value = QMessageBox.Yes
        window.write_zip(str(self.base / "list"), "x", ["lesson.pdf"], {}, window)  # .zip is added, then asked about
        self.assertIn("existe déjà", self.asked.call_args[0][2])
        self.assertTrue(zipfile.is_zipfile(self.target))
        self.assertEqual(stray.read_bytes(), b"not ours")

    def test_cancelling_the_progress_keeps_the_old_zip(self):
        window = self.library("mine", FILES)
        self.target.write_bytes(b"keep me")
        self.patch(app, "progress").return_value.wasCanceled.side_effect = [False, True]
        self.export(window, ["lesson.pdf", "photo.png"])
        self.assertEqual(self.target.read_bytes(), b"keep me")
        self.assertEqual(list(self.base.glob("*.tmp")), [])

    def test_an_exported_original_is_never_the_target(self):
        window = self.library("mine", FILES)
        with zipfile.ZipFile(window.lib / "old.zip", "w") as archive:
            archive.writestr("a.txt", "a")
        window.scan()
        original = (window.lib / "old.zip").read_bytes()
        window.write_zip(str(window.lib / "old.zip"), "x", ["old.zip"], {}, window)
        self.warned.assert_called_once()
        self.asked.assert_not_called()
        self.assertEqual((window.lib / "old.zip").read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
