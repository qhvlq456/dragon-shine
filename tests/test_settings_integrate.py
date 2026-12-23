"""통합 분기 이름은 여러 곳에 적혀 늦게 바뀐다: 지금 있는 분기를 고른다."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board_data as board  # noqa: E402
import board_git  # noqa: E402
import settings  # noqa: E402


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


class IntegrateNameTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@t"), ("user.name", "t")):
            git(self.repo, "config", key, value)
        self.commit("old")
        git(self.repo, "branch", "old")
        time.sleep(1.1)  # 커밋 시각(초)으로 최근 것을 고른다
        self.commit("new")
        git(self.repo, "branch", "new")

    def commit(self, name: str) -> None:
        (self.repo / "docs").mkdir(exist_ok=True)
        (self.repo / "docs" / "shine.config.json").write_text(json.dumps({"batch": {"integrate": name}}), encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", name)

    def test_newest_self_consistent_branch_wins_over_stale_names(self) -> None:
        self.assertEqual(settings.integrate(self.repo, "old"), "new", "옛 분기가 남아 있어도 더 최근 것")
        self.assertEqual(settings.integrate(self.repo, "gone"), "new", "지운 분기 이름")
        self.assertEqual(settings.source(self.repo), "refs/heads/new")

    def test_board_follows_the_current_integrate_branch(self) -> None:
        path = self.repo / board.BOARD_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**board.empty(), "integrate": "gone"}), encoding="utf-8")
        lines = board_git.sync(board.Project(self.repo, {}), fetch=False)
        self.assertEqual(board.read(self.repo)["integrate"], "new")
        self.assertTrue(any("new로 고침" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
