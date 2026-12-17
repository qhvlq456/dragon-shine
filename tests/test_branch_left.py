import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import branch_left  # noqa: E402


def run(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def commit(root, name, text):
    (root / name).write_text(text, encoding="utf-8")
    run(root, "add", name)
    run(root, "commit", "-m", name)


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
            commit(root, "b.txt", "b")
            run(root, "checkout", "alive")
            commit(root, "d.txt", "new")
            self.assertEqual({"absorbed": [], "alive": ["d.txt"]}, dict(branch_left.rows(str(root), "main")))


if __name__ == "__main__":
    unittest.main()
