# Path from repository root: tests/test_support.py
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QTreeWidget, QWidget

from bureau import actions, app, cards, filetypes, guide, printing, quickview, support, workspaces
from bureau.indexing import OCR_READY, searchable
from bureau.config import CFG

FORMATS = {"b.pdf", "b.docx", "b.doc", "b.xlsx", "b.csv", "b.pptx", "b.py", "b.md", "b.png", "b.zip", "b.mp4"}


def matrix(**changes):
    values = dict(home=True, programmer=False, ocr_ready=True, ocr_on=True, office=True, office_missing="",
                  image_formats={"png", "jpg"}, pdf_external=False, pdf_tools=False)
    return {r["extension"]: r for r in support.rows(**{**values, **changes}) if r["extension"]}


class MatrixTests(unittest.TestCase):
    def test_every_supported_extension_has_a_row(self):
        self.assertEqual(set(matrix()), set(filetypes.EXTENSIONS))

    def test_representative_formats(self):
        rows = matrix()
        expected = {
            ".pdf": ("numérisés compris", "Pages", "Non", "Visionneuse", "Oui"),
            ".docx": ("Contenu", "Texte seul", "gras", "Application", "LibreOffice"),
            ".doc": ("Nom seulement", "Non", "ancien format", "Application", "LibreOffice"),
            ".rtf": ("Contenu", "Texte seul", "gras", "Application", "LibreOffice"),
            ".xlsx": ("Valeurs des cellules", "Valeurs des cellules", "tableau", "Application", "LibreOffice"),
            ".csv": ("Contenu", "Tableau", "tableau", "Application", "LibreOffice"),
            ".tsv": ("Contenu", "Tableau", "tableau", "Application", "LibreOffice"),
            ".py": ("Contenu", "Texte", "Texte brut", "jamais exécuté", "Non"),
            ".png": ("Texte visible", "Image", "Non", "Application", "une page"),
            ".heic": ("Nom seulement", "illisible", "Non", "Application", "Non"),
            ".mp4": ("Nom seulement", "Non", "Non", "Application", "Non"),
        }
        for extension, parts in expected.items():
            for key, part in zip(("search", "preview", "edit", "open", "output"), parts):
                self.assertIn(part, rows[extension][key], (extension, key))

    def test_missing_dependencies_are_never_claimed(self):
        rows = matrix(ocr_ready=False, office=False, office_missing="LibreOffice requis")
        self.assertIn("sauf les PDF numérisés (Tesseract indisponible)", rows[".pdf"]["search"])
        for extension in (".doc", ".docx", ".odp", ".xls", ".csv"):
            self.assertEqual(rows[extension]["output"], "Non : LibreOffice requis")
        self.assertEqual(rows[".pdf"]["output"], "Oui")  # needs no tool
        self.assertIn("OCR désactivé", matrix(ocr_on=False)[".pdf"]["search"])
        self.assertIn("Tesseract indisponible", rows[".png"]["search"])
        self.assertIn("OCR désactivé", matrix(ocr_on=False)[".png"]["search"])
        self.assertIn("illisible", matrix(image_formats=set())[".png"]["preview"])

    def test_content_search_follows_the_workspace(self):
        self.assertIn("contenu dans les espaces", matrix(home=False)[".docx"]["search"])
        self.assertIn("Contenu (", matrix(home=False, programmer=True)[".docx"]["search"])
        self.assertIn("Contenu", matrix(home=False)[".pdf"]["search"])

    def test_the_table_agrees_with_what_the_application_does(self):
        rows = matrix()
        for extension, kind in filetypes.EXTENSIONS.items():
            path, row = Path("x" + extension), rows[extension]
            editable = bool(actions.editable_files({"kind": kind, "path": path}))
            self.assertEqual(not row["edit"].startswith("Non"), editable, extension)
            if printing.print_route(extension) is None:
                self.assertEqual(row["output"], "Non", extension)
            if quickview.preview_kind(path, kind) is None:
                self.assertEqual(row["preview"], "Non", extension)
            if not searchable(path, kind, True, False):
                self.assertTrue(row["search"].startswith("Nom seulement"), extension)

    def test_search(self):
        rows = matrix(office=False, office_missing="LibreOffice requis").values()
        found = lambda query: {r["extension"] for r in rows if support.matches(r, query)}
        self.assertEqual(found(".doc"), {".doc"})
        self.assertIn(".png", found("image"))
        self.assertIn(".docx", found("libreoffice document"))
        self.assertIn(".pdf", found("numerises"))  # accents are not needed
        self.assertEqual(found("zzzz"), set())


class SupportCenterTests(Settings):
    def setUp(self):
        super().setUp()
        self.patch(guide, "tesseract_status", return_value="Tesseract introuvable.")
        self.patch(cards, "find_office", return_value=None)

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def shown(self, dialog):
        tree = dialog.findChild(QTreeWidget)
        return [tree.topLevelItem(n) for n in range(tree.topLevelItemCount()) if not tree.topLevelItem(n).isHidden()]

    def test_view_searches_and_installs_nothing(self):
        run, popen = self.patch(subprocess, "run"), self.patch(subprocess, "Popen")
        dialog = guide.dialog()
        self.addCleanup(dialog.deleteLater)
        self.assertGreater(len(self.shown(dialog)), len(filetypes.EXTENSIONS))
        dialog.findChild(QLineEdit).setText(".docx")
        row, = self.shown(dialog)
        self.assertEqual(row.text(5), "Non : LibreOffice requis")
        dialog.findChild(QTreeWidget).setCurrentItem(row)
        labels = lambda: " ".join(x.text() for x in dialog.findChildren(QLabel))
        self.assertIn("Imprimer / PDF : Non : LibreOffice requis", labels())
        dialog.findChild(QLineEdit).setText("zzzz")
        self.assertIn("Aucun format ne correspond", labels())
        run.assert_not_called()
        popen.assert_not_called()

    def test_libreoffice_installed_since_startup_needs_a_restart(self):
        cards.find_office.return_value = "soffice"
        window = QWidget()
        window.office = None
        self.addCleanup(window.deleteLater)
        self.assertEqual(guide.office_state(window), (False, "redémarre Bibliothèque pour utiliser LibreOffice"))
        tool = guide.optional_tools(window)[1]
        self.assertFalse(tool["ready"])
        self.assertIn("redémarre", guide.html(window))
        window.office = "soffice"
        self.assertEqual(guide.office_state(window), (True, ""))

    def test_opened_from_settings_it_describes_the_library_window(self):
        root = self.base / "root"
        (root / "bibliothèque").mkdir(parents=True)
        touch(root / "index.json", "{}")
        window = app.Library(root)
        from dispose import dispose
        self.addCleanup(dispose, window)
        child = QDialog(window)
        self.assertIs(guide.owner(child), window)
        dialog = guide.dialog(child)
        dialog.findChild(QLineEdit).setText(".md")
        row, = self.shown(dialog)
        self.assertIn("Nom seulement", row.text(1))  # the teacher workspace looks inside PDFs only


if __name__ == "__main__":
    unittest.main()
