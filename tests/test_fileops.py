# Path from repository root: tests/test_fileops.py
import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bureau import fileops
from bureau.fileops import COPY, MERGE, MOVE, RENAME, REPLACE, SKIP


def touch(path, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def tree(folder):
    """{relative name: content} of every file, partial ones included."""
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(folder.rglob("*")) if p.is_file()}


def never(source, target, allowed):
    raise AssertionError(f"unexpected conflict: {target}")


def answer(choice):
    return lambda source, target, allowed: choice


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.a, self.b = folder / "a", folder / "b"
        self.a.mkdir()
        self.b.mkdir()
        self.discarded = []

    def discard(self, path):
        self.discarded.append((path.name, path.read_text(encoding="utf-8")))
        path.unlink()

    def do(self, sources, mode=COPY, decide=never, **options):
        options.setdefault("discard", self.discard)
        return fileops.execute(fileops.plan(sources, self.b, mode, decide), **options)

    def other_drive(self):
        """Renaming between the two folders fails as it does between drives."""
        real = os.rename

        def rename(source, target):
            if not str(source).endswith(fileops.PARTIAL):
                raise OSError(errno.EXDEV, "cross-device")
            return real(source, target)
        patcher = mock.patch.object(fileops.os, "rename", rename)
        patcher.start()
        self.addCleanup(patcher.stop)


class CopyAndMoveTests(Base):
    def test_copy_keeps_the_source_and_move_removes_it(self):
        touch(self.a / "été 日本.txt", "one")
        touch(self.a / "two.txt", "two")
        copied = self.do([self.a / "été 日本.txt"])
        moved = self.do([self.a / "two.txt"], MOVE)
        self.assertEqual(tree(self.a), {"été 日本.txt": "one"})
        self.assertEqual(tree(self.b), {"two.txt": "two", "été 日本.txt": "one"})
        self.assertEqual(copied.copied, [self.b / "été 日本.txt"])
        self.assertEqual(moved.moved, [(self.a / "two.txt", self.b / "two.txt", False)])

    def test_folders_travel_whole(self):
        touch(self.a / "f" / "sub" / "x.txt", "x")
        (self.a / "f" / "empty").mkdir()
        self.do([self.a / "f"])
        self.assertTrue((self.b / "f" / "empty").is_dir())
        self.assertEqual(tree(self.b), {"f/sub/x.txt": "x"})
        self.assertEqual(tree(self.a), {"f/sub/x.txt": "x"})

    def test_copying_into_the_same_folder_adds_a_number(self):
        touch(self.b / "x.txt", "x")
        self.do([self.b / "x.txt"])
        self.assertEqual(tree(self.b), {"x (2).txt": "x", "x.txt": "x"})

    def test_impossible_requests_are_left_alone(self):
        touch(self.a / "f" / "x.txt")
        inside = fileops.plan([self.a / "f"], self.a / "f", MOVE, never)
        here = fileops.plan([self.a / "f"], self.a, MOVE, never)
        gone = fileops.plan([self.a / "nothing"], self.b, COPY, never)
        for plan in (inside, here, gone):
            self.assertEqual(plan.ops, [])
            self.assertEqual(len(plan.skipped), 1)

    def test_an_item_inside_a_chosen_folder_is_not_done_twice(self):
        touch(self.a / "f" / "x.txt")
        plan = fileops.plan([self.a / "f", self.a / "f" / "x.txt"], self.b, COPY, never)
        self.assertEqual([op.source for op in plan.ops], [self.a / "f"])

    def test_two_chosen_files_with_one_name_are_both_kept(self):
        touch(self.a / "1" / "x.txt", "1")
        touch(self.a / "2" / "X.txt", "2")
        self.do([self.a / "1" / "x.txt", self.a / "2" / "X.txt"])
        self.assertEqual(sorted(tree(self.b).values()), ["1", "2"])


class ConflictTests(Base):
    def setUp(self):
        super().setUp()
        touch(self.a / "x.txt", "new")
        touch(self.b / "x.txt", "old")

    def test_skip(self):
        result = self.do([self.a / "x.txt"], MOVE, answer(SKIP))
        self.assertEqual((tree(self.a), tree(self.b)), ({"x.txt": "new"}, {"x.txt": "old"}))
        self.assertEqual(len(result.skipped), 1)

    def test_keep_both(self):
        self.do([self.a / "x.txt"], COPY, answer(RENAME))
        self.assertEqual(tree(self.b), {"x (2).txt": "new", "x.txt": "old"})

    def test_replace_puts_the_old_file_aside(self):
        for mode in (COPY, MOVE):
            touch(self.b / "x.txt", "old")
            self.discarded.clear()
            result = self.do([self.a / "x.txt"], mode, answer(REPLACE))
            self.assertEqual(tree(self.b), {"x.txt": "new"})
            self.assertEqual(self.discarded, [("x.txt", "old")])
            self.assertEqual(result.replaced, [self.b / "x.txt"])
        self.assertEqual(tree(self.a), {})

    def test_replace_without_a_trash_keeps_everything(self):
        def no_trash(path):
            raise OSError("no trash")
        for mode in (COPY, MOVE):
            result = self.do([self.a / "x.txt"], mode, answer(REPLACE), discard=no_trash)
            self.assertEqual((tree(self.a), tree(self.b)), ({"x.txt": "new"}, {"x.txt": "old"}))
            self.assertEqual(len(result.failed), 1)

    def test_giving_up_changes_nothing(self):
        touch(self.a / "y.txt", "y")
        with self.assertRaises(fileops.Cancelled):
            fileops.plan([self.a / "y.txt", self.a / "x.txt"], self.b, MOVE, answer(None))
        self.assertEqual(tree(self.b), {"x.txt": "old"})

    def test_a_name_taken_after_planning_is_not_overwritten(self):
        for mode in (COPY, MOVE):
            (self.b / "x.txt").unlink()
            plan = fileops.plan([self.a / "x.txt"], self.b, mode, never)
            touch(self.b / "x.txt", "late")
            result = fileops.execute(plan, self.discard)
            self.assertEqual((tree(self.a), tree(self.b)), ({"x.txt": "new"}, {"x.txt": "late"}))
            self.assertEqual(len(result.failed), 1)

    def test_a_file_and_a_folder_of_one_name_offer_no_replacement(self):
        (self.a / "f").mkdir()
        touch(self.b / "f", "a file")
        self.assertEqual(fileops.choices(self.a / "f", self.b / "f"), (RENAME, SKIP))

    def test_merging_folders_asks_again_inside(self):
        touch(self.a / "f" / "same.txt", "new")
        touch(self.a / "f" / "only.txt", "only")
        touch(self.b / "f" / "same.txt", "old")
        asked = []

        def decide(source, target, allowed):
            asked.append(target.name)
            return MERGE if MERGE in allowed else SKIP
        self.do([self.a / "f"], MOVE, decide)
        self.assertEqual(asked, ["f", "same.txt"])
        self.assertEqual(tree(self.b / "f"), {"only.txt": "only", "same.txt": "old"})
        self.assertEqual(tree(self.a / "f"), {"same.txt": "new"})  # skipped: its folder stays


class InterruptionTests(Base):
    def test_cancelling_leaves_no_half_file(self):
        touch(self.a / "1.txt", "1" * 10)
        touch(self.a / "2.txt", "2" * 10)
        calls = []

        def progress(done, total, name):
            calls.append(name)
            return name == "2.txt" and done > 10  # once part of the second file is written
        with mock.patch.object(fileops, "CHUNK", 4):
            result = self.do([self.a / "1.txt", self.a / "2.txt"], progress=progress)
        self.assertTrue(result.cancelled)
        self.assertEqual(tree(self.b), {"1.txt": "1" * 10})
        self.assertEqual(len(tree(self.a)), 2)

    def test_move_to_another_drive(self):
        touch(self.a / "x.txt", "x")
        touch(self.a / "f" / "y.txt", "y")
        self.other_drive()
        result = self.do([self.a / "x.txt", self.a / "f"], MOVE)
        self.assertEqual(tree(self.b), {"f/y.txt": "y", "x.txt": "x"})
        self.assertEqual(list(self.a.iterdir()), [])
        self.assertEqual([(s.name, d) for s, _, d in result.moved], [("x.txt", False), ("f", True)])
        self.assertEqual(result.failed, [])

    def test_a_copy_that_differs_keeps_the_original(self):
        touch(self.a / "x.txt", "x")
        self.other_drive()
        with mock.patch.object(fileops, "digest", return_value=b"other"):
            result = self.do([self.a / "x.txt"], MOVE)
        self.assertEqual((tree(self.a), tree(self.b)), ({"x.txt": "x"}, {}))
        self.assertEqual(len(result.failed), 1)

    def test_an_original_that_cannot_be_removed_is_reported(self):
        touch(self.a / "x.txt", "x")
        self.other_drive()
        real = os.remove

        def remove(path):
            if Path(path).name == "x.txt":
                raise PermissionError(errno.EACCES, "in use")
            real(path)
        with mock.patch.object(fileops.os, "remove", remove):
            result = self.do([self.a / "x.txt"], MOVE)
        self.assertEqual((tree(self.a), tree(self.b)), ({"x.txt": "x"}, {"x.txt": "x"}))
        self.assertEqual(result.moved, [])  # its information stays with the original
        self.assertIn("les deux existent", result.failed[0][1])

    def test_one_failure_in_a_folder_keeps_that_file_and_moves_the_others(self):
        touch(self.a / "f" / "bad.txt", "bad")
        touch(self.a / "f" / "good.txt", "good")
        self.other_drive()
        real = open

        def opening(path, *args):
            if Path(str(path)).name == "bad.txt" and args[0] == "rb":
                raise PermissionError(errno.EACCES, "locked")
            return real(path, *args)
        with mock.patch("builtins.open", opening):
            result = self.do([self.a / "f"], MOVE)
        self.assertEqual(tree(self.a), {"f/bad.txt": "bad"})
        self.assertEqual(tree(self.b), {"f/good.txt": "good"})
        self.assertEqual(result.moved, [(self.a / "f" / "good.txt", self.b / "f" / "good.txt", False)])
        self.assertEqual([p.name for p, _ in result.failed], ["bad.txt"])

    def test_the_journal_survives_a_cut_line(self):
        journal = fileops.Journal(self.a / "journal")
        journal.moving(self.a / "é", self.b / "é", False)
        journal.writing(self.b / "temp")
        with open(journal.path, "a", encoding="utf-8") as file:
            file.write('{"move": ["cut')
        self.assertEqual(journal.read(), ([(self.a / "é", self.b / "é", False)], [self.b / "temp"]))


if __name__ == "__main__":
    unittest.main()
