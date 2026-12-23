"""통합 분기에 안 들어간 커밋 표시(drift.py)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import drift  # noqa: E402

DAY = 86400


class DriftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        self.now = time.time()
        self.git("init", "-q", "-b", "main")
        self.config('{"batch": {"integrate": "int"}}')
        self.git("branch", "int")

    def git(self, *args: str, when: float | None = None) -> str:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        if when is not None:
            env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"{int(when)} +0000"
        return subprocess.run(["git", *args], cwd=self.repo, env=env, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def config(self, text: str) -> None:
        (self.repo / "shine.config.json").write_text(text, encoding="utf-8")
        self.git("add", "shine.config.json")
        self.git("commit", "-qm", "설정")

    def work(self, branch: str, commits: int, ago_days: float = 0) -> None:
        tree = self.repo / ".claude" / "worktrees" / branch.replace("/", "-")
        self.git("worktree", "add", "-q", "-b", branch, str(tree), "int")
        for i in range(commits):
            (tree / f"{i}.txt").write_text(str(i), encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            stamp = f"{int(self.now - ago_days * DAY + i)} +0000"
            env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = stamp
            subprocess.run(["git", "commit", "-qm", f"일 {i}"], cwd=tree, env=env, check=True)

    def test_counts_commits_not_in_the_integration_branch_per_worktree(self) -> None:
        self.work("claude/a", 3)
        self.work("claude/b", 1)
        found = drift.behind(self.repo, self.now)
        self.assertEqual([(b.branch, b.commits, b.late) for b in found], [("claude/a", 3, False), ("claude/b", 1, False)])
        self.assertEqual(drift.describe(self.repo, self.now), ["[통합에 안 들어간 커밋] " + ", ".join(b.text() for b in found)])

    def test_warns_when_older_than_a_day_or_more_than_the_commit_limit(self) -> None:
        self.work("claude/old", 1, ago_days=2)
        self.work("claude/many", 31)
        self.work("claude/fine", 2)
        late = [b.branch for b in drift.behind(self.repo, self.now) if b.late]
        self.assertEqual(late, ["claude/many", "claude/old"])
        warning = drift.describe(self.repo, self.now)[1]
        self.assertTrue(warning.startswith("⚠⚠ [통합에서 밀림] claude/many 31커밋"), warning)
        self.assertIn("한도 1일·30커밋", warning)
        self.assertNotIn("claude/fine", warning)

    def test_limits_come_from_the_setting(self) -> None:
        self.git("checkout", "-q", "int")
        self.config('{"batch": {"integrate": "int"}, "drift": {"maxDays": 3, "maxCommits": 40}}')
        self.git("checkout", "-q", "main")
        self.work("claude/old", 1, ago_days=2)
        self.work("claude/many", 31)
        self.assertEqual([b for b in drift.behind(self.repo, self.now) if b.late], [])
        self.assertEqual(drift.limits(self.repo), (3, 40))

    def test_landed_branch_and_the_integration_branch_itself_are_not_listed(self) -> None:
        self.work("claude/done", 2)
        self.git("checkout", "-q", "int")
        self.git("merge", "-q", "--ff-only", "claude/done")
        self.git("checkout", "-q", "main")
        self.assertEqual(drift.behind(self.repo, self.now), [])
        self.assertEqual(drift.describe(self.repo, self.now), [])

    def test_branch_whose_content_already_landed_is_a_cleanup_candidate_not_late(self) -> None:
        self.work("claude/old", 3, ago_days=2)
        self.git("checkout", "-q", "int")
        self.git("merge", "-q", "--squash", "claude/old")
        self.git("commit", "-qm", "다시 쓴 병합")  # 내용은 같고 커밋 번호만 다름
        self.git("checkout", "-q", "main")
        found = drift.behind(self.repo, self.now)
        self.assertEqual([(b.branch, b.landed, b.late) for b in found], [("claude/old", True, False)])
        lines = drift.describe(self.repo, self.now)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("[내용 들어 있음·정리 후보] claude/old 3커밋"), lines[0])

    def test_same_patch_after_the_integration_branch_moved_on_is_landed(self) -> None:
        self.work("claude/pick", 1)
        tree = self.repo / ".claude" / "worktrees" / "claude-pick"
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tree, check=True, capture_output=True, text=True).stdout.strip()
        self.git("checkout", "-q", "int")
        self.git("cherry-pick", sha)
        (self.repo / "0.txt").write_text("통합에서 더 고침", encoding="utf-8")
        self.git("commit", "-qam", "더 고침")
        self.git("checkout", "-q", "main")
        self.assertEqual([b.landed for b in drift.behind(self.repo, self.now)], [True], "git cherry가 같은 패치를 찾음")

    def test_every_counts_local_branches_without_a_worktree(self) -> None:
        self.git("branch", "claude/no-tree", "int")
        self.git("checkout", "-q", "claude/no-tree")
        (self.repo / "x.txt").write_text("x", encoding="utf-8")
        self.git("add", "x.txt")
        self.git("commit", "-qm", "일")
        self.git("checkout", "-q", "main")
        self.assertEqual(drift.behind(self.repo, self.now), [])
        self.assertEqual([b.branch for b in drift.behind(self.repo, self.now, every=True)], ["claude/no-tree"])

    def test_long_list_is_cut_to_the_biggest(self) -> None:
        for i in range(drift.SHOWN + 2):
            self.work(f"claude/w{i:02d}", i + 1)
        line = drift.describe(self.repo, self.now)[0]
        self.assertTrue(line.startswith(f"[통합에 안 들어간 커밋] claude/w{drift.SHOWN + 1:02d} {drift.SHOWN + 2}커밋"), line)
        self.assertTrue(line.endswith(" 외 2개"), line)


if __name__ == "__main__":
    unittest.main()
