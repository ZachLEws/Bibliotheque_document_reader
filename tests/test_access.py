# Path from repository root: tests/test_access.py
import ast
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit, QPushButton

from bureau import access, app, editor, i18n, modes, workspaces
from bureau.config import build_stylesheet, contrast, scheme
from bureau.constants import BUILTIN, HEADER
from bureau.i18n_en import EN
from dispose import dispose

ROOT = Path(__file__).resolve().parent.parent
FIELD = re.compile(r"(?<!\{)\{\d[^{}]*\}")


def translated_literals():
    """(file, line, text) of every tr("...") in the application."""
    for path in sorted((ROOT / "bureau").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args
                    and isinstance(node.args[0], ast.Constant)):
                yield path.name, node.lineno, node.args[0].value


class CatalogTests(unittest.TestCase):
    def test_every_text_has_its_english(self):
        self.assertEqual([x for x in translated_literals() if x[2] not in EN], [])

    def test_both_languages_take_the_same_values(self):
        for french, english in EN.items():
            fields = [sorted(FIELD.findall(x)) for x in (french, english)]
            if "%Y" not in french:  # a date is written in the order of its language
                self.assertEqual(*fields, french)
            self.assertEqual(french.count("\n"), english.count("\n"), french)
            self.assertTrue(english.strip(), french)
            for edge in (str.lstrip, str.rstrip):  # texts joined to others keep their spaces
                self.assertEqual(len(french) - len(edge(french, " ")), len(english) - len(edge(english, " ")), french)

    def test_french_is_unchanged_and_english_is_looked_up(self):
        with mock.patch.dict(os.environ, {i18n.ENV: "fr"}):
            self.assertEqual((i18n.tr("Fermer"), i18n.school_year(1), i18n.decimal("1.5")), ("Fermer", "1re année", "1,5"))
        with mock.patch.dict(os.environ, {i18n.ENV: "en"}):
            self.assertEqual((i18n.tr("Fermer"), i18n.school_year(1), i18n.decimal("1.5")), ("Close", "Year 1", "1.5"))
            self.assertEqual(i18n.tr("un texte inconnu"), "un texte inconnu")

    def test_resume_and_restore_are_two_words(self):
        with mock.patch.dict(os.environ, {i18n.ENV: "en"}):
            self.assertEqual((i18n.tr("Reprendre"), i18n.tr("Récupérer")), ("Resume", "Restore"))

    def test_the_group_filter_is_translated(self):
        QApplication.instance() or QApplication([])
        with mock.patch.dict(os.environ, {i18n.ENV: "en"}):
            choice = QComboBox()
            workspaces.fill_year_filter(choice)
        self.assertEqual(choice.itemText(0), "All groups")

    def test_the_saved_language_comes_before_the_computer(self):
        with mock.patch.dict(os.environ), mock.patch.object(i18n, "saved_choice", return_value="en"):
            os.environ.pop(i18n.ENV, None)
            i18n.choose()
            self.assertEqual(i18n.language(), "en")

    def test_the_application_starts_in_english(self):
        """Labels built at import follow the language, and stored values do not."""
        code = ("from bureau import app, constants, programmer, workspaces\n"
                "print(constants.BUTTONS['settings'], constants.ACTIONS['search'][0], list(constants.BUILTIN),"
                " programmer.MARKS == ['Actif', 'En pause', 'Terminé'], workspaces.PRESETS['etudes'][0] == 'Études / Recherche')")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, encoding="utf-8",
                              env={**os.environ, i18n.ENV: "en", "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(done.stdout.strip(), "Settings Search ['Clair', 'Sombre'] True True", done.stderr)


class KeyboardTests(Settings):
    def setUp(self):
        super().setUp()
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        modes.CURRENT.update(mode="advanced", features=list(modes.FEATURES))
        self.root = self.base / "root"
        touch(self.root / "bibliothèque" / "primaire_1" / "fractions.txt", "cucumber")
        touch(self.root / "index.json", "{}")
        workspaces.save_spaces(["enseignant"], {})
        self.window = app.Library(self.root)
        self.addCleanup(dispose, self.window)
        self.window.show()
        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)

    def header(self):
        model = self.window.view.model()
        return next(model.index(row, 0) for row in range(model.rowCount())
                    if model.index(row, 0).data(HEADER) == "primaire_1")

    def chain(self):
        widget, found = self.window.search, []
        for _ in range(200):
            widget = widget.nextInFocusChain()
            if widget is self.window.search:
                break
            if widget.isVisibleTo(self.window) and widget.focusPolicy() & Qt.TabFocus:
                found.append(widget)
        return found

    def test_tab_follows_the_screen(self):
        chain = self.chain()
        order = [self.window.students, self.window.help_button, self.window.sort, self.window.view,
                 self.window.controls["settings"]]
        self.assertEqual([chain.index(w) for w in order], sorted(chain.index(w) for w in order))

    def test_a_group_opens_with_the_keyboard_and_keeps_the_place(self):
        view = self.window.view
        view.setFocus()
        view.setCurrentIndex(self.header())
        for key, opened in ((Qt.Key_Space, True), (Qt.Key_Return, False)):
            QTest.keyClick(view, key)
            self.assertEqual("primaire_1" in self.window.active, opened)
            self.assertEqual(view.currentIndex().data(HEADER), "primaire_1")

    def test_entries_and_controls_have_names(self):
        self.window.toggle("primaire_1")
        model = self.window.view.model()
        spoken = [model.index(row, 0).data(Qt.AccessibleTextRole) for row in range(model.rowCount())]
        self.assertTrue(all(spoken), spoken)
        self.assertTrue(any("groupe ouvert" in x for x in spoken), spoken)
        self.assertTrue(any(x.startswith("fractions, TXT") for x in spoken), spoken)
        window = self.window
        for widget in (window.search, window.view, window.sort, window.space, window.user, window.slider):
            self.assertTrue(widget.accessibleName(), widget)

    def test_the_number_of_results_is_said_once(self):
        with mock.patch.object(app, "announce") as said:
            self.window.search.setText("fractions")
            self.window.refresh()
            self.window.refresh()
        self.assertEqual([call.args[1] for call in said.call_args_list], ["1 résultat(s)"])

    def test_settings_offer_both_languages_and_name_their_fields(self):
        found = {}

        def look(dialog):
            access.prepare(dialog)
            choice = dialog.findChild(QComboBox, "language")
            found["languages"] = [choice.itemData(n) for n in range(choice.count())]
            found["unnamed"] = [w for w in dialog.findChildren(QLineEdit)
                                if not (w.accessibleName() or w.placeholderText())
                                and w.parent().metaObject().className() not in ("QSpinBox", "QKeySequenceEdit", "QComboBox")]
            return 0
        with mock.patch.object(QDialog, "exec", look), mock.patch.object(i18n, "saved_choice", return_value=""):
            self.window.open_settings()
        self.assertEqual(found, {"languages": ["", "fr", "en"], "unnamed": []})

    def test_a_focused_button_keeps_space_and_enter(self):
        dialog = QDialog()
        self.addCleanup(dispose, dialog)
        button, ran, clicked = QPushButton("x", dialog), [], []
        button.clicked.connect(lambda: clicked.append(1))
        dialog.show()
        dialog.activateWindow()
        QTest.qWaitForWindowActive(dialog)
        button.setFocus()
        access.unless_button(lambda: ran.append(1))()
        self.assertEqual((ran, clicked), ([], [1]))

    def test_control_tab_leaves_the_editor_and_tab_writes(self):
        dialog = QDialog()
        self.addCleanup(dispose, dialog)
        text = editor.EditArea("a", "python")
        after = QPushButton("x")
        text.setParent(dialog)
        after.setParent(dialog)
        dialog.show()
        dialog.activateWindow()
        QTest.qWaitForWindowActive(dialog)
        text.setFocus()
        QTest.keyClick(text, Qt.Key_Tab)
        self.assertNotEqual(text.raw(), "a")
        written = text.raw()
        QTest.keyClick(text, Qt.Key_Tab, Qt.ControlModifier)
        self.assertEqual(text.raw(), written)
        self.assertIs(QApplication.focusWidget(), after)


class ContrastTests(Settings):
    def test_built_in_themes_read_and_show_the_focus(self):
        for name in BUILTIN:
            colors = scheme(name)
            sheet = build_stylesheet(colors)
            primary = re.search(r"QPushButton#primary \{\{?\s*background-color: \S+;\s*color: (#\w+)", sheet)[1]
            self.assertGreaterEqual(contrast(primary, colors["accent"]), 4.5, name)
            self.assertGreaterEqual(contrast(colors["text"], colors["window"]), 7, name)
            self.assertGreaterEqual(contrast(colors["accent"], colors["window"]), 3, name)  # the focus ring
            self.assertIn("QPushButton:focus", sheet)


if __name__ == "__main__":
    unittest.main()
