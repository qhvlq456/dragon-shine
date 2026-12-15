"""패널 설치본이 복사본이면 doctor가 실패로 알리는지 확인한다."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import doctor  # noqa: E402


class PaneCopies(unittest.TestCase):
    def setUp(self):
        self.mods = Path(tempfile.mkdtemp())
        self.target = self.mods / "session" / "dragon-shine-planning-pane"
        self.target.parent.mkdir()

    def tearDown(self):
        if self.target.is_symlink() or (sys.platform == "win32" and self.target.is_junction()):
            self.target.unlink() if self.target.is_symlink() else self.target.rmdir()
        shutil.rmtree(self.mods)

    def check(self):
        report = doctor.Report()
        doctor.check_pane_copies(report, self.mods)
        return report.failed

    def test_copy_fails(self):
        shutil.copytree(ROOT / "pane", self.target)
        self.assertEqual(self.check(), 1)

    def test_link_passes(self):
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.target), str(ROOT / "pane")], check=True, capture_output=True)
        else:
            self.target.symlink_to(ROOT / "pane")
        self.assertEqual(self.check(), 0)


if __name__ == "__main__":
    unittest.main()
