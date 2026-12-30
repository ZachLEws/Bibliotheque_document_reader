# Path from repository root: tests/test_exports.py
import csv
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QSettings
from PySide6.QtGui import QPageLayout
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication

from bureau import app, exports, pdfout, printing, route_dialogs, syllabus, trackers, workspaces
from dispose import dispose


def make_pdf(path, pages, prefix="p", **save):
    with pymupdf.open() as pdf:
        for n in range(1, pages + 1):
            pdf.new_page(width=612, height=792).insert_text((72, 300), f"{prefix}{n}")
        pdf.save(path, **save)
    return path


def texts(path):
    with pymupdf.open(path) as pdf:
        return [page.get_text() for page in pdf]


def cells(plan):
    return [[c and c[1] + 1 for c in side] for side in plan]


def folder_for(test):
    temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    test.addCleanup(temp.cleanup)
    return Path(temp.name)


class PageTests(unittest.TestCase):
    def test_page_specifications(self):
        keep = pdfout.parse_pages("1-3, 5; 8-")
        self.assertEqual([n for n in range(1, 11) if keep(n)], [1, 2, 3, 5, 8, 9, 10])
        self.assertEqual([n for n in range(1, 6) if pdfout.parse_pages("-2")(n)], [1, 2])
        self.assertTrue(pdfout.parse_pages("  ")(99))
        for bad in ("0", "3-1", "a", "1 2", "-", "1--2"):
            with self.assertRaises(ValueError, msg=bad):
                pdfout.parse_pages(bad)

    def test_numbers_restart_at_each_copy_even_without_the_first_page(self):
        pages = [("a", 1), ("a", 2), ("a", 1), ("a", 2), ("b", 0)]
        self.assertEqual([p[2:] for p in pdfout.number_pages(pages)], [(1, 2), (2, 2), (1, 2), (2, 2), (1, 1)])
        self.assertEqual(cells(printing.impose(pages[:4], "book")), [[None, 2], [3, None], [None, 2], [3, None]])

    def test_existing_layouts_are_unchanged(self):
        pages = [("a", n) for n in range(5)]
        self.assertEqual(cells(printing.impose(pages, "one")), [[1], [2], [3], [4], [5]])
        self.assertEqual(cells(printing.impose(pages, "two")), [[1, 2], [3, 4], [5, None]])
        self.assertEqual(cells(printing.impose(pages, "book")), [[None, 1], [2, None], [None, 3], [4, 5]])

    def test_zine_brochure_and_contact_sheet(self):
        eight = [("a", n) for n in range(8)]
        self.assertEqual(cells(printing.impose(eight, "zine")), [[5, 4, 3, 2, 6, 7, 8, 1]])
        self.assertEqual(len(printing.impose(eight + eight, "zine")), 2)  # copies stay apart
        self.assertEqual(cells(printing.impose(eight[:6], "trifold")), [[2, 6, 1], [3, 4, 5]])
        sides = printing.impose([("a", n) for n in range(17)] * 3, "contact")
        self.assertEqual([len(side) for side in sides], [16, 16])
        self.assertEqual(sum(c is not None for side in sides for c in side), 17)


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.folder = folder_for(self)
        self.a = make_pdf(self.folder / "a.pdf", 4, "a")
        self.b = make_pdf(self.folder / "b.pdf", 3, "b")
        self.out = self.folder / "out.pdf"

    def test_filters_annexes_and_pages_without_touching_the_sources(self):
        before = self.a.read_bytes()
        items, corrected = [(self.a, "A"), (self.b, "B")], {str(self.a): {2}}
        pdfout.merge(items, self.out, corrected, content="exercises", pages="1-3")
        self.assertEqual([t.strip() for t in texts(self.out)], ["a1", "a3", "b1", "b2", "b3"])
        done, problems = pdfout.merge(items, self.out, corrected, content="answers")
        self.assertEqual([t.strip() for t in texts(self.out)], ["a2"])
        self.assertEqual((done, problems), (["A"], [("B", "aucune page retenue")]))
        self.assertEqual(self.a.read_bytes(), before)

    def test_cover_contents_and_stamps(self):
        stamps = {"label": "Groupe 3 – élèves", "date": True, "numbers": True, "status": "draft"}
        pdfout.merge([(self.a, "Fractions"), (self.b, "Géométrie")], self.out, cover=("Cahier", "Automne"),
                     toc=True, stamps=stamps)
        pages = texts(self.out)
        self.assertEqual(len(pages), 9)  # cover, contents, 4 + 3 pages
        self.assertIn("Cahier", pages[0])
        self.assertNotIn("BROUILLON", pages[0])
        for text in ("Table des matières", "Fractions", "Géométrie", "3", "7"):
            self.assertIn(text, pages[1])
        for text in ("a1", "Groupe 3 – élèves", "BROUILLON", "Page 3 / 9", pdfout.long_date(date.today())):
            self.assertIn(text, pages[2])
        with pymupdf.open(self.out) as pdf:
            self.assertEqual(pdf.get_toc(), [[1, "Fractions", 3], [1, "Géométrie", 7]])
            self.assertEqual([link["page"] for link in pdf[1].get_links()], [2, 6])

    def test_long_contents_takes_more_pages_and_still_points_right(self):
        pdfout.merge([(self.a, f"Doc {n}") for n in range(30)], self.out, toc=True)
        with pymupdf.open(self.out) as pdf:
            self.assertEqual(len(pdf), 2 + 120)
            self.assertEqual(pdf.get_toc()[0][2], 3)
            self.assertIn("Doc 29", pdf[1].get_text())

    def test_stamp_stays_in_the_visible_margin_of_a_rotated_page(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=612, height=792)
            page.set_rotation(90)
            pdfout.stamp(page, {"label": "TÊTE", "numbers": True}, 1, 1)
            for word in page.get_text("words"):
                seen = pymupdf.Rect(word[:4]) * page.rotation_matrix
                self.assertTrue(page.rect.contains(seen), word[4])
                if word[4] == "TÊTE":
                    self.assertLess(seen.y1, 40)
                    self.assertGreater(seen.width, seen.height)  # reads horizontally

    def test_unsupported_sources_are_named(self):
        broken = self.folder / "broken.pdf"
        broken.write_text("not a PDF", encoding="utf-8")
        locked = make_pdf(self.folder / "locked.pdf", 1, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                          user_pw="secret", owner_pw="owner")
        done, problems = pdfout.merge([(broken, "Cassé"), (locked, "Secret"), (self.a, "A")], self.out)
        self.assertEqual(done, ["A"])
        self.assertEqual(problems, [("Cassé", "PDF illisible"), ("Secret", "protégé par mot de passe")])
        self.assertEqual([syllabus.page_count(p) for p in (self.a, broken, locked, self.folder / "x.docx")],
                         [4, "illisible", "protégé", "n/d"])

    def test_nothing_to_export_leaves_the_target_alone(self):
        self.out.write_text("keep", encoding="utf-8")
        with self.assertRaises(ValueError):
            pdfout.merge([(self.a, "A")], self.out, pages="9")
        self.assertEqual(self.out.read_text(encoding="utf-8"), "keep")
        self.assertIsNone(pdfout.merge([(self.a, "A")], self.out, step=lambda n: False))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["a.pdf", "b.pdf", "out.pdf"])

    def test_inputs_and_library_files_are_protected(self):
        library = self.folder / "lib"
        (library / "sub").mkdir(parents=True)
        inside = make_pdf(library / "sub" / "inside.pdf", 1)
        problem = lambda target, home=False: pdfout.target_problem(target, [self.a, inside], library, home)
        for target in (self.a, self.folder / "sub" / ".." / "a.pdf", inside, library / "new.pdf"):
            self.assertTrue(problem(target), target)
        if os.name == "nt":
            self.assertTrue(problem(self.folder / "A.PDF"))
        unlisted = library / "sub" / "notes.csv"
        unlisted.write_text("x", encoding="utf-8")
        self.assertTrue(problem(unlisted))
        self.assertIsNone(problem(unlisted, home=True))  # the whole user folder is the library there
        self.assertIsNone(problem(self.folder / "new.pdf"))


class SyllabusTests(unittest.TestCase):
    columns = [("title", "Titre"), ("categories", "Catégories"), ("pages", "Pages"), ("notes", "Notes")]
    rows = [{"title": "=SOMME(A1)", "categories": ["Primaire, 1re année", "Autres"], "pages": 3,
             "notes": "a | b\n<script>alert(1)</script>"}]

    def setUp(self):
        self.folder = folder_for(self)

    def written(self, name, encoding="utf-8"):
        syllabus.write(self.folder / name, "Semaine <1>", self.columns, self.rows)
        return (self.folder / name).read_bytes().decode(encoding)

    def test_csv(self):
        self.assertTrue((self.written("s.csv") and (self.folder / "s.csv").read_bytes().startswith(b"\xef\xbb\xbf")))
        table = list(csv.reader(io.StringIO(self.written("s.csv", "utf-8-sig"), newline=""), delimiter=";"))
        self.assertEqual(table[0], ["Titre", "Catégories", "Pages", "Notes"])
        self.assertEqual(table[1], ["'=SOMME(A1)", "Primaire, 1re année, Autres", "3", self.rows[0]["notes"]])

    def test_markdown_and_html_escape_what_documents_contain(self):
        markdown = self.written("s.md")
        self.assertEqual(markdown.splitlines()[0], "# Semaine &lt;1>")
        self.assertEqual(markdown.splitlines()[3], "| --- | --- | --- | --- |")
        self.assertIn(r"a \| b<br>&lt;script>", markdown)
        self.assertEqual(len(markdown.splitlines()), 5)  # one line per document
        page = self.written("s.html")
        self.assertIn("<!DOCTYPE html>", page)
        self.assertIn("<h1>Semaine &lt;1&gt;</h1>", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("http", page)  # standalone

    def test_unknown_extension_writes_nothing(self):
        with self.assertRaises(ValueError):
            syllabus.write(self.folder / "s.txt", "x", self.columns, self.rows)
        self.assertEqual(list(self.folder.iterdir()), [])


class LibraryExportTests(unittest.TestCase):
    """The real window: printing to a PDF file, and syllabi of a list, a view and a week."""
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.root, lib = cls.folder / "root", cls.folder / "root" / "bibliothèque"
        lib.mkdir(parents=True)
        (cls.root / "index.json").write_text("{}", encoding="utf-8")
        (cls.root / "modifications.json").write_text(json.dumps(
            {"lesson.pdf": {"tags": ["Consolidation"], "notes": "à revoir", "corrige_pages": [2]}}), encoding="utf-8")
        make_pdf(lib / "lesson.pdf", 8)
        (lib / "script.py").write_text("x", encoding="utf-8")

        def store(name):
            return QSettings(str(cls.folder / f"{name}.ini"), QSettings.IniFormat)
        for target, name, value in ((workspaces, "store_for", lambda *_: store("bureau")),
                                    (workspaces, "registry", lambda: store("workspaces")),
                                    (app, "cache_path", lambda root: cls.folder / "cache"),
                                    (route_dialogs, "store", lambda: store("apps"))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        cls.window = app.Library(cls.root)
        cls.addClassCleanup(dispose, cls.window)
        cls.lesson = lib / "lesson.pdf"

    def printed(self, mode, stamps=None, pages=""):
        """Print to a PDF file; the orientation of each sheet side."""
        preview = printing.Preview(None, [self.lesson], {str(self.lesson): {2}})
        self.addCleanup(preview.deleteLater)
        preview.mode.setCurrentIndex(preview.mode.findData(mode))
        preview.page_spec.setText(pages)
        preview.stamps = stamps or preview.stamps
        preview.show_sheet()
        self.assertNotIn("impossible", preview.count.text())
        target = self.folder / f"{mode}.pdf"
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(str(target))
        printer.setResolution(150)
        self.assertTrue(preview.send(printer))
        with pymupdf.open(target) as pdf:
            return ["L" if page.rect.width > page.rect.height else "P" for page in pdf]

    def test_every_layout_prints(self):
        stamps = {"label": "Groupe 3", "date": True, "numbers": True, "status": "corrected"}
        self.assertEqual(self.printed("one", stamps), ["P"] * 8)
        self.assertEqual(self.printed("two", stamps), ["L"] * 4)
        self.assertEqual(self.printed("book"), ["L"] * 4)
        self.assertEqual(self.printed("trifold"), ["L"] * 4)
        self.assertEqual(self.printed("zine", stamps), ["L"])
        self.assertEqual(self.printed("contact"), ["P"])
        self.assertEqual(self.printed("one", pages="2-3"), ["P"] * 2)

    def test_preview_filters_and_never_prints_over_a_source(self):
        preview = printing.Preview(None, [self.lesson], {str(self.lesson): {2}})
        self.addCleanup(preview.deleteLater)
        preview.content.setCurrentIndex(preview.content.findData("exercises"))
        preview.page_spec.setText("1-4")
        self.assertEqual([p[1:] for p in preview.selected_pages()], [(0, 1, 3), (2, 2, 3), (3, 3, 3)])
        preview.page_spec.setText("4-1")
        self.assertEqual(preview.selected_pages(), [])
        self.assertIn("non valides", preview.count.text())
        preview.page_spec.setText("")
        before = self.lesson.read_bytes()
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(str(self.lesson))
        with mock.patch.object(printing.QMessageBox, "warning") as told:
            self.assertFalse(preview.send(printer))
        told.assert_called_once()
        self.assertEqual(self.lesson.read_bytes(), before)

    def test_stamp_choices_are_remembered_except_the_mark(self):
        self.addCleanup(lambda: workspaces.store_for().remove("stamps"))
        with mock.patch.object(printing.QDialog, "exec", return_value=printing.QDialog.Accepted):
            printing.ask_stamps(None, {"label": "5e B", "date": False, "numbers": True, "status": "draft"})
        self.assertEqual(printing.load_stamps(), {"label": "5e B", "date": False, "numbers": True, "status": ""})

    def export(self, run, name="out.csv"):
        target = self.folder / name
        with mock.patch.object(exports.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            run()
        return list(csv.DictReader(io.StringIO(target.read_text(encoding="utf-8-sig")), delimiter=";"))

    def test_syllabus_of_a_list_names_what_it_cannot_count(self):
        self.window.lists["Semaine"] = ["lesson.pdf", "script.py", "gone.pdf"]
        self.window.copies["Semaine"] = {"lesson.pdf": 24}
        rows = self.export(lambda: exports.export_syllabus(
            self.window, self.window, "Semaine", self.window.list_entries("Semaine")))
        self.assertEqual([r["Pages"] for r in rows], ["8", "n/d", "introuvable"])
        self.assertEqual((rows[0]["Titre"], rows[0]["Copies"], rows[0]["Étiquettes"], rows[0]["Notes"]),
                         ("lesson", "24", "Consolidation", "à revoir"))
        self.assertIn("gone.pdf", rows[2]["Titre"])

    def test_syllabus_of_a_saved_view(self):
        self.window.views["Cherche"] = {"query": "lesson", "years": [], "cycles": [], "subjects": [],
                                        "marks": [], "status": []}
        self.addCleanup(self.window.clear)
        rows = self.export(lambda: self.window.filters.export_view("Cherche"))
        self.assertEqual([r["Titre"] for r in rows], ["lesson"])

    def test_syllabus_of_a_planner_week(self):
        planner = app.Planner(self.window)
        self.addCleanup(planner.deleteLater)
        monday = planner.monday.isoformat()
        self.window.planner[monday] = {"0": ["lesson.pdf", "script.py"]}
        self.window.agenda[monday] = {"notes": {"0": "Atelier", "2": "Congé"}, "times": {"0": {"lesson.pdf": "08:30"}}}
        planner.hide_times.setChecked(False)
        rows = self.export(planner.export_week)
        self.assertEqual([(r["Jour"].split()[0], r["Heure"], r["Titre"], r["Note du jour"]) for r in rows],
                         [("Lundi", "08:30", "lesson", "Atelier"), ("Lundi", "", "script", ""),
                          ("Mercredi", "", "", "Congé")])

    def test_list_merges_into_one_pdf_with_contents(self):
        self.window.lists["Cahier"] = ["lesson.pdf", "script.py"]
        target = self.folder / "cahier.pdf"
        options = {"content": "exercises", "pages": "", "toc": True, "cover": ("Cahier", ""), "stamps": None}
        with mock.patch.object(exports, "ask_pdf_options", return_value=options), \
                mock.patch.object(printing.QMessageBox, "information") as told, \
                mock.patch.object(exports.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.window.export_list_pdf("Cahier")
        self.assertIn("script.py", told.call_args[0][2])
        self.assertEqual(len(texts(target)), 9)  # cover, contents, 8 pages less the annex

    def test_pdf_options_default_to_a_plain_export(self):
        with mock.patch.object(exports.QDialog, "exec", return_value=exports.QDialog.Accepted):
            options = exports.ask_pdf_options(None, "Documents")
        self.assertEqual((options["content"], options["pages"], options["toc"], options["cover"]),
                         ("all", "", False, None))
        self.assertFalse(pdfout.stamped(options["stamps"]))

    def test_tracked_documents_still_merge_into_one_pdf(self):
        self.window.tracked.put("lesson.pdf", {"kind": "Facture"})
        self.addCleanup(self.window.tracked.path.unlink)
        target = self.folder / "dossier.pdf"

        def press_export(dialog):
            next(b for b in dialog.findChildren(trackers.QPushButton) if b.text().startswith("Exporter")).click()
            return 0
        with mock.patch.object(trackers.QDialog, "exec", press_export), \
                mock.patch.object(trackers.QMessageBox, "information"), \
                mock.patch.object(trackers.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            trackers.overview(self.window)
        self.assertEqual(len(texts(target)), 8)

    def test_export_refuses_a_document_as_its_target(self):
        before = self.lesson.read_bytes()
        with mock.patch.object(exports.QFileDialog, "getSaveFileName", return_value=(str(self.lesson), "")), \
                mock.patch.object(exports.QMessageBox, "warning") as told:
            exports.export_syllabus(self.window, self.window, "x", [{"key": "lesson.pdf"}])
        told.assert_called_once()
        self.assertEqual(self.lesson.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
