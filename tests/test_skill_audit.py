import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skill_audit  # noqa: E402


class AutoRunTests(unittest.TestCase):
    def test_reports_only_own_skills_without_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, body in (("my-a", "auto-run.md"), ("my-b", "없음"), ("other", "없음")):
                (base / name).mkdir()
                (base / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n{body}", encoding="utf-8")
            skills, _, _ = skill_audit.scan([base], ["my-*"])
            self.assertEqual(skill_audit.missing_auto_run(skills, ["my-*"]), ["my-b"])


def write_skill(folder: Path, name: str) -> None:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")


class SourceTests(unittest.TestCase):
    def test_own_pattern_wins_over_link(self):
        """내 스킬을 원본 폴더에 연결해 설치해도 내 스킬로 센다."""
        with tempfile.TemporaryDirectory() as tmp:
            source, base = Path(tmp) / "source", Path(tmp) / "skills"
            base.mkdir()
            for name in ("my-linked", "other-linked"):
                write_skill(source / name, name)
                try:
                    (base / name).symlink_to(source / name, target_is_directory=True)
                except OSError:
                    self.skipTest("이 컴퓨터는 폴더 연결을 만들 권한이 없음")
            skills, _, _ = skill_audit.scan([base], ["my-*"])
            self.assertEqual({skill.folder.name: skill.source for skill in skills},
                             {"my-linked": "내 스킬", "other-linked": "외부(링크)"})

    def test_plain_folder_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ("my-a", "pack-a"):
                write_skill(base / name, name)
            skills, _, _ = skill_audit.scan([base], ["my-*"])
            self.assertEqual([skill.source for skill in skills], ["내 스킬", "외부 팩"])


class LeftoverTests(unittest.TestCase):
    def test_only_real_leftovers_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "broken-install").mkdir()
            (base / ".trash" / "old").mkdir(parents=True)
            (base / "synced").mkdir()
            write_skill(base / "store" / "id-1" / "kept", "kept")
            write_skill(base / "good", "good")
            skills, empty, _ = skill_audit.scan([base], [])
            self.assertEqual([folder.name for folder in empty], ["broken-install"])
            self.assertEqual([skill.name for skill in skills], ["good"])


if __name__ == "__main__":
    unittest.main()
