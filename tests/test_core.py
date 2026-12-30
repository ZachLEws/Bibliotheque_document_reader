# Path from repository root: tests/test_core.py
import unittest

from bureau.models import guess_categories, read_backup
from bureau.paths import ligatures, norm
from bureau.printing import filter_print_pages, impose


class CoreHelperTests(unittest.TestCase):
    def test_text_normalization(self):
        self.assertEqual(ligatures("cœur Æther"), "coeur Aether")
        self.assertEqual(norm("Français, cœur & Æther"), "francais coeur aether")

    def test_guess_categories_from_filename(self):
        levels, subjects = guess_categories(
            "Sec 2 maths français",
            {"mathématique", "français", "autres"},
        )
        self.assertEqual(levels, {"secondaire_2"})
        self.assertEqual(subjects, {"mathématique", "français"})

    def test_read_backup_keeps_valid_data(self):
        backup = {
            "favs": ["doc-a.pdf"],
            "lists": {"Exercices": ["doc-a.pdf"]},
            "copies": {"Exercices": {"doc-a.pdf": 3, "bad.pdf": 0}},
            "students": 24,
        }
        self.assertEqual(
            read_backup(backup),
            {
                "favs": ["doc-a.pdf"],
                "lists": {"Exercices": ["doc-a.pdf"]},
                "copies": {"Exercices": {"doc-a.pdf": 3}},
                "students": 24,
            },
        )

    def test_read_backup_rejects_invalid_required_fields(self):
        with self.assertRaises(ValueError):
            read_backup({"favs": [], "lists": {"bad": "not-a-list"}})

    def test_print_page_filter_and_imposition(self):
        pages = [("doc.pdf", 0), ("doc.pdf", 1), ("doc.pdf", 2)]
        corrected = {"doc.pdf": {2}}
        self.assertEqual(filter_print_pages(pages, corrected, "answers"), [pages[1]])
        self.assertEqual(filter_print_pages(pages, corrected, "exercises"), [pages[0], pages[2]])
        self.assertEqual(impose(pages[:2], "one"), [[pages[0]], [pages[1]]])
        self.assertEqual(impose(pages, "two"), [[pages[0], pages[1]], [pages[2], None]])


if __name__ == "__main__":
    unittest.main()
