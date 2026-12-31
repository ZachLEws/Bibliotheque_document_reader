# Path from repository root: tests/test_drives.py
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from bureau import app, drives, explorer, sources
from bureau.config import CFG
from test_explorer import Base
from test_sources import pdf


class Listing(unittest.TestCase):
    """What Windows reports, simulated."""
    def windows(self, types, mask, volumes=()):
        volumes = dict(volumes)
        for target, value in (("_mask", lambda: mask), ("_type", types.get), ("_volume", volumes.get),
                              ("_share", lambda letter: r"\\serveur\cours")):
            patcher = mock.patch.object(drives, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, name, value in ((drives.sys, "platform", "win32"), (drives.os, "environ", {"SystemDrive": "C:"})):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_drives_are_listed_by_letter_and_kind(self):
        self.windows({"C:\\": drives.LOCAL, "E:\\": drives.REMOVABLE, "Z:\\": drives.NETWORK}, 1 << 2 | 1 << 4 | 1 << 25,
                     {"C:\\": ("", 1), "E:\\": ("CLE", 2)})
        with mock.patch.object(drives.os, "scandir", side_effect=AssertionError("no folder is read")):
            found = drives.locations()
        self.assertEqual([(x.path, x.name, x.kind) for x in found], [
            ("C:\\", "Disque local (C:)", drives.LOCAL), ("E:\\", "CLE (E:)", drives.REMOVABLE),
            ("Z:\\", r"\\serveur\cours (Z:)", drives.NETWORK)])

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_only_other_disks_are_told_apart(self):
        self.windows({"C:\\": drives.LOCAL, "E:\\": drives.REMOVABLE, "Z:\\": drives.NETWORK}, 0,
                     {"C:\\": ("", 1), "E:\\": ("CLE", 2)})
        self.assertEqual(drives.volume_id("E:\\cours"), 2)
        for path in ("C:\\cours", "Z:\\cours", r"\\serveur\cours", "F:\\"):
            self.assertIsNone(drives.volume_id(path), path)
        self.assertTrue(drives.is_network(r"\\serveur\cours\a"))
        self.assertTrue(drives.is_network("Z:\\a"))
        self.assertFalse(drives.is_network("E:\\a"))


class Scope(Base):
    """`outside` plays the removable device: renaming it away unplugs it."""
    def setUp(self):
        self.addCleanup(sources.VOLUMES.clear)
        saved = {key: CFG[key] for key in ("scope", "folders", "excluded")}
        self.addCleanup(CFG.update, saved)
        super().setUp()
        CFG.update(scope="library", folders=[], excluded=[])
        self.disk = 111  # the serial number of the device plugged in
        patcher = mock.patch.object(drives, "volume_id", lambda path: self.disk)
        patcher.start()
        self.addCleanup(patcher.stop)
        pdf(self.outside / "cle.pdf", "cle")
        pdf(self.outside / "Cours" / "a.pdf", "a")
        pdf(self.outside / "Jeux" / "b.pdf", "b")
        self.explorer = explorer.Explorer(self.window)
        self.addCleanup(self.explorer.close)

    def add(self, path, left_out=()):
        def accept(dialog):
            for row in range(dialog.folders.count()):
                item = dialog.folders.item(row)
                item.setCheckState(Qt.Checked if item.text() in left_out else Qt.Unchecked)
            return QDialog.Accepted
        with mock.patch.object(explorer.ScopeDialog, "exec", accept):
            self.explorer.add_to_scope(str(path))
        self.scanned()

    def scanned(self):
        scan = self.window.source_scan
        if scan:
            scan.thread.join(30)
            self.window.poll_sources()

    def rescan(self):
        self.window.start_source_scan()
        self.scanned()

    def listed(self):
        return sorted(Path(key).name for key in self.window.external)

    def indexed(self):
        for _, job, *_ in list(self.window.jobs.values()):
            job.result(60)
        self.window.collect()
        return sorted(Path(n).name for (n,) in self.window.db.execute("SELECT name FROM files") if os.path.isabs(n))

    def test_browsing_adds_and_indexes_nothing(self):
        before = dict(CFG)
        self.explorer.active.navigate(str(self.outside / "Cours"))
        self.assertEqual((CFG["scope"], CFG["folders"]), (before["scope"], before["folders"]))
        self.assertIsNone(self.window.source_scan)
        self.assertEqual(self.indexed(), [])

    def test_consent_cancelled_changes_nothing(self):
        with mock.patch.object(explorer.ScopeDialog, "exec", return_value=QDialog.Rejected):
            self.explorer.add_to_scope(str(self.outside))
        self.assertEqual((CFG["scope"], CFG["folders"], CFG["excluded"]), ("library", [], []))
        self.assertIsNone(self.window.source_scan)

    def test_excluded_folders_are_neither_listed_nor_indexed(self):
        self.add(self.outside, left_out=["Jeux"])
        self.assertEqual(CFG["excluded"], [str(self.outside / "Jeux")])
        self.assertEqual(self.listed(), ["a.pdf", "cle.pdf"])
        self.assertEqual(self.indexed(), ["a.pdf", "cle.pdf"])
        skips = self.window.notifications.folders["source", str(self.outside)].skip
        self.assertTrue(any(x.endswith("/jeux") or x.endswith("/Jeux") for x in skips))
        self.assertIn("exclu", self.explorer.scope_of(str(self.outside / "Jeux"))[0])
        self.add(self.outside / "Jeux")  # asked for again
        self.assertEqual((CFG["excluded"], CFG["folders"]), ([], [str(self.outside)]))
        self.assertIn("b.pdf", self.listed())

    def test_excluding_later_hides_files_at_once_and_keeps_their_index(self):
        self.add(self.outside)
        self.assertIn("b.pdf", self.indexed())
        self.window.set_setting("excluded", [str(self.outside / "Jeux")])
        self.assertNotIn("b.pdf", self.listed())
        self.scanned()
        self.assertIn("b.pdf", self.indexed())
        self.assertTrue((self.outside / "Jeux" / "b.pdf").is_file())

    def test_unplugging_and_plugging_back_deletes_nothing(self):
        self.add(self.outside)
        names, index = self.listed(), self.indexed()
        self.assertEqual(len(index), 3)
        away = self.outside.with_name("debranche")
        self.outside.rename(away)
        self.rescan()
        self.window.purge_index()
        self.assertEqual((self.listed(), self.indexed()), (names, index))
        self.assertIn("non disponible", self.window.source_label.text())
        away.rename(self.outside)
        pdf(self.outside / "nouveau.pdf", "n")
        self.rescan()
        self.assertEqual(self.listed(), sorted([*names, "nouveau.pdf"]))
        self.assertNotIn("non disponible", self.window.source_label.text())

    def test_another_device_at_the_same_place_deletes_nothing(self):
        self.add(self.outside)
        names, index = self.listed(), self.indexed()
        away = self.outside.with_name("premiere cle")
        self.outside.rename(away)
        pdf(self.outside / "autre.pdf", "autre")
        self.disk = 222
        self.rescan()
        self.window.purge_index()
        self.assertEqual((self.listed(), self.indexed()), (names, index))
        state = sources.state(str(self.outside / "cle.pdf"), self.window.roots)
        self.assertEqual(state, (sources.UNAVAILABLE, sources.OTHER_DISK))
        folder = self.window.notifications.folders["source", str(self.outside)]
        folder.add("")
        folder.last = folder.first = float("-inf")
        self.window.pump_watch()
        self.assertIsNone(self.window.refreshing)
        self.assertTrue(folder.pending)  # waits for the right device
        shutil.rmtree(self.outside)
        away.rename(self.outside)
        self.disk = 111
        self.rescan()
        self.assertEqual(self.listed(), names)

    def test_a_disk_taken_off_the_list_is_forgotten(self):
        self.add(self.outside)
        self.assertEqual(json.loads(self.window.settings.value("volumes")), {str(self.outside): 111})
        self.window.set_setting("folders", [])
        self.assertEqual((sources.VOLUMES, self.window.settings.value("volumes")), ({}, "{}"))

    def test_an_inaccessible_folder_keeps_its_files(self):
        self.add(self.outside)
        names, index = self.listed(), self.indexed()
        with mock.patch.object(app.filetypes, "scan", wraps=app.filetypes.scan) as scan:
            def denied(root, *args, **kwargs):
                if str(root) == str(self.outside):
                    raise PermissionError(13, "Accès refusé")
                return mock.DEFAULT
            scan.side_effect = denied
            self.rescan()
        self.window.purge_index()
        self.assertEqual((self.listed(), self.indexed()), (names, index))
        self.assertIn("Accès refusé", self.window.source_label.toolTip())

    def test_drives_are_places_that_follow_what_is_connected(self):
        places = self.explorer.places

        def names():
            return [places.item(n).text() for n in range(places.count())]
        key = drives.Location(str(self.outside), "CLE (E:)", drives.REMOVABLE)
        with mock.patch.object(drives, "signature", return_value="branche"), \
                mock.patch.object(drives, "locations", return_value=[key]):
            self.explorer.check()
            self.assertIn("CLE (E:)", names())
        with mock.patch.object(drives, "signature", return_value="debranche"), \
                mock.patch.object(drives, "locations", return_value=[]):
            self.explorer.check()
            self.assertNotIn("CLE (E:)", names())

    def test_an_absent_share_is_not_asked_about_every_few_seconds(self):
        pane = self.explorer.active
        pane.navigate(str(self.outside))
        with mock.patch.object(drives, "is_network", return_value=True), \
                mock.patch.object(pane, "stamp", wraps=pane.stamp) as asked:
            self.explorer.check()
            self.assertFalse(asked.called)
            pane.checked -= explorer.NETWORK_CHECK
            self.explorer.check()
            self.assertTrue(asked.called)


del Base  # its own tests are in test_explorer

if __name__ == "__main__":
    unittest.main()
