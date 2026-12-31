# Path from repository root: tests/test_rename.py
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_groups import Settings, touch  # sets the offscreen platform first

from PySide6.QtWidgets import QDialog, QDialogButtonBox

from bureau import app, editor, rename, rename_dialog, textfile
from dispose import dispose

FILES = ("math/notes.txt", "math/other.txt", "photo.JPG")


class RenameTests(Settings):
    def setUp(self):
        super().setUp()
        self.root = self.base / "root"
        self.lib = self.root / "bibliothèque"
        for name in FILES:
            touch(self.lib / name, f"content of {name}")
        self.json("index.json", {"x": {"fichiers": ["math/notes.txt"], "niveaux": ["primaire_1"], "matieres": ["math"]}})
        self.json("modifications.json", {"math/notes.txt": {"title": "Fractions", "tags": ["dys"], "notes": "math/notes.txt"}})
        self.json("suivi.json", {"math/notes.txt": {"reading": "En cours"}, "photo.JPG": {"pair": "math/notes.txt"}})
        self.json("signets.json", {"math/notes.txt": [{"page": 0, "text": "t", "note": ""}]})
        self.json("archives.json", ["math/other.txt"])
        patcher = mock.patch.object(editor, "backup_root", lambda: self.base / "recovery")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = w = app.Library(self.root)
        self.addCleanup(dispose, w)
        w.favs = {"math/notes.txt"}
        w.recent = ["math/other.txt", "math/notes.txt"]
        w.opens = {"math/notes.txt": 3}
        w.lists = {"semaine": ["math/notes.txt", "photo.JPG"]}
        w.copies = {"semaine": {"math/notes.txt": 4}}
        w.planner = {"2026-12-28": {"lundi": ["math/notes.txt"]}}
        w.agenda = {"2026-12-28": {"times": {"lundi": {"math/notes.txt": "09:00"}}}}
        w.save_state()
        w.db.execute("INSERT INTO files(name, mtime, first, last) VALUES ('math/notes.txt', 1, 1, 1)")
        w.db.execute("INSERT INTO pages(rowid, name, page, body) VALUES (1, 'math/notes.txt', 0, 'cucumber')")
        w.db.commit()

    def json(self, name, data):
        (self.root / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def state(self):
        """Every file and its content, every saved reference, and the index."""
        w = self.window
        files = {p.relative_to(self.lib).as_posix(): p.read_bytes() for p in self.lib.rglob("*") if p.is_file()}
        saved = {n: json.loads((self.root / n).read_text(encoding="utf-8")) for n in
                 ("index.json", "modifications.json", "suivi.json", "signets.json", "archives.json")}
        index = w.db.execute("SELECT f.name, p.name, p.body FROM files f JOIN pages p ON p.rowid = f.first").fetchall()
        return (files, saved, w.favs, w.recent, w.opens, w.lists, w.copies, w.planner, w.agenda,
                [x for x in index if x[2] == "cucumber"])

    def rows(self, pattern, keys=FILES, lowercase=False):
        w = self.window
        return rename.plan(rename.proposals(rename_dialog.items(w, keys), pattern, lowercase),
                           rename.used_keys(w.root, rename_dialog.saved(w)))

    def apply(self, rows):
        rename_dialog.perform(self.window, self.window, lambda: rename.apply(self.root, rows))

    def undo(self):
        with mock.patch.object(app.QDialog, "exec", return_value=QDialog.Accepted):
            rename_dialog.undo(self.window)

    def test_tokens_and_extensions(self):
        rows = self.rows("{n} {titre} {dossier}", lowercase=True)
        self.assertEqual([r["name"] for r in rows], ["01 Fractions math.txt", "02 other math.txt", "03 photo bibliothèque.jpg"])
        self.assertEqual(rename_dialog.extension(rows[2]), ".JPG → .jpg")
        self.assertEqual(rows[0]["new_key"], "math/01 Fractions math.txt")
        self.assertIn("fait partie du nom", rename_dialog.extension(self.rows("{nom}.pdf")[0]))
        self.assertEqual(self.rows("{projet}")[0]["problem"], "aucun projet")
        touch(self.lib / "math/pyproject.toml", "")
        self.assertEqual(self.rows("{projet} {nom}")[0]["name"], "math notes.txt")
        self.assertRegex(self.rows("{date}")[2]["name"], r"^\d{4}-\d\d-\d\d\.JPG$")
        self.assertIsNotNone(rename.pattern_problem("{auteur}"))

    def test_collisions_and_invalid_names_are_refused(self):
        def problems(pattern, keys=FILES):
            return [r["problem"] for r in self.rows(pattern, keys)]
        self.assertEqual(problems("pareil")[:2], ["même nom proposé pour plusieurs fichiers"] * 2)
        self.assertEqual(problems("a:b")[0], "nom invalide")
        self.assertEqual(problems("..")[0], "nom invalide")
        self.assertEqual(problems("OTHER", ["math/notes.txt"]), ["ce nom est déjà pris"])
        # a name another file of the batch is leaving is still in use
        touch(self.lib / "math/x notes.txt", "x")
        self.window.scan()
        self.assertEqual(problems("x {nom}", ["math/notes.txt", "math/x notes.txt"]), ["ce nom est déjà pris", None])
        self.window.favs.add("math/ghost.txt")
        self.assertIn("favoris", problems("ghost", ["math/notes.txt"])[0])
        self.assertTrue(all(r["same"] for r in self.rows("{nom}")))

    def test_open_or_unsaved_files_keep_their_name(self):
        path = (self.lib / "math/notes.txt").resolve()
        textfile.save_draft(editor.backup_root(), path, "unsaved", "digest")
        self.assertIn("non enregistré", self.rows("x {nom}")[0]["problem"])
        self.window.editors.append(mock.Mock(path=path))
        self.addCleanup(self.window.editors.clear)
        self.assertIn("éditeur", self.rows("x {nom}")[0]["problem"])

    def test_renaming_keeps_contents_and_references_and_can_be_undone(self):
        before = self.state()
        self.apply(self.rows("x {nom}", lowercase=True))
        files, saved, favs, recent, opens, lists, copies, planner, agenda, index = self.state()
        new = "math/x notes.txt"
        self.assertEqual(files, {"math/x notes.txt": b"content of math/notes.txt",
                                 "math/x other.txt": b"content of math/other.txt", "x photo.jpg": b"content of photo.JPG"})
        self.assertEqual((favs, opens, lists["semaine"], copies["semaine"]),
                         ({new}, {new: 3}, [new, "x photo.jpg"], {new: 4}))
        self.assertEqual((recent, planner["2026-12-28"]["lundi"], agenda["2026-12-28"]["times"]["lundi"]),
                         (["math/x other.txt", new], [new], {new: "09:00"}))
        self.assertEqual(saved["index.json"]["x"]["fichiers"], [new])
        self.assertEqual(saved["modifications.json"], {new: {"title": "Fractions", "tags": ["dys"], "notes": "math/notes.txt"}})
        self.assertEqual(saved["suivi.json"]["x photo.jpg"], {"pair": new})
        self.assertEqual((list(saved["signets.json"]), saved["archives.json"]), ([new], ["math/x other.txt"]))
        self.assertEqual(index, [(new, new, "cucumber")])
        self.assertEqual(self.window.docs[self.window.number[new]]["title"], "Fractions")
        self.undo()
        self.assertEqual(self.state(), before)
        self.assertEqual(rename.history(self.root), [])

    def test_cancelling_the_preview_renames_nothing(self):
        before = self.state()
        seen = []

        def cancel(dialog):
            seen.append(dialog)
            self.assertTrue(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).isDefault())
            self.assertFalse(dialog.confirm.autoDefault())
            return QDialog.Rejected
        with mock.patch.object(rename_dialog.Preview, "exec", cancel):
            rename_dialog.edit(self.window, list(range(len(self.window.docs))))
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.state(), before)
        self.assertFalse((self.root / rename.HISTORY_FILE).exists())

    def test_confirming_the_dialog_renames_what_it_showed(self):
        shown = []

        def confirm(dialog):
            field = dialog.findChild(app.QLineEdit)
            field.setText("{nope}")
            self.assertFalse(dialog.confirm.isEnabled())
            field.setText("y {nom}")
            shown.append(dialog.confirm.text())
            dialog.accept()
            return dialog.result()
        with mock.patch.object(rename_dialog.Preview, "exec", confirm):
            rename_dialog.edit(self.window, [self.window.number["math/notes.txt"]])
        self.assertEqual(shown, ["Renommer 1 fichier(s)"])
        self.assertTrue((self.lib / "math/y notes.txt").is_file())
        self.assertEqual(self.window.favs, {"math/y notes.txt"})

    def test_a_failed_rename_or_save_puts_everything_back(self):
        before = self.state()
        rows = self.rows("x {nom}")
        real = os.rename

        def locked(source, target):
            if Path(source).name == "photo.JPG":
                raise PermissionError("locked")
            real(source, target)
        with mock.patch.object(rename.os, "rename", locked), \
                mock.patch.object(rename_dialog.QMessageBox, "warning") as warned:
            self.apply(rows)
        self.assertIn("annulé", warned.call_args[0][2])
        self.assertEqual(self.state(), before)

        write = rename.groups.write

        def full(path, text):
            if path.name == "signets.json" and "x notes" in text:
                raise OSError("disk full")
            write(path, text)
        with mock.patch.object(rename.groups, "write", full), mock.patch.object(rename_dialog.QMessageBox, "warning"):
            self.apply(rows)
        self.assertEqual(self.state(), before)
        self.assertEqual(rename.history(self.root), [])

    def test_a_file_that_cannot_be_put_back_keeps_its_information_and_can_be_undone(self):
        before = self.state()
        rows = self.rows("x {nom}")
        real = os.rename

        def locked(source, target):
            if Path(source).name in ("photo.JPG", "x notes.txt"):
                raise PermissionError("locked")
            real(source, target)
        with mock.patch.object(rename.os, "rename", locked), mock.patch.object(rename_dialog.QMessageBox, "warning"):
            self.apply(rows)
        self.assertEqual(self.window.favs, {"math/x notes.txt"})
        self.assertIn("math/x notes.txt", self.state()[1]["modifications.json"])
        self.assertEqual([f["new"] for f in rename.history(self.root)[-1]["files"]], ["math/x notes.txt"])
        self.undo()
        self.assertEqual(self.state(), before)

    def test_undo_never_takes_a_name_or_a_different_file(self):
        self.apply(self.rows("x {nom}"))
        touch(self.lib / "math/notes.txt", "a new file under the old name")
        (self.lib / "x photo.JPG").unlink()
        self.window.scan()
        self.undo()
        self.assertEqual((self.lib / "math/notes.txt").read_text(encoding="utf-8"), "a new file under the old name")
        self.assertTrue((self.lib / "math/x notes.txt").is_file())
        self.assertTrue((self.lib / "math/other.txt").is_file())  # what could be restored was
        self.assertEqual([f["new"] for f in rename.history(self.root)[-1]["files"]], ["math/x notes.txt", "x photo.JPG"])


if __name__ == "__main__":
    unittest.main()
