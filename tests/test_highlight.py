# Path from repository root: tests/test_highlight.py
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from bureau import actions, codeview, highlight, modes, quickview, route_dialogs, routes, workspaces
from bureau.indexing import TEXT_LIMIT

NO_PYGMENTS = {"pygments": None, "pygments.lexers": None, "pygments.token": None}


def colored(text, language):
    return {text[start:end]: category for start, end, category in highlight.spans(text, language)}


class LanguageTests(unittest.TestCase):
    def test_extension_then_shebang_then_content(self):
        for name, text, language in (
                ("a.PY", "", "python"), ("a.tsx", "", "tsx"), ("Dockerfile", "", "docker"),
                ("a.py", "#!/bin/sh\n", "python"), ("tool", "#!/usr/bin/env python3\n", "python"),
                ("tool", "#!/usr/bin/env -S node --flag\n", "javascript"), ("run", "#!/bin/bash\n", "shell"),
                ("data", '{"a": 1}', "json"), ("page", "<!DOCTYPE html><p>", "html"), ("feed", "<?xml ?>", "xml"),
                ("notes.txt", "#!/bin/sh\n", "text"), ("unknown", "just words", "text"), ("x", "{oops", "text"),
                ("x", "#!", "text")):
            with self.subTest(name=name, text=text):
                self.assertEqual(highlight.language_of(name, text), language)

    def test_pygments_and_fallback_color_the_same_basics(self):
        text = 'def area(r):\n    # round\n    return "é" + str(3.14)\n'
        for missing in ({}, NO_PYGMENTS):
            with self.subTest(fallback=bool(missing)), mock.patch.dict(sys.modules, missing):
                found = colored(text, "python")
                self.assertEqual(found["def"], "keyword")
                self.assertEqual(found["return"], "control")
                self.assertEqual(found["area"], "function")
                self.assertEqual(found["# round"], "comment")
                self.assertEqual(found["3.14"], "number")
                self.assertIn("string", found.values())

    def test_missing_pygments_never_fails(self):
        with mock.patch.dict(sys.modules, NO_PYGMENTS):
            with self.assertRaises(ImportError):
                highlight._pygments_spans("x", "python")
            for language in highlight.LANGUAGES:
                highlight.spans('<a b="c"> # // /* "x', language)
            self.assertEqual(colored("<a href='x'><!-- c -->", "html")["<!-- c -->"], "comment")
            self.assertEqual(colored('key: "v"  # c', "yaml")["key"], "variable")

    def test_plain_text_has_no_colors(self):
        self.assertEqual(highlight.spans("if True: pass", "text"), [])

    def test_themes_name_the_same_colors(self):
        self.assertEqual(set(highlight.THEMES["dark"]), set(highlight.THEMES["light"]))


class ViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(os.path.realpath(temp.name))
        settings = QSettings(str(self.folder / "registry.ini"), QSettings.IniFormat)
        patcher = mock.patch.object(workspaces, "registry", lambda: settings)
        patcher.start()
        self.addCleanup(patcher.stop)
        mode = dict(modes.CURRENT)
        self.addCleanup(modes.CURRENT.update, mode)
        modes.CURRENT["mode"] = "advanced"

    def press(self, widget, key, modifiers=Qt.NoModifier, text=""):
        """True if the widget keeps the key from the shortcuts of its window."""
        override = QKeyEvent(QEvent.ShortcutOverride, key, modifiers, text)
        override.ignore()
        QApplication.sendEvent(widget, override)
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, key, modifiers, text))
        return override.isAccepted()

    def test_read_only_tabs_and_line_numbers(self):
        view = codeview.CodeView("a\r\n\tb\rc", "python")
        editor = view.editor
        self.assertTrue(editor.isReadOnly())
        self.assertEqual(editor.toPlainText(), "a\n\tb\nc")
        space = codeview.QFontMetricsF(editor.font()).horizontalAdvance(" ")
        self.assertAlmostEqual(editor.tabStopDistance(), 4 * space, places=1)
        self.assertGreater(editor.viewportMargins().left(), 0)
        view.numbers.setChecked(False)
        self.assertEqual(editor.viewportMargins().left(), 0)
        self.assertFalse(codeview.CodeView("x").numbers.isChecked())  # remembered

    def test_simple_mode_starts_without_line_numbers(self):
        modes.CURRENT["mode"] = "simple"
        self.assertFalse(codeview.line_numbers())

    def test_positions_after_an_emoji(self):
        lines = codeview.by_line('"😀" 1\n/*\nx*/', [(0, 3, "string"), (4, 5, "number"), (6, 11, "comment")])
        self.assertEqual(lines[0], [(0, 4, "string"), (5, 1, "number")])
        self.assertEqual((lines[1], lines[2]), ([(0, 2, "comment")], [(0, 2, "comment")]))

    def test_theme_follows_the_application(self):
        before = QApplication.palette()
        self.addCleanup(QApplication.setPalette, before)
        editor = codeview.CodeView("x").editor
        for window, name in (("#101010", "dark"), ("#fafafa", "light")):
            palette = QPalette(before)
            palette.setColor(QPalette.Window, QColor(window))
            QApplication.setPalette(palette)
            QApplication.sendPostedEvents()
            editor.apply_theme()
            self.assertEqual(editor.theme, name)
            self.assertIn(highlight.THEMES[name]["background"], editor.styleSheet())

    def test_find_keeps_its_keys_and_goes_around(self):
        view = codeview.CodeView("one two\none")
        self.assertTrue(self.press(view.editor, Qt.Key_F, Qt.ControlModifier))
        self.assertFalse(view.bar.isHidden())
        view.field.setText("ONE")
        positions = [view.editor.textCursor().selectionStart()]
        for _ in range(2):
            self.assertTrue(self.press(view.field, Qt.Key_Return))
            positions.append(view.editor.textCursor().selectionStart())
        self.assertEqual(positions, [0, 8, 0])
        self.assertEqual(len(view.editor.extraSelections()), 3)  # the line and both matches
        view.field.setText("absent")
        self.assertEqual(view.result.text(), "Aucun résultat")
        self.assertTrue(self.press(view.field, Qt.Key_Escape))
        self.assertTrue(view.bar.isHidden())

    def test_large_file_is_capped_and_offers_the_editor(self):
        path = self.folder / "big.py"
        path.write_text("x = 1\n" * (TEXT_LIMIT // 3), encoding="utf-8")
        opened = []
        widget = quickview.body({"path": path, "kind": "code"}, edit=lambda *a: opened.append(a))
        editor = widget.findChild(codeview.CodeEdit)
        self.assertLessEqual(len(editor.toPlainText()), TEXT_LIMIT)  # CRLF on Windows
        self.assertIn("trop volumineux", " ".join(x.text() for x in widget.findChildren(QLabel)))
        editor.moveCursor(codeview.QTextCursor.End)
        next(b for b in widget.findChildren(QPushButton) if "éditeur" in b.text()).click()
        self.assertEqual(opened, [(path, editor.blockCount())])

    def test_long_text_is_colored_at_the_start_only(self):
        with mock.patch.object(codeview, "COLORED", 11):
            editor = codeview.CodeView("x = 1\ny = 2\nz = 3\n", "python").editor
        self.assertTrue(editor.partly)
        self.assertEqual(sorted(editor.highlighter.lines), [0, 1])
        self.assertIn("z = 3", editor.toPlainText())

    def test_small_file_has_no_warning(self):
        path = self.folder / "tool"
        path.write_text("#!/usr/bin/env python\nprint(1)\n", encoding="utf-8")
        widget = quickview.body({"path": path, "kind": "other"}, edit=lambda *a: None)
        self.assertIsInstance(widget, codeview.CodeView)
        self.assertEqual(widget.editor.language, "python")

    def test_editor_launch_follows_the_route_and_the_mode(self):
        path = self.folder / "a.py"
        path.write_text("x", encoding="utf-8")
        doc = {"key": "a.py", "path": path, "kind": "code", "source": None}
        library = mock.Mock(number={"a.py": 0}, docs=[doc], filter_key=None)
        route = {**routes.SYSTEM, "program": sys.executable, "args": ["{file}:{line}"]}
        with mock.patch.object(route_dialogs, "load", lambda: {".py": route}), \
                mock.patch.object(route_dialogs, "launch_route") as launch:
            actions.open_in_editor(library, "a.py", path, 7)
            self.assertEqual(launch.call_args.args[5:], (None, 7))
            modes.CURRENT["mode"] = "simple"  # no project tools: the file only
            actions.open_in_editor(library, "a.py", path)
            self.assertEqual(launch.call_args.args[5:], (False, None))
        with mock.patch.object(route_dialogs, "load", lambda: {}), \
                mock.patch.object(routes, "detect_apps", lambda _: []):
            actions.open_in_editor(library, "a.py", path)
        library.open_with_system.assert_called_once_with(doc)


if __name__ == "__main__":
    unittest.main()
