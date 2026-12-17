import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import branch_left  # noqa: E402


def run(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def commit(root, name, text, message=None):
    (root / name).write_text(text, encoding="utf-8")
    run(root, "add", name)
    run(root, "commit", "-m", message or name)


class BranchLeftTests(unittest.TestCase):
    def test_same_content_counts_as_absorbed(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = pathlib.Path(folder)
            run(root, "init", "-b", "main")
            commit(root, "a.txt", "a")
            run(root, "branch", "absorbed")
            run(root, "branch", "alive")
            commit(root, "b.txt", "b")
            commit(root, "c.txt", "c")
            run(root, "checkout", "absorbed")
            commit(root, "b.txt", "b", "같은 내용, 다른 커밋")  # 이름까지 같으면 같은 초에 만든 커밋이 하나로 합쳐진다
            run(root, "checkout", "alive")
            commit(root, "d.txt", "new")
            self.assertEqual({"absorbed": [], "alive": ["d.txt"]}, dict(branch_left.rows(str(root), "main")))


    def test_unreadable_branch_is_never_a_delete_candidate(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = pathlib.Path(folder)
            run(root, "init", "-b", "main")
            commit(root, "a.txt", "a")
            real = branch_left.git
            with mock.patch.object(branch_left, "git", lambda where, *args: None if "diff" in args else real(where, *args)):
                self.assertIsNone(branch_left.left_files(str(root), "main", "main", set()))


if __name__ == "__main__":
    unittest.main()
