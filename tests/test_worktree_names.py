"""워크트리·분기 이름 규칙(crew.py name-check). 대장의 워크트리는 lead_<분야>다."""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import worktree  # noqa: E402


class NameRuleTests(unittest.TestCase):
    def test_worktree_names(self) -> None:
        for name in ("growth", "uiux", "lead_growth", "growth_inventory", "pool"):
            self.assertTrue(worktree.name_ok(name), name)
        for name in ("Growth", "lead_ui_two", "growth-inventory", "성장", "pool_1", "ui2", "", "_lead", "lead_"):
            self.assertFalse(worktree.name_ok(name), name)

    def test_branch_names(self) -> None:
        for name in ("claude/art-archer-pose", "claude/lead_ui", "claude/m3-integrate", "integrate", "claude/ui-popup2"):
            self.assertTrue(worktree.branch_ok(name), name)
        for name in ("claude/art-b43ac8", "claude/ui-2300", "claude/fix-161635", "claude/Art", "claude/art--pose", "claude/", "claude/성장"):
            self.assertFalse(worktree.branch_ok(name), name)

    def test_code_word_is_only_a_random_tail_or_a_time(self) -> None:
        self.assertTrue(worktree.branch_ok("claude/add-feed"), "숫자 없는 영어 낱말은 16진수처럼 보여도 통과")
        self.assertFalse(worktree.branch_ok("claude/add-feed01"))

    def test_name_check_command_says_why(self) -> None:
        for name, code, said in (("lead_growth", 0, "[통과]"), ("claude/art-archer-pose", 0, "[통과]"),
                                 ("Lead", 1, "영어 소문자 한 단어"), ("claude/art-b43ac8", 1, "무작위 꼬리")):
            with self.subTest(name=name), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(worktree.cmd_name_check(argparse.Namespace(name=name)), code)
            self.assertIn(said, out.getvalue())


if __name__ == "__main__":
    unittest.main()
