import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import branch_left  # noqa: E402


def run(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def commit(root, name, text):
    (root / name).write_text(text, encoding="utf-8")
    run(root, "add", name)
    run(root, "commit", "-m", name)


def test_same_content_counts_as_absorbed(tmp_path):
    run(tmp_path, "init", "-b", "main")
    commit(tmp_path, "a.txt", "a")
    run(tmp_path, "branch", "absorbed")
    run(tmp_path, "branch", "alive")
    commit(tmp_path, "b.txt", "b")
    commit(tmp_path, "c.txt", "c")
    run(tmp_path, "checkout", "absorbed")
    commit(tmp_path, "b.txt", "b")
    run(tmp_path, "checkout", "alive")
    commit(tmp_path, "d.txt", "new")
    assert dict(branch_left.rows(str(tmp_path), "main")) == {"absorbed": [], "alive": ["d.txt"]}
