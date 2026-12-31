# Path from repository root: tests/test_globalsearch.py
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

import pymupdf

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog

from bureau import app, globalsearch, hotkey
from bureau.config import CFG
from dispose import dispose

ROOT = Path(__file__).resolve().parent.parent


class Keyboard:
    """Stands for Windows: what is registered, and the shortcuts others already hold."""
    def __init__(self, *taken):
        self.taken = {hotkey.parse(text) for text in taken}
        self.held = {}

    def register(self, number, mods, code):
        wanted = (mods & ~hotkey.NO_REPEAT, code)
        if wanted in self.taken or wanted in self.held.values():
            return hotkey.ALREADY_TAKEN
        self.held[number] = wanted
        return 0

    def unregister(self, number):
        del self.held[number]


class ShortcutTests(unittest.TestCase):
    def test_accepted_and_refused_combinations(self):
        self.assertEqual(hotkey.parse("Ctrl+Shift+Space"), (0x6, 0x20))
        self.assertEqual(hotkey.parse("Alt+Shift+B"), (0x5, ord("B")))
        self.assertEqual(hotkey.parse("Ctrl+Alt+F11"), (0x3, 0x7A))
        for text in ("", "A", "Ctrl+C", "Shift+F5", "Meta+Shift+F", "Ctrl+Alt+E", "Ctrl+Shift+F12",
                     "Ctrl+Shift+Tab", "Ctrl+Ctrl+B"):
            with self.assertRaises(ValueError, msg=text):
                hotkey.parse(text)

    def test_a_taken_shortcut_keeps_the_current_one(self):
        keyboard = Keyboard("Ctrl+Shift+B")
        shortcut = hotkey.Hotkey(keyboard)
        shortcut.register("Ctrl+Shift+Space")
        held = dict(keyboard.held)
        with self.assertRaisesRegex(OSError, "déjà pris"):
            shortcut.register("Ctrl+Shift+B")
        self.assertEqual((shortcut.text, keyboard.held), ("Ctrl+Shift+Space", held))
        shortcut.register("Ctrl+Shift+Space")  # already ours: not a conflict
        shortcut.register("Alt+Shift+F5")
        self.assertEqual(list(keyboard.held.values()), [hotkey.parse("Alt+Shift+F5")])  # the old one is free
        shortcut.unregister()
        shortcut.unregister()
        self.assertEqual(keyboard.held, {})

    def test_uninstalling_removes_the_choice_and_asks_to_close_the_app(self):
        script = (ROOT / "installer" / "Bibliotheque.iss").read_text(encoding="utf-8-sig")
        self.assertIn(r'Subkey: "Software\bibliotheque\global-search"; ValueType: none; '
                      "Flags: dontcreatekey uninsdeletekey", script)
        self.assertIn("AppMutex=BibliothequeApp", script)
        self.assertIn('"BibliothequeApp"', (ROOT / "bureau" / "app.py").read_text(encoding="utf-8"))


def pdf(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), text)
        doc.save(path)


class SearchTests(Settings):
    def setUp(self):
        super().setUp()
        root = self.base / "lib"
        touch(root / "index.json", "{}")
        files = root / "bibliothèque"
        pdf(files / "fractions.pdf", "les dénominateurs")
        pdf(files / "lecture.pdf", "une histoire de girafe")
        pdf(files / "vieux girafe.pdf", "rangé")
        pdf(self.base / "ailleurs" / "girafe secrète.pdf", "girafe")  # in no library folder
        self.window = app.Library(root)
        self.addCleanup(dispose, self.window)
        self.index()
        self.qt = QApplication.instance()
        self.qt.window = self.window
        self.addCleanup(delattr, self.qt, "window")

    def index(self):
        for _ in range(200):
            if not self.window.jobs:
                return
            for _, job, *_ in list(self.window.jobs.values()):
                job.result(timeout=30)
            self.window.collect()

    def controller(self, keyboard=None):
        controller = globalsearch.Controller(self.qt, app.workspaces.QSettings("t", "global-search"),
                                             keyboard or Keyboard())
        self.addCleanup(controller.stop)
        return controller

    def box(self, text):
        controller = self.controller()
        controller.show()
        box = controller.box
        self.addCleanup(self.close, box)
        box.field.setText(text)
        box.run()
        return box

    def close(self, box):
        try:
            box.close()
        except RuntimeError:  # already destroyed
            pass
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def titles(self, box):
        return sorted(box.results.item(n).text().splitlines()[0] for n in range(box.results.count()))

    def test_turning_it_on_off_and_startup(self):
        keyboard = Keyboard("Ctrl+Shift+B")
        controller = self.controller(keyboard)
        self.assertFalse(controller.enabled())  # opt-in
        self.assertIsNone(controller.start())
        self.assertEqual(keyboard.held, {})
        self.assertIn("déjà pris", controller.enable("Ctrl+Shift+B"))
        self.assertFalse(controller.enabled())
        self.assertIsNone(controller.enable("Alt+Shift+F5"))
        controller.stop()  # closing the app releases it and keeps the choice
        self.assertEqual(keyboard.held, {})
        again = self.controller(keyboard)
        self.assertIsNone(again.start())
        self.assertEqual(again.hotkey.text, "Alt+Shift+F5")
        again.disable()
        self.assertEqual(keyboard.held, {})
        self.assertIsNone(self.controller(keyboard).start())
        self.assertEqual(keyboard.held, {})

    def test_a_conflict_at_startup_is_reported(self):
        self.assertIsNone(self.controller().enable("Alt+Shift+F5"))
        self.assertIn("Alt+Shift+F5", self.controller(Keyboard("Alt+Shift+F5")).start())

    def test_the_settings_dialog(self):
        controller = self.controller(Keyboard("Ctrl+Shift+B"))
        choice = globalsearch.Choice(controller)
        self.assertFalse(choice.on.isChecked())
        choice.on.setChecked(True)
        choice.apply()
        self.assertEqual(controller.hotkey.text, hotkey.DEFAULT)
        with mock.patch.object(globalsearch.QMessageBox, "warning") as warning:
            for taken in ("Ctrl+Shift+B", "Ctrl+Shift+A"):  # another program, then the app's own panel
                choice.keys.setKeySequence(taken)
                choice.apply()
        self.assertEqual(warning.call_count, 2)
        self.assertEqual(controller.hotkey.text, hotkey.DEFAULT)
        choice.on.setChecked(False)
        choice.apply()
        self.assertIsNone(controller.hotkey.text)
        self.assertFalse(controller.enabled())
        choice.close()

    def test_only_the_library_and_its_index_are_searched(self):
        self.assertEqual(self.titles(self.box("girafe")), ["lecture", "vieux girafe"])
        self.assertEqual(self.titles(self.box("dénominateurs")), ["fractions"])  # inside the file
        self.window.archived = {"vieux girafe.pdf"}
        self.assertEqual(self.titles(self.box("girafe")), ["lecture"])
        with mock.patch.dict(CFG, content=False):
            self.assertEqual(self.titles(self.box("girafe")), [])
        self.assertEqual(self.titles(self.box("   ")), [])

    def test_projects_found_outside_the_scanned_folders_are_left_out(self):
        entry = {"name_": "C:/ailleurs/projet"}
        self.window.external = self.window.discovered = {entry["name_"]: (0, 0, 0, "project", "C:/ailleurs")}
        self.assertTrue(self.window.outside_roots(entry))
        self.window.roots = ["C:/ailleurs"]  # unless that folder is scanned
        self.assertFalse(self.window.outside_roots(entry))

    def test_the_window_keeps_its_own_search(self):
        self.window.search.setText("fractions")
        self.window.refresh()
        before = (self.window.hits, self.window.needles, self.window.scored, self.window.shown_ids)
        self.assertTrue(self.window.quick_search("girafe"))
        self.assertEqual(before, (self.window.hits, self.window.needles, self.window.scored, self.window.shown_ids))
        self.assertEqual(self.window.search.text(), "fractions")

    def test_it_works_while_the_window_is_minimized_or_hidden(self):
        for hide in (self.window.hide, self.window.showMinimized):
            hide()
            box = self.box("girafe")
            self.assertTrue(box.isVisible())
            self.assertEqual(len(self.titles(box)), 2)
            self.assertFalse(box.testAttribute(Qt.WA_QuitOnClose))
            self.close(box)

    def test_open_preview_and_show_in_explorer(self):
        box = self.box("dénominateurs")
        self.window.showMinimized()
        with mock.patch.object(globalsearch.actions, "quick_preview") as preview:
            box.preview()
        self.assertEqual(preview.call_args.args, (self.window, "fractions.pdf", box))
        with mock.patch.object(globalsearch.reveal, "show") as show:
            box.reveal()
        self.assertEqual(Path(show.call_args.args[0]).name, "fractions.pdf")
        with mock.patch.object(self.window, "show_viewer") as viewer:
            box.open()
        self.assertEqual(self.window.docs[viewer.call_args.args[0]]["key"], "fractions.pdf")
        self.assertTrue(self.window.isMinimized())  # the viewer is a window of its own

    def test_opening_a_file_that_may_ask_something_brings_the_window_back(self):
        touch(self.window.lib / "outil.py", "print()")
        self.window.scan()
        self.window.showMinimized()
        box = self.box("outil")
        with mock.patch.object(app.route_dialogs, "open_entry") as opened:
            box.open()
        self.assertEqual(opened.call_args.args[1]["key"], "outil.py")
        self.assertFalse(self.window.isMinimized())  # so that its questions can be seen

    def test_enter_searches_at_once_and_arrows_move(self):
        box = self.box("")
        box.field.setText("girafe")  # the delay has not passed yet
        with mock.patch.object(self.window, "open_document") as opened:
            box.open()
        self.assertEqual(opened.call_count, 1)
        box = self.box("girafe")
        box.eventFilter(box.field, QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.NoModifier))
        self.assertEqual(box.results.currentRow(), 1)

    def test_a_removed_file_is_not_opened(self):
        box = self.box("dénominateurs")
        (self.window.lib / "fractions.pdf").unlink()
        with mock.patch.object(self.window, "open_document") as opened:
            box.open()
        opened.assert_not_called()
        self.assertIn("n’existe plus", box.status.text())

    def test_a_waiting_window_of_the_app_is_not_bypassed(self):
        waiting = QDialog(self.window)
        waiting.setModal(True)
        waiting.show()
        self.addCleanup(waiting.close)
        box = self.box("girafe")
        self.assertIs(box.parentWidget(), waiting)  # so it can still be typed in
        self.assertFalse(box.isModal())  # and does not lock the dialog
        with mock.patch.object(self.window, "open_document") as opened:
            box.open()
        opened.assert_not_called()

    def test_the_dialog_under_the_box_can_still_be_used_and_closed(self):
        class Watch(QObject):
            def __init__(self, window):
                super().__init__()
                self.blocked = False
                window.installEventFilter(self)

            def eventFilter(self, _, event):
                if event.type() in (QEvent.WindowBlocked, QEvent.WindowUnblocked):
                    self.blocked = event.type() == QEvent.WindowBlocked
                return False

        controller = self.controller()
        controller.show()  # open before the dialog, as when it is left on screen
        controller.box.field.setText("girafe")
        first = controller.box
        waiting = QDialog(self.window)
        waiting.setModal(True)
        watch = Watch(waiting)
        waiting.show()
        self.addCleanup(waiting.close)
        controller.show()
        box = controller.box
        self.addCleanup(self.close, box)
        self.assertIsNot(box, first)
        self.assertEqual(box.field.text(), "girafe")
        self.assertFalse(watch.blocked)
        waiting.reject()
        self.assertFalse(waiting.isVisible())
        self.assertFalse(box.isVisible())  # it goes with the dialog it was opened over
        controller.show()
        self.addCleanup(self.close, controller.box)
        self.assertTrue(controller.box.isVisible())

    def test_pressing_again_keeps_the_same_box(self):
        controller = self.controller()
        controller.show()
        first = controller.box
        self.addCleanup(self.close, first)
        controller.show()
        self.assertIs(controller.box, first)
        self.close(first)
        controller.show()
        self.assertIsNot(controller.box, first)
        self.addCleanup(self.close, controller.box)


@unittest.skipUnless(sys.platform == "win32", "Windows shortcut")
class WindowsTests(unittest.TestCase):
    """The real calls, with a combination nothing uses."""
    KEYS = "Ctrl+Alt+Shift+F11"

    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.first, self.second = hotkey.Hotkey(), hotkey.Hotkey(hotkey.Windows())
        self.addCleanup(self.second.unregister)
        self.addCleanup(self.first.unregister)
        try:
            self.first.register(self.KEYS)
        except OSError as error:
            self.skipTest(str(error))

    def test_conflict_and_release(self):
        # the same combination under another number is a conflict, as with another program
        self.second.number = hotkey.FIRST_ID
        self.second.api = self.first.api
        with self.assertRaisesRegex(OSError, "déjà pris"):
            self.second.register(self.KEYS)
        self.second.number = None
        self.first.unregister()
        self.second.register(self.KEYS)  # free again

    def test_the_message_of_windows_reaches_the_application(self):
        import ctypes
        pressed = []
        messages = globalsearch.Messages(self.first, lambda: pressed.append(True))
        self.qt.installNativeEventFilter(messages)
        self.addCleanup(self.qt.removeNativeEventFilter, messages)
        post, thread = ctypes.windll.user32.PostThreadMessageW, ctypes.windll.kernel32.GetCurrentThreadId()
        self.assertTrue(post(thread, hotkey.WM_HOTKEY, self.first.number + 7, 0))  # not ours
        self.qt.processEvents()
        self.assertEqual(pressed, [])
        self.assertTrue(post(thread, hotkey.WM_HOTKEY, self.first.number, 0))
        self.qt.processEvents()
        self.assertEqual(pressed, [True])


if __name__ == "__main__":
    unittest.main()
