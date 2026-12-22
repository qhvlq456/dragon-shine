"""gitcmd.clipped: 긴 오류의 앞(예외 이름)과 끝을 함께 남긴다."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import gitcmd  # noqa: E402


class ClippedTests(unittest.TestCase):
    def test_short_error_stays_whole(self) -> None:
        self.assertEqual(gitcmd.clipped("  NullReferenceException: x  "), "NullReferenceException: x")

    def test_long_error_keeps_the_exception_name_and_the_end(self) -> None:
        text = "InvalidOperationException: 굽기 중 터짐\n" + "  at Some.Frame()\n" * 300 + "끝 위치"
        for limit in (1500, 500, 300):
            short = gitcmd.clipped(text, limit)
            self.assertTrue(short.startswith("InvalidOperationException"), limit)
            self.assertTrue(short.endswith("끝 위치"), limit)
            self.assertLessEqual(len(short), limit + len("\n…(가운데 줄임)…\n"), limit)


if __name__ == "__main__":
    unittest.main()
