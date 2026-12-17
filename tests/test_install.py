import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import install  # noqa: E402


def run(*args):
    with contextlib.redirect_stdout(io.StringIO()):
        return install.main(list(args))


class InstallTests(unittest.TestCase):
    def test_install_twice_then_remove_keeps_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / ".git" / "info").mkdir(parents=True)
            self.assertEqual(run("--project", tmp), 0)
            self.assertEqual(run("--project", tmp), 0)
            skills = project / ".claude" / "skills"
            for name in install.skill_sources():
                self.assertTrue((skills / name / "SKILL.md").is_file(), name)
            lines = (project / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(set(lines)))
            self.assertEqual(run("--project", tmp, "--remove"), 0)
            self.assertEqual(list(skills.iterdir()), [])
        for source in install.skill_sources().values():
            self.assertTrue((source / "SKILL.md").is_file())

    def test_real_folder_is_not_touched(self):
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / ".claude" / "skills" / "dragon-shine-lean"
            own.mkdir(parents=True)
            (own / "note.txt").write_text("x", encoding="utf-8")
            self.assertEqual(run("--project", tmp), 1)
            run("--project", tmp, "--remove")
            self.assertTrue((own / "note.txt").is_file())


class PortableTests(unittest.TestCase):
    def test_unity_skills_have_no_project_specific_words(self):
        drive = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/](?!Program Files)")  # 유니티 기본 설치 위치만 허용
        for path in (ROOT / "skills").rglob("*.md"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(drive.search(text), f"{path}: 개인 경로")
            for word in ("C:/", "D:/", "C:\\Users", "D:\\"):
                self.assertNotIn(word, text, f"{path}: 특정 프로젝트 값")


if __name__ == "__main__":
    unittest.main()
