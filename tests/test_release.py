# Path from repository root: tests/test_release.py
"""Upgrade with existing data, privacy of problem reports, and the package checks."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QDialogButtonBox, QPlainTextEdit, QPushButton

from bureau import app, feedback, modes, tutorial, workspaces
from dispose import dispose

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_package  # noqa: E402


class UpgradeTests(Settings):
    def test_data_of_an_earlier_version_is_kept(self):
        self.addCleanup(modes.CURRENT.update, dict(modes.CURRENT))
        root = self.base / "root"
        document = root / "bibliothèque" / "primaire_1" / "avoir.txt"
        touch(document, "texte")
        files = {"index.json": {"x": {"fichiers": ["avoir.txt"], "niveaux": ["primaire_1"], "matieres": ["français"]}},
                 "modifications.json": {"primaire_1/avoir.txt": {"tags": ["garde"], "notes": "à moi"}}}
        for name, value in files.items():
            touch(root / name, json.dumps(value, ensure_ascii=False))
        before = {p: p.read_bytes() for p in (document, *(root / name for name in files))}
        # the settings an earlier version left: no workspaces, modes or tutorial record
        old = workspaces.store_for("enseignant")
        old.setValue("favs", json.dumps(["primaire_1/avoir.txt"]))
        old.setValue("lists", json.dumps({"Lundi": ["primaire_1/avoir.txt"]}))
        old.setValue("size", 200)
        old.sync()

        self.assertFalse(modes.needs_onboarding())  # no welcome window for someone already set up
        with mock.patch.object(workspaces, "manage", return_value=False):
            workspaces.first_launch()
        app.load_settings(old)
        window = app.Library(root)
        self.addCleanup(dispose, window)
        self.assertFalse(tutorial.pending())
        self.assertEqual(window.favs, {"primaire_1/avoir.txt"})
        self.assertEqual(window.lists, {"Lundi": ["primaire_1/avoir.txt"]})
        self.assertEqual(app.CFG["size"], 200)
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_a_first_library_never_replaces_an_existing_index(self):
        from bureau import paths
        touch(self.base / "Bibliotheque" / "index.json", '{"mine": {}}')
        with mock.patch.object(paths.QStandardPaths, "writableLocation", return_value=str(self.base)):
            root = paths.create_default_library()
        self.assertEqual((root / "index.json").read_text(encoding="utf-8"), '{"mine": {}}')


class RedactionTests(unittest.TestCase):
    def test_paths_files_addresses_and_names_are_hidden(self):
        secrets = {
            r"Erreur avec C:\Users\Jeanne Roy\Documents\Notes de Léo\bulletin.pdf ici": ("Jeanne", "Léo", "bulletin"),
            '« /Users/jeanne/Mes cours/plan » ne s’ouvre pas': ("jeanne", "Mes cours", "plan »"),
            r"le partage \\serveur\classe\Léo": ("serveur", "Léo"),
            "file:///home/jeanne/a.txt": ("jeanne",),
            "~/Documents/secret": ("secret",),
            r"cours\Léo\note": ("Léo",),
            "écrire à jeanne.roy@ecole.qc.ca svp": ("jeanne", "ecole"),
            "évaluation_Léo.docx est vide": ("Léo",),
            "Zacharie ne voit rien sur PC-ROY": ("Zacharie", "PC-ROY"),
        }
        for text, hidden in secrets.items():
            clean = feedback.redact(text, ["Zacharie", "PC-ROY"])
            for part in hidden:
                self.assertNotIn(part, clean, text)

    def test_ordinary_sentences_are_kept(self):
        for text in ("La recherche et/ou l’aperçu échouent 2 fois sur 3.", "Le .pdf ne s’imprime pas.",
                     "Page 3/4, classes primaire/secondaire."):
            self.assertEqual(feedback.redact(text, []), text)

    def test_an_error_keeps_its_place_but_not_its_message(self):
        self.addCleanup(feedback.ERRORS.clear)
        feedback.ERRORS.clear()
        try:
            feedback.redact(None, [])
        except TypeError as error:
            feedback.record_error(TypeError, ValueError(r"C:\secret\élève.pdf"), error.__traceback__)
        self.assertRegex(feedback.ERRORS[0], r"^TypeError \(feedback\.py:\d+ redact\)$")


class FeedbackDialogTests(Settings):
    def setUp(self):
        super().setUp()
        QApplication.clipboard().setText("avant")
        for target, name in ((feedback.QDesktopServices, "openUrl"), (feedback.QFileDialog, "getSaveFileName")):
            patcher = mock.patch.object(target, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.window = feedback.dialog()
        self.addCleanup(dispose, self.window)
        self.message = self.window.findChild(QPlainTextEdit, "message")
        self.preview = self.window.findChild(QPlainTextEdit, "preview")

    def button(self, name):
        return self.window.findChild(QPushButton, name)

    def test_nothing_is_attached_or_possible_until_asked(self):
        self.assertFalse(self.window.findChild(QCheckBox).isChecked())
        self.assertFalse(any(self.button(n).isEnabled() for n in ("copy", "save", "page")))
        self.message.setPlainText("Un souci")
        self.assertNotIn("Python", self.preview.toPlainText())

    def test_technical_details_are_shown_before_they_are_shared(self):
        workspaces.save_spaces(["perso1"], {"perso1": {"name": "Classe de Léo", "preset": "custom"}})
        self.message.setPlainText(r"Plante avec D:\Léo\a.pdf")
        self.window.findChild(QCheckBox).setChecked(True)
        shown = self.preview.toPlainText()
        self.assertIn("Python", shown)
        for private in ("Léo", "D:\\", str(Path.home()), str(self.base)):
            self.assertNotIn(private, shown)
        self.button("copy").click()
        self.assertEqual(QApplication.clipboard().text(), shown)

    def test_cancelling_shares_and_keeps_nothing(self):
        self.message.setPlainText("Un souci")
        before = sorted(self.base.rglob("*"))
        self.window.findChild(QDialogButtonBox).button(QDialogButtonBox.Close).click()
        self.assertEqual(self.window.result(), QDialog.Rejected)
        self.assertEqual(QApplication.clipboard().text(), "avant")
        self.openUrl.assert_not_called()
        self.getSaveFileName.assert_not_called()
        self.assertEqual(sorted(self.base.rglob("*")), before)

    def test_the_page_address_carries_no_text(self):
        self.message.setPlainText("Un souci très particulier")
        with mock.patch.object(feedback.QMessageBox, "information"):
            self.button("page").click()
        self.assertEqual(self.openUrl.call_args.args[0].toString(), feedback.ISSUES_URL)


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.package = Path(temp.name)
        for name in check_package.required():
            touch(self.package / "_internal" / name)

    def test_a_complete_package_passes(self):
        self.assertEqual(check_package.problems(self.package), [])

    def test_missing_resources_and_private_files_are_reported(self):
        (self.package / "_internal" / "index.json").unlink()
        for name in (".env", "_internal/modifications.json", "_internal/tests/test_core.py", "_internal/IPython/x.py"):
            touch(self.package / name)
        touch(self.package / "_internal" / "note.txt", "-----BEGIN " + "PRIVATE KEY-----")
        found = "\n".join(check_package.problems(self.package))
        for part in ("index.json", ".env", "modifications.json", "test_core.py", "IPython", "note.txt"):
            self.assertIn(part, found)

    def test_a_binary_naming_a_key_header_is_not_a_secret(self):
        (self.package / "QtNetwork").write_bytes(b"\xcf\xfa\0\0-----BEGIN " + b"PRIVATE KEY-----\0")
        self.assertEqual(check_package.problems(self.package), [])

    def test_the_self_test_writes_no_setting(self):
        report = self.package / "report.txt"
        done = subprocess.run([sys.executable, "main.py", "--self-test", str(report)], cwd=ROOT,
                              env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, report.read_text(encoding="utf-8") if report.exists() else done.stderr)


if __name__ == "__main__":
    unittest.main()
