# Path from repository root: tests/test_outline.py
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from bureau import codeview, compare, outline, quickview, workspaces


def listed(text, language):
    return [(s.depth, s.kind, s.name, s.line) for s in outline.outline(text, language).symbols]


class ParserTests(unittest.TestCase):
    def check(self, language, text, expected, note=""):
        self.assertEqual(listed(text, language), expected)
        self.assertEqual(outline.outline(text, language).note, note)

    def test_python_nesting_duplicates_and_decorators(self):
        self.check("python", '''"""def no(): pass"""
class A:
    @property
    def run(self):
        def inner():
            pass

    class B:
        async def run(self): pass

if True:
    def run(): pass
''', [(0, "classe", "A", 2), (1, "méthode", "run", 4), (2, "fonction", "inner", 5), (1, "classe", "B", 8),
      (2, "méthode", "run", 9), (0, "fonction", "run", 12)])

    def test_python_is_not_run(self):
        self.check("python", "raise SystemExit\ndef a(): pass\n", [(0, "fonction", "a", 2)])

    def test_python_syntax_error_is_reported(self):
        found = outline.outline('class A:\n    def a(self):\n        x = (\n    def b(self): pass\n"""\ndef no\n"""\n', "python")
        self.assertEqual([(s.depth, s.name, s.line) for s in found.symbols], [(0, "A", 1), (1, "a", 2), (1, "b", 4)])
        self.assertIn("erreur de syntaxe", found.note)

    def test_javascript(self):
        self.check("javascript", '''// function no() {}
const s = "{ class No {", r = /[{'"]/g;
export class A extends Base {
  constructor({ a, b }) { if (a) { b(); } }
  async run(x = {}) {
    items.forEach((i) => { use(`}${i}`); });
    for (let i = 0; i < 2; i++) {}
  }
}
const add = (a, b) => a + b;
export const load = async () => {
  function helper() {}
};
const api = {
  get(id) { return { id }; },
  set: function (v) {},
};
''', [(0, "classe", "A", 3), (1, "méthode", "constructor", 4), (1, "méthode", "run", 5), (0, "fonction", "add", 10),
      (0, "fonction", "load", 11), (1, "fonction", "helper", 12), (0, "fonction", "get", 15),
      (0, "fonction", "set", 16)])

    def test_other_languages(self):
        for language, text, expected in (
                ("typescript", "interface P { a: string }\nfunction f(a: number): void {}\n",
                 [(0, "interface", "P", 1), (0, "fonction", "f", 2)]),
                ("java", "public class A {\n  @Override\n  public List<String> get(int n) throws IOException {\n"
                         "    Runnable r = new Runnable() { public void run() {} };\n  }\n}\n",
                 [(0, "classe", "A", 1), (1, "méthode", "get", 3), (2, "fonction", "run", 4)]),
                ("cpp", "#define OPEN {\nnamespace n {\ntemplate <class T>\nvoid f(T x) {}\n"
                        "struct S {\n  S() : a(1) {}\n  int get() const { return a; }\n};\n}\n",
                 [(0, "espace de noms", "n", 2), (1, "fonction", "f", 4), (1, "type", "S", 5),
                  (2, "fonction", "S", 6), (2, "fonction", "get", 7)]),
                ("c", "struct p *make(void) {\n  struct p x = {0};\n}\n", [(0, "fonction", "make", 1)]),
                ("go", "type T struct {\n  a int\n}\nfunc (t *T) Get(x int) (int, error) {\n}\n",
                 [(0, "type", "T", 1), (0, "fonction", "Get", 4)]),
                ("rust", "struct S<'a> { a: &'a str }\nimpl<'a> Show for S<'a> {\n  fn show(&self) -> u8 { 0 }\n}\n",
                 [(0, "type", "S", 1), (0, "implémentation", "Show for S<'a>", 2), (1, "méthode", "show", 3)]),
                ("shell", "# f() {\nbuild() {\n  echo \"${x#y}\"\n}\nfunction run-all {\n  :\n}\n",
                 [(0, "fonction", "build", 2), (0, "fonction", "run-all", 5)]),
                ("powershell", "function Get-Thing {\n  param($a)\n}\n", [(0, "fonction", "Get-Thing", 1)])):
            with self.subTest(language):
                self.check(language, text, expected)

    def test_unbalanced_braces_are_reported(self):
        for text in ("function a() {\n", "}\nfunction a() {}\n"):
            found = outline.outline(text, "javascript")
            self.assertEqual([s.name for s in found.symbols], ["a"])
            self.assertIn("incomplet", found.note)

    def test_markdown(self):
        self.check("markdown", "---\ntitle: x\n---\n# Top\n```\n# no\n```\n## Same ##\n<!--\n# no\n-->\n"
                   "### Deep\n## Same\nSetext\n===\n\n- item\n---\n",
                   [(0, "titre", "Top", 4), (1, "titre", "Same", 8), (2, "titre", "Deep", 12),
                    (1, "titre", "Same", 13), (0, "titre", "Setext", 14)])

    def test_html_and_tex(self):
        self.check("html", "<!-- <h1>no</h1> -->\n<script>'<h1>no</h1>'</script>\n<h1>A\n <em>b</em></h1>\n<h3>C</h3>\n",
                   [(0, "titre", "A b", 3), (1, "titre", "C", 5)])
        self.check("tex", "% \\section{no}\n\\section{A \\emph{b}}\n\\subsection*{C}\n",
                   [(0, "titre", "A \\emph{b}", 2), (1, "titre", "C", 3)])

    def test_unsupported_language_has_no_outline(self):
        for language in ("ruby", "css", "text", "yaml"):
            self.assertIsNone(outline.outline("def a\nend\n", language).symbols)

    def test_large_files_are_capped_and_quick(self):
        found = outline.outline("def a(): pass\n" * (outline.SYMBOLS + 10), "python")
        self.assertEqual(len(found.symbols), outline.SYMBOLS)
        self.assertIn("premiers éléments", found.note)
        for language, text in (("javascript", "function a() {}\n" * 60_000), ("javascript", "a(" * 300_000),
                               ("java", '{"a":' * 100_000), ("markdown", "# a\n" * 200_000)):
            with self.subTest(language, start=text[:8]):
                before = time.monotonic()
                found = outline.outline(text, language)
                self.assertLess(time.monotonic() - before, 10)
                self.assertTrue(found.note)


class PanelTests(unittest.TestCase):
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

    def test_closed_at_first_then_remembered_and_leads_to_the_line(self):
        view = codeview.CodeView("class A:\r\n    def a(self): pass\r\n    def a(self): pass\r\n", "python")
        self.assertTrue(view.outline.isHidden())
        self.assertIsNone(view.analysed)
        view.outline_button.click()
        top = view.outline.tree.topLevelItem(0)
        self.assertEqual([top.child(n).text(0) for n in range(top.childCount())],
                         ["méthode a  ·  2", "méthode a  ·  3"])
        view.outline.tree.itemClicked.emit(top.child(1), 0)
        self.assertEqual(view.editor.textCursor().blockNumber(), 2)
        self.assertFalse(codeview.CodeView("x = 1", "python").outline.isHidden())

    def test_unsupported_language_says_so_and_plain_or_compared_text_has_no_button(self):
        view = codeview.CodeView("a {}", "css")
        view.outline_button.click()
        self.assertIn("Pas de plan", view.outline.note.text())
        self.assertIsNone(codeview.CodeView("x").outline_button)
        self.assertFalse(compare.DiffEdit.outlined)

    def test_preview_opens_the_editor_at_the_chosen_line(self):
        path = self.folder / "a.py"
        path.write_text("def a(): pass\ndef b(): pass\n", encoding="utf-8")
        opened = []
        view = quickview.body({"path": path, "kind": "code"}, edit=lambda *a: opened.append(a))
        view.outline_button.click()
        view.outline.tree.setCurrentItem(view.outline.tree.topLevelItem(0))
        view.outline.open_button.click()
        self.assertEqual(opened, [(path, 1)])

    def test_markdown_stays_formatted_and_follows_its_headings(self):
        path = self.folder / "a.md"
        path.write_text("# One\n\n" + "text\n\n" * 200 + "## Two\n\n" + "text\n\n" * 200, encoding="utf-8")
        view = quickview.body({"path": path, "kind": "document"})
        self.assertIsInstance(view, quickview.MarkdownView)
        view.resize(700, 400)
        view.show()
        self.addCleanup(view.close)
        view.outline_button.click()
        QApplication.processEvents()
        view.outline.tree.itemClicked.emit(view.outline.tree.topLevelItem(0).child(0), 0)
        self.assertIs(view.pages.currentWidget(), view.browser)
        self.assertEqual(view.browser.textCursor().block().text(), "Two")
        self.assertGreater(view.browser.verticalScrollBar().value(), 0)

    def test_markdown_headings_that_cannot_be_matched_open_the_source(self):
        path = self.folder / "a.md"
        path.write_text("> # Quoted\n\n# One\n", encoding="utf-8")
        view = quickview.body({"path": path, "kind": "document"})
        view.outline_button.click()
        view.outline.tree.itemClicked.emit(view.outline.tree.topLevelItem(0), 0)
        self.assertIs(view.pages.currentWidget(), view.source)
        self.assertEqual(view.source.textCursor().blockNumber(), 2)
        view.back.click()
        self.assertIs(view.pages.currentWidget(), view.browser)


if __name__ == "__main__":
    unittest.main()
