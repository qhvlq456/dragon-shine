"""git 프로그램은 gitcmd.py에서만 띄운다. 다른 도구는 gitcmd의 함수를 부른다."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import gitcmd  # noqa: E402

DIRECT_CALL = re.compile(r"""\[\s*['"]git['"]\s*,""")
ALLOWED = {"gitcmd.py"}


class GitCallTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        gitcmd.must(self.repo, "init", "-q", "-b", "main")

    def test_only_gitcmd_starts_git(self) -> None:
        """2026-12-22: 다섯 파일이 git을 따로 띄워 글자 풀기·기다림이 제각각이었다."""
        direct = [path.name for path in sorted(SCRIPTS.glob("*.py"))
                  if path.name not in ALLOWED and DIRECT_CALL.search(path.read_text(encoding="utf-8"))]
        self.assertEqual(direct, [])

    def test_text_by_default_and_bytes_on_request(self) -> None:
        self.assertEqual(gitcmd.git(self.repo, "rev-parse", "--is-inside-work-tree").stdout.strip(), "true")
        raw = gitcmd.git(self.repo, "hash-object", "--stdin", stdin=b"\xff\x00", binary=True)
        self.assertIsInstance(raw.stdout, bytes)
        self.assertEqual(raw.returncode, 0)

    def test_failure_is_a_result_not_an_exception(self) -> None:
        self.assertNotEqual(gitcmd.git(self.repo, "rev-parse", "--verify", "-q", "nothing").returncode, 0)
        missing = self.repo / "none"
        self.assertNotEqual(gitcmd.git(None, "-C", str(missing), "status").returncode, 0, "-C로 준 없는 폴더는 실패 결과")
        with self.assertRaises(OSError):
            gitcmd.git(missing, "status")

    def test_timeout_is_passed_on(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            gitcmd.git(self.repo, "hash-object", "--stdin", timeout=0.000001)


if __name__ == "__main__":
    unittest.main()
