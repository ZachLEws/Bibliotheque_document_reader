# Path from repository root: tests/test_modes.py
import hashlib
import json
import unittest
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

import pymupdf
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QTabWidget

from bureau import app, modes, printing, route_dialogs, workspaces, reveal
from bureau.config import CFG
from bureau.viewer import Viewer
from dispose import dispose


class ModeTests(Settings):
    def setUp(self):
        super().setUp()
        self.addCleanup(modes.CURRENT.update, mode="advanced", features=list(modes.FEATURES))
        modes.CURRENT.update(mode="advanced", features=list(modes.FEATURES))

    def library(self):
        self.root = self.base / "root"
        lib = self.root / "bibliothèque"
        touch(lib / "notes.txt", "cucumber")
        touch(lib / "tool.py", "print(1)")
        if not (self.root / "index.json").exists():
            touch(self.root / "index.json", "{}")
            touch(self.root / "modifications.json", json.dumps({"notes.txt": {"title": "Mine", "tags": ["Essentiel"]}}))
        patcher = mock.patch.object(route_dialogs, "store", lambda: workspaces.QSettings("bibliotheque", "apps"))
        patcher.start()
        self.addCleanup(patcher.stop)
        window = app.Library(self.root)
        self.addCleanup(dispose, window)
        return window

    def recorded(self, window):
        """Everything a change of mode must leave alone."""
        files = {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.root.rglob("*") if p.is_file()}
        store = window.settings
        kept = {name: store.value(name) for name in ("cfg", "favs", "lists", "views", "planner", "panel_detached")}
        rows = window.db.execute("SELECT name, page, body FROM pages ORDER BY name, page").fetchall()
        return files, kept, rows, dict(CFG), route_dialogs.load()

    def menu(self, window, key):
        menu = QMenu()
        i = window.number[key]
        window.document_menu(menu, i, [i], False, window)
        return [a.text().split("\t")[0] for a in menu.actions()]

    def shown(self, window):
        return sorted(k for k, button in window.controls.items() if not button.isHidden())

    def test_the_choice_persists_and_bad_values_show_everything(self):
        modes.save("custom", ["planner", "unknown"])
        modes.CURRENT.update(mode="advanced", features=[])
        modes.load()
        self.assertEqual(modes.CURRENT, {"mode": "custom", "features": ["planner"]})
        self.assertEqual((modes.visible("planner"), modes.visible("output"), modes.visible(None)), (True, False, True))
        modes.save("simple")  # the custom choice is kept for later
        modes.load()
        self.assertEqual((modes.CURRENT["features"], modes.visible("planner")), (["planner"], False))
        for bad in ("not json", "[]", json.dumps({"mode": "expert"})):
            workspaces.registry().setValue("interface", bad)
            modes.load()
            self.assertEqual(modes.CURRENT["mode"], "advanced")

    def test_only_a_first_installation_is_asked(self):
        self.assertTrue(modes.needs_onboarding())
        with mock.patch.object(QDialog, "exec", return_value=QDialog.Rejected):
            modes.onboard()
        self.assertEqual(modes.CURRENT["mode"], "advanced")  # closing it hides nothing
        self.assertFalse(modes.needs_onboarding())
        with mock.patch.object(QDialog, "exec", return_value=QDialog.Accepted):
            modes.onboard()
        self.assertEqual(modes.CURRENT["mode"], "teacher")

    def test_existing_installations_are_not_asked(self):
        for existing in (lambda: workspaces.save_spaces(["enseignant"], {}),
                         lambda: workspaces.store_for("enseignant").setValue("size", 180)):
            workspaces.registry().clear()
            existing()
            self.assertFalse(modes.needs_onboarding())
            self.assertEqual(modes.CURRENT["mode"], "advanced")

    def test_switching_modes_hides_controls_and_keeps_all_data(self):
        window = self.library()
        window.favs, window.lists = {"notes.txt"}, {"mine": ["notes.txt"]}
        window.views = {"v": {"query": "cucumber"}}
        window.save_state()
        window.set_setting("buttons", ["export", "panel", "planner", "settings"])
        route_dialogs.save([".py"], {**route_dialogs.routes.SYSTEM})
        before = self.recorded(window)
        full = self.menu(window, "notes.txt")
        for label in ("Ouvrir avec…", "Documents similaires", "Ajouter à une liste…", "Mettre à la corbeille…"):
            self.assertIn(label, full)

        window.show_planner()
        window.set_mode("simple")
        self.assertEqual(self.shown(window), ["panel", "settings"])
        self.assertEqual(self.menu(window, "notes.txt"), ["Ouvrir", "Aperçu rapide", "Lire sans distraction", "Modifier le texte", reveal.title(), "Copier le chemin", "",
                                                          "Copier", "Parcourir le dossier", "",
                                                          "★ Ajouter ou retirer des favoris", "Imprimer"])
        self.assertTrue(window.planner_window.isHidden())
        for widget in (window.filters.views, window.archive_button, window.history_button, window.tools_button,
                       window.detach_button, window.tracked_button):
            self.assertTrue(widget.isHidden())
        self.assertFalse(window.shortcuts["export"].isEnabled())
        self.assertFalse(window.all_button.isHidden())
        self.assertEqual(self.recorded(window), before)

        window.all_button.click()  # the way back
        self.assertEqual(modes.CURRENT["mode"], "advanced")
        self.assertEqual(self.shown(window), ["export", "panel", "planner", "settings"])
        self.assertEqual(self.menu(window, "notes.txt"), full)
        self.assertTrue(window.all_button.isHidden())
        self.assertEqual(self.recorded(window), before)

    def test_custom_shows_only_what_is_ticked_and_survives_a_restart(self):
        window = self.library()
        window.set_mode("custom", ["planner", "routing"])
        found = self.menu(window, "notes.txt")
        self.assertIn("Ouvrir avec…", found)
        self.assertNotIn("Mettre à la corbeille…", found)
        self.assertIn("planner", self.shown(window))
        self.assertNotIn("export", self.shown(window))
        dispose(window)
        modes.CURRENT.update(mode="advanced")
        window = self.library()
        self.assertEqual(modes.CURRENT, {"mode": "custom", "features": ["planner", "routing"]})
        self.assertNotIn("export", self.shown(window))

    def test_a_filter_in_use_stays_visible(self):
        window = self.library()
        window.filters.set_state({"status": ["unopened"]})
        window.set_mode("simple")
        self.assertEqual(list(window.filters.status_pills), ["unopened"])
        self.assertEqual(window.filters.status, {"unopened"})
        window.filters.status_pills["unopened"].click()
        window.filters.rebuild()
        self.assertEqual(window.filters.status_pills, {})

    def test_an_unchosen_format_opens_without_asking_or_recording(self):
        window = self.library()
        window.set_mode("simple")
        with mock.patch.object(route_dialogs, "choose") as choose, mock.patch.object(window, "open_with_system") as opened:
            route_dialogs.open_entry(window, window.docs[window.number["notes.txt"]])
        choose.assert_not_called()
        opened.assert_called_once()
        self.assertEqual(route_dialogs.load(), {})

    def test_settings_hide_rows_and_defaults_leave_hidden_settings(self):
        window = self.library()
        window.set_setting("buttons", ["export", "panel", "settings"])
        window.set_setting("synonyms", False)
        window.set_setting("titles", False)
        window.set_mode("simple")

        def use(dialog):
            tabs = dialog.findChild(QTabWidget)
            names = [tabs.tabText(n) for n in range(tabs.count()) if tabs.isTabVisible(n)]
            self.assertEqual(names[0], "Interface")
            for name in ("Raccourcis", "Catégories", "Indexation"):
                self.assertNotIn(name, names)
            dialog.findChild(app.QDialogButtonBox).button(app.QDialogButtonBox.RestoreDefaults).click()
        with mock.patch.object(app.QDialog, "exec", use):
            window.open_settings()
        self.assertEqual((CFG["buttons"], CFG["synonyms"], CFG["titles"]), (["export", "panel", "settings"], False, True))
        self.assertEqual(modes.CURRENT["mode"], "simple")

    def test_open_windows_follow_the_mode_and_the_detached_preview_comes_back(self):
        window = self.library()
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.save(window.lib / "lesson.pdf")
        window.scan()
        window.panel.show()
        window.detach_preview()
        viewer = Viewer(window, window.docs[window.number["lesson.pdf"]])
        window.viewers["lesson.pdf"] = viewer
        viewer.compare_button.click()
        window.set_mode("simple")
        self.assertIsNone(window.preview_window)
        self.assertEqual(window.settings.value("panel_detached"), "1")
        for widget in (viewer.compare_button, viewer.right, viewer.mark_button, viewer.extract_button):
            self.assertTrue(widget.isHidden())
        window.set_mode("advanced")
        QApplication.processEvents()
        self.assertIsNotNone(window.preview_window)
        self.assertFalse(viewer.compare_button.isHidden())

    def test_print_preview_is_basic_in_simple_mode(self):
        path = self.base / "lesson.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.save(path)
        for mode, count, hidden in (("simple", 2, True), ("advanced", 6, False)):
            modes.save(mode)
            with mock.patch.object(printing, "load_stamps",
                                   return_value={"label": "", "date": False, "numbers": False, "status": ""}):
                dialog = printing.Preview(None, [path])
            self.assertEqual((dialog.mode.count(), dialog.page_spec.isHidden(), dialog.stamp_button.isHidden()),
                             (count, hidden, hidden))
            dialog.deleteLater()

    def test_teacher_mode_prints_the_answers_or_a_booklet(self):
        window = self.library()
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.new_page()
            pdf.save(window.lib / "lesson.pdf")
        window.scan()
        window.set_mode("teacher")
        found = self.menu(window, "lesson.pdf")
        for label in ("Imprimer le corrigé", "Imprimer les exercices", "Imprimer en livret", "Outils PDF…"):
            self.assertIn(label, found)
        self.assertNotIn("Ouvrir avec…", found)
        self.assertEqual([b.isHidden() for b in window.teacher_buttons], [False] * 3)
        doc = window.docs[window.number["lesson.pdf"]]
        with mock.patch.object(app, "print_files") as printed, mock.patch.object(app.QMessageBox, "information") as told:
            window.print_paths([doc["path"]], content="answers")  # no answer page yet
            told.assert_called_once()
            printed.assert_not_called()
            doc["corrige_pages"] = {2}
            window.print_paths([doc["path"]], content="answers")
            self.assertEqual(printed.call_args[0][4:], ("answers", "one"))
        dialog = printing.Preview(None, [doc["path"]], {str(doc["path"]): {2}}, "answers", "book")
        self.assertEqual((dialog.mode.currentData(), dialog.content.currentData()), ("book", "answers"))
        self.assertEqual([page[1] for page in dialog.selected_pages()], [1])
        dialog.deleteLater()
        window.set_mode("simple")
        self.assertNotIn("Imprimer le corrigé", self.menu(window, "lesson.pdf"))
        self.assertEqual([b.isHidden() for b in window.teacher_buttons], [True] * 3)

    def test_editing_the_toolbar_keeps_the_hidden_buttons(self):
        modes.save("custom", ["customize"])
        self.assertEqual(modes.merge_buttons(["panel", "export", "settings"], ["settings", "panel"]),
                         ["settings", "export", "panel"])


if __name__ == "__main__":
    unittest.main()
