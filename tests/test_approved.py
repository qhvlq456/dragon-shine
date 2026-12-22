import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import approved


class ApprovedTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)
        self.root, self.drafts = self.base / "confirmed", self.base / "drafts"
        self.drafts.mkdir()
        self.old, self.new = self.drafts / "old.png", self.drafts / "new.png"
        self.old.write_bytes(b"old")
        self.new.write_bytes(b"new")

    def add(self, source, why="사용자 합격"):
        return approved.add(self.root, "heroes/knight", source, why, discard=shutil.rmtree)

    def test_only_one_version_remains(self):
        self.assertEqual([], self.add(self.old))
        self.assertEqual([], self.add(self.new))
        self.assertEqual(["heroes/knight/new.png"], [row["file"] for row in approved.read_index(self.root)])
        self.assertEqual([], approved.check(self.root))

    def test_adding_again_keeps_the_earlier_reason(self):
        self.assertEqual([], self.add(self.old, "1차 합격"))
        date = approved.read_index(self.root)[0]["date"]
        self.assertEqual([], self.add(self.new, "색만 고쳐 다시 합격"))
        self.assertEqual([], self.add(self.new, "색만 고쳐 다시 합격"))
        self.assertEqual([f"1차 합격 ({date}) / 색만 고쳐 다시 합격"], [row["why"] for row in approved.read_index(self.root)])

    def test_old_file_is_not_approved_even_with_same_name(self):
        self.add(self.new)
        self.assertEqual([str(self.old)], approved.not_approved(self.root, [self.old, self.new]))

    def test_lfs_pointer_is_refused_and_found(self):
        self.old.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:0\n")
        self.assertEqual(1, len(self.add(self.old)))
        self.assertFalse((self.root / "heroes/knight").exists())
        self.add(self.new)
        pointer = self.root / "heroes/knight/new.png"
        pointer.write_bytes(self.old.read_bytes())
        rows = approved.read_index(self.root)
        rows[0]["sha256"] = approved.digest(pointer)
        approved.write_index(self.root, rows)
        self.assertEqual(1, len(approved.check(self.root)))

    def test_check_finds_changed_missing_and_unlisted(self):
        self.add(self.drafts)
        folder = self.root / "heroes/knight"
        (folder / "old.png").write_bytes(b"changed")
        (folder / "new.png").unlink()
        (folder / "stray.png").write_bytes(b"x")
        self.assertEqual(3, len(approved.check(self.root)))

    def test_reason_and_name_are_required(self):
        self.assertTrue(self.add(self.new, " "))
        self.assertTrue(approved.add(self.root, "../x", self.new, "근거"))

    def test_sweep_refuses_confirmed_folder_and_broken_index(self):
        self.add(self.new)
        self.assertTrue(approved.sweep_list(self.root, [self.base])[1])
        self.assertTrue(approved.sweep_list(self.root, [self.root / "heroes"])[1])
        (self.root / "heroes/knight/new.png").unlink()
        self.assertTrue(approved.sweep_list(self.root, [self.drafts])[1])

    def test_sweep_keeps_patterns(self):
        self.add(self.new)
        found, problems = approved.sweep_list(self.root, [self.drafts], ["new.png"])
        self.assertEqual(([self.old.resolve()], []), (found, problems))


if __name__ == "__main__":
    unittest.main()
