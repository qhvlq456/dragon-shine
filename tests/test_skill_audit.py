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


if __name__ == "__main__":
    unittest.main()
