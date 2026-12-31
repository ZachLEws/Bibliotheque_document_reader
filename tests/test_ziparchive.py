# Path from repository root: tests/test_ziparchive.py
import io
import os
import stat
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QTableWidget, QWidget

from bureau import codeview, quickview, zipbrowser, ziparchive
from dispose import dispose


def make(path, members, compression=zipfile.ZIP_DEFLATED):
    """members: (name or ZipInfo, content). Names are written exactly as given."""
    with zipfile.ZipFile(path, "w", compression) as archive:
        for name, content in members:
            if isinstance(name, str):
                info = zipfile.ZipInfo("x", date_time=(2024, 3, 5, 12, 30, 0))
                info.filename, info.compress_type = name, compression
            else:
                info = name
            archive.writestr(info, content)
    return path


def png():
    image = QImage(4, 3, QImage.Format_RGB888)
    image.fill(QColor("red"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def pdf(**options):
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "lesson")
        return document.tobytes(**options)


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(os.path.realpath(temp.name))
        self.out = self.base / "out"
        self.out.mkdir()

    def listing(self, members, **options):
        return ziparchive.Listing(make(self.base / "a.zip", members, **options))

    def written(self):
        return sorted(p.relative_to(self.out).as_posix() for p in self.out.rglob("*"))


class ListingTests(Case):
    def test_nested_folders_dates_and_types(self):
        found = self.listing([("cours/été/leçon.pdf", b"x"), ("cours/notes.txt", b"abc"), ("vide/", b"")])
        self.assertEqual(sorted(found.folders[()]), ["cours", "vide"])
        self.assertEqual(found.folders[("cours",)], {"été": True, "notes.txt": False})
        entry = found.entry_of["cours", "été", "leçon.pdf"]
        self.assertEqual((entry.path, entry.size, entry.kind), ("cours/été/leçon.pdf", 1, "PDF"))
        self.assertEqual(f"{entry.modified:%Y-%m-%d %H:%M}", "2024-03-05 12:30")

    def test_malicious_names_are_refused(self):
        names = ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:/Windows/x.dll", "c:x", "..\\evil", "\\\\srv\\share\\x",
                 "a//b", "file.txt:stream", "CON", "a/nul.txt", "com1", "trail. ", "dot./x", "a\x01b", "rtl\u202egpj.exe",
                 "what?.txt", "d/" * 40 + "x", "n" * 300]
        found = self.listing([(name, b"x") for name in names])
        self.assertEqual(len(found.refused), len(names), [x.path for x in found.entries if x.parts])
        self.assertEqual(found.entry_of, {})
        for chosen in ([()], [("a",)]):
            ziparchive.extract(ziparchive.plan(found, chosen, self.out))
        self.assertEqual(self.written(), [])
        self.assertFalse((self.base / "evil.txt").exists())

    def test_links_encryption_methods_and_duplicates(self):
        link = zipfile.ZipInfo("link")
        link.create_system, link.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        path = make(self.base / "a.zip", [(link, "/etc"), ("secret.txt", b"s"), ("twice", b"1"), ("twice", b"2"),
                                          ("both", b"f"), ("both/inner", b"i")], zipfile.ZIP_STORED)
        data = bytearray(path.read_bytes())
        at = data.index(b"PK\x01\x02", data.index(b"PK\x01\x02") + 4)  # the record of secret.txt
        data[at + 8] |= 1
        path.write_bytes(data)
        found = ziparchive.Listing(path)
        self.assertIn("symbolique", found.entry_of["link",].problem)
        self.assertIn("chiffré", found.entry_of["secret.txt",].problem)
        self.assertEqual(sorted(x.problem for x in found.refused), ["même nom qu’un dossier de l’archive",
                                                                    "nom en double dans l’archive"])
        self.assertEqual(ziparchive.read(found, found.entry_of["twice",]), b"2")
        for name in ("link", "secret.txt"):
            with self.assertRaises(ziparchive.ArchiveError):
                ziparchive.read(found, found.entry_of[name,])
        found = self.listing([("x", b"abc")], compression=zipfile.ZIP_BZIP2)
        self.assertIn("compression", found.entry_of["x",].problem)

    def test_corrupt_archives(self):
        good = make(self.base / "good.zip", [("a.txt", b"hello world" * 100)]).read_bytes()
        for data in (b"", b"not a zip at all" * 10, good[:len(good) // 2], good[-22:]):
            (self.base / "bad.zip").write_bytes(data)
            with self.assertRaises(ziparchive.ArchiveError, msg=data[:20]):
                ziparchive.Listing(self.base / "bad.zip")
        with self.assertRaises(ziparchive.ArchiveError):
            ziparchive.Listing(self.base / "missing.zip")
        damaged = bytearray(good)
        damaged[40] ^= 0xFF  # inside the compressed content
        (self.base / "bad.zip").write_bytes(damaged)
        found = ziparchive.Listing(self.base / "bad.zip")
        with self.assertRaises(ziparchive.ArchiveError):
            ziparchive.read(found, found.entry_of["a.txt",])

    def test_wrong_checksum_and_size(self):
        data = make(self.base / "a.zip", [("a.txt", b"hello")], zipfile.ZIP_STORED).read_bytes()
        (self.base / "a.zip").write_bytes(data.replace(b"hello", b"jello"))
        found = ziparchive.Listing(self.base / "a.zip")
        with self.assertRaises(ziparchive.ArchiveError):
            ziparchive.read(found, found.entry_of["a.txt",])
        result = ziparchive.extract(ziparchive.plan(found, [()], self.out))
        self.assertEqual((len(result.errors), self.written()), (1, []))
        lying = bytearray(data)
        at = lying.index(b"PK\x01\x02")
        lying[at + 24:at + 28] = struct.pack("<I", 500)
        (self.base / "a.zip").write_bytes(lying)
        found = ziparchive.Listing(self.base / "a.zip")
        with self.assertRaises(ziparchive.ArchiveError):
            ziparchive.read(found, found.entry_of["a.txt",])

    def test_limits(self):
        members = [(f"{n}.txt", b"x") for n in range(20)]
        path = make(self.base / "a.zip", members)
        for name, value in (("MAX_ENTRIES", 19), ("MAX_DIRECTORY", 100)):
            with mock.patch.object(ziparchive, name, value), self.assertRaises(ziparchive.ArchiveError):
                ziparchive.Listing(path)
        found = ziparchive.Listing(path)
        for name, value in (("MAX_FILES", 19), ("MAX_TOTAL", 19)):
            with mock.patch.object(ziparchive, name, value), self.assertRaises(ziparchive.ArchiveError):
                ziparchive.plan(found, [()], self.out)
        with mock.patch.object(ziparchive.shutil, "disk_usage", return_value=mock.Mock(free=3)):
            with self.assertRaises(ziparchive.ArchiveError):
                ziparchive.extract(ziparchive.plan(found, [()], self.out))
        self.assertEqual(self.written(), [])

    def test_bomb_is_refused(self):
        found = self.listing([("zeros.bin", bytes(ziparchive.RATIO_FLOOR + 1)), ("ok.txt", b"ok")])
        self.assertIn("bombe", found.entry_of["zeros.bin",].problem)
        result = ziparchive.extract(ziparchive.plan(found, [()], self.out))
        self.assertEqual((self.written(), len(result.errors)), (["ok.txt"], 1))

    def test_changed_archive(self):
        found = self.listing([("a", b"1")])
        make(self.base / "a.zip", [("a", b"something else")])
        with self.assertRaises(ziparchive.ArchiveError):
            ziparchive.plan(found, [()], self.out)


class ExtractionTests(Case):
    MEMBERS = [("d/a.txt", b"new a"), ("d/sub/b.txt", b"new b"), ("d/empty/", b""), ("other.txt", b"other")]

    def old(self, name="d/a.txt"):
        path = self.out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old")
        return path

    def test_selection_only(self):
        found = self.listing(self.MEMBERS)
        result = ziparchive.extract(ziparchive.plan(found, [("d",), ("d", "a.txt")], self.out))
        self.assertEqual(self.written(), ["d", "d/a.txt", "d/empty", "d/sub", "d/sub/b.txt"])
        self.assertEqual((len(result.written), result.folders, result.errors), (2, 1, []))

    def test_existing_files_need_overwrite(self):
        found, old = self.listing(self.MEMBERS), self.old()
        plan = ziparchive.plan(found, [()], self.out)
        self.assertEqual([x.target for x in plan.of(ziparchive.EXISTS)], [old])
        result = ziparchive.extract(plan)
        self.assertEqual((old.read_text(), result.skipped), ("old", ["d/a.txt"]))
        ziparchive.extract(ziparchive.plan(found, [()], self.out), overwrite=True)
        self.assertEqual(old.read_text(), "new a")

    def test_file_appearing_after_preview_is_kept(self):
        plan = ziparchive.plan(self.listing(self.MEMBERS), [()], self.out)
        old = self.old()
        result = ziparchive.extract(plan, overwrite=True)
        self.assertEqual(old.read_text(), "old")
        self.assertEqual([name for name, _ in result.errors], ["d/a.txt"])

    def test_partial_failure_goes_on(self):
        found = self.listing(self.MEMBERS)
        (self.out / "d").mkdir()
        (self.out / "d" / "sub").write_text("a file where a folder is needed")
        result = ziparchive.extract(ziparchive.plan(found, [()], self.out))
        self.assertEqual([name for name, _ in result.errors], ["d/sub/b.txt"])
        self.assertEqual(len(result.written), 2)
        real = os.rename

        def fail(source, target):
            if str(target).endswith("other.txt"):
                raise PermissionError(13, "Accès refusé")
            real(source, target)
        (self.out / "other.txt").unlink()
        with mock.patch.object(ziparchive.os, "rename", fail):
            result = ziparchive.extract(ziparchive.plan(found, [("other.txt",)], self.out))
        self.assertEqual(result.errors, [("other.txt", "Accès refusé")])
        self.assertEqual([x for x in self.written() if "extraction" in x or x == "other.txt"], [])

    def test_cancel_cleans_up_and_keeps_old_content(self):
        big = os.urandom(3 * ziparchive.CHUNK)
        found = self.listing([("a/first.txt", b"1"), ("b/big.bin", big)])
        old = self.old("b/big.bin")
        result = ziparchive.extract(ziparchive.plan(found, [()], self.out), True,
                                    lambda done, total: done <= ziparchive.CHUNK)
        self.assertTrue(result.cancelled)
        self.assertEqual(old.read_text(), "old")
        self.assertEqual(self.written(), ["a", "a/first.txt", "b", "b/big.bin"])
        old.unlink()
        old.parent.rmdir()
        (self.out / "a" / "first.txt").unlink()
        (self.out / "a").rmdir()
        ziparchive.extract(ziparchive.plan(found, [()], self.out), False, lambda done, total: False)
        self.assertEqual(self.written(), [])

    @unittest.skipUnless(os.name == "nt" or hasattr(os, "symlink"), "no links")
    def test_folder_links_are_not_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(self.out / "d"))
        else:
            os.symlink(outside, self.out / "d")
        found = self.listing(self.MEMBERS)
        plan = ziparchive.plan(found, [()], self.out)
        self.assertEqual(len(plan.of(ziparchive.REFUSED)), 3)
        ziparchive.extract(plan, overwrite=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_names_differing_by_case_and_the_archive_itself(self):
        found = self.listing([("Readme", b"1"), ("readme", b"2")])
        self.assertEqual(len(ziparchive.plan(found, [()], self.out).of(ziparchive.REFUSED)), 1)
        found = self.listing([("a.zip", b"1")])
        plan = ziparchive.plan(found, [()], self.base)
        self.assertEqual(plan.items[0].state, ziparchive.REFUSED)

    @unittest.skipUnless(os.name == "nt", "Windows mark of the web")
    def test_internet_mark_follows(self):
        found = self.listing([("setup.exe", b"MZ")])
        Path(f"{found.path}:Zone.Identifier").write_bytes(b"[ZoneTransfer]\r\nZoneId=3\r\n")
        found = ziparchive.Listing(found.path)
        ziparchive.extract(ziparchive.plan(found, [()], self.out))
        self.assertIn(b"ZoneId=3", Path(f"{self.out / 'setup.exe'}:Zone.Identifier").read_bytes())


class BrowserTests(Case):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        super().setUp()
        self.parent = QWidget()
        self.addCleanup(dispose, self.parent)
        self.external = mock.Mock()

    def window(self, members):
        window = zipbrowser.ZipWindow(self.parent, self.listing(members), "a.zip", self.external)
        self.addCleanup(dispose, window)
        return window

    def item(self, window, *names):
        item = window.tree.invisibleRootItem()
        for name in names:
            window.tree.expandItem(item)
            item = next(item.child(i) for i in range(item.childCount()) if item.child(i).text(0) == name)
        return item

    def shown(self, window, name):
        window.tree.setCurrentItem(self.item(window, name))
        return window.shown

    def texts(self, widget):
        return " ".join(x.text() for x in [widget, *widget.findChildren(QLabel)] if isinstance(x, QLabel))

    def test_tree_is_filled_when_expanded(self):
        window = self.window([("d/e/f.py", b"print()"), ("../x", b"1")])
        self.assertEqual(window.tree.topLevelItem(0).child(0).text(0), "")
        leaf = self.item(window, "d", "e", "f.py")
        self.assertEqual([leaf.text(n) for n in (1, 3, 5)], ["7 o", "Code ou texte (.py)", "d/e/f.py"])
        refused = self.item(window, "Entrées refusées", "../x")
        self.assertIn("..", refused.text(4))
        window.tree.setCurrentItem(refused)
        self.assertIn("refusée", self.texts(window.shown))

    def test_previews_write_nothing(self):
        window = self.window([("i.png", png()), ("p.pdf", pdf()), ("t.csv", b"a;b\n1;2"), ("c.py", b"import os"),
                              ("s.svg", b"<svg/>"), ("n.md", b"# Title")])
        before = sorted(self.base.rglob("*"))
        with mock.patch.object(tempfile, "mkstemp", side_effect=AssertionError), \
                mock.patch.object(tempfile, "mkdtemp", side_effect=AssertionError):
            self.assertIsInstance(self.shown(window, "i.png"), quickview.Pictures)
            self.assertIsInstance(self.shown(window, "p.pdf"), quickview.Pictures)
            self.assertIsInstance(self.shown(window, "t.csv"), QTableWidget)
            self.assertIsInstance(self.shown(window, "c.py"), codeview.CodeView)
            self.assertIsInstance(self.shown(window, "s.svg"), codeview.CodeView)
            self.assertIsInstance(self.shown(window, "n.md"), quickview.Markdown)
        self.assertEqual(sorted(self.base.rglob("*")), before)

    def test_what_cannot_be_previewed_is_explained(self):
        encrypted = pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
        window = self.window([("big.png", png()), ("fake.png", b"<svg/>"), ("fake.pdf", b"nothing"),
                              ("doc.docx", b"PK"), ("bin.txt", b"\0\0"), ("locked.pdf", encrypted)])
        with mock.patch.object(zipbrowser, "PICTURE_LIMIT", 5):
            self.assertIn("volumineux", self.texts(self.shown(window, "big.png")))
        for name in ("fake.png", "fake.pdf", "doc.docx", "bin.txt"):
            self.assertIn("application", self.texts(self.shown(window, name)), name)
        self.assertIn("mot de passe", self.texts(self.shown(window, "locked.pdf")))

    def test_long_text_is_cut_and_read_can_be_cancelled(self):
        listing = self.listing([("long.txt", os.urandom(300_000).hex().encode())])
        entry = listing.entries[0]
        widget, why = zipbrowser.preview(listing, entry)
        self.assertIsNone(why)
        self.assertIn("partiel", self.texts(widget))
        widget.deleteLater()

        def cancel(count):
            raise ziparchive.Cancelled
        self.assertEqual(zipbrowser.preview(listing, entry, step=cancel), (None, "Aperçu annulé."))
        listing.path.unlink()  # nothing kept it open

    def test_extraction_through_the_window(self):
        window = self.window([("d/a.txt", b"new"), ("b.txt", b"b")])
        (self.out / "d").mkdir()
        (self.out / "d" / "a.txt").write_text("old")
        window.ask_destination = lambda: str(self.out)
        self.item(window, "d").setSelected(True)
        accept = mock.patch.object(zipbrowser.PlanDialog, "exec", return_value=zipbrowser.QDialog.Accepted)
        with accept, mock.patch("bureau.app.tell") as tell:
            for answer, content in ((QMessageBox.Cancel, "old"), (QMessageBox.No, "old"), (QMessageBox.Yes, "new")):
                with mock.patch.object(QMessageBox, "question", return_value=answer) as asked:
                    window.extract_selection()
                asked.assert_called_once()
                self.assertEqual((self.out / "d" / "a.txt").read_text(), content)
            self.assertEqual(tell.call_count, 2)
        with mock.patch.object(zipbrowser.PlanDialog, "exec", return_value=zipbrowser.QDialog.Rejected):
            window.extract([()])
        self.assertFalse((self.out / "b.txt").exists())

    def test_unreadable_archive_offers_another_application(self):
        (self.base / "bad.zip").write_bytes(b"nope")
        doc = {"path": self.base / "bad.zip", "title": "bad"}
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertIsNone(zipbrowser.show(self.parent, doc, self.external))
        self.external.assert_called_once()


if __name__ == "__main__":
    unittest.main()
