"""위험 명령 지킴이 훅: 막을 것은 막고 평소 명령은 지나간다."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import batch  # noqa: E402
import danger_guard  # noqa: E402

BATCH = {"testedPaths": ["Code"]}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


class GuardTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.outside = self.base / "other"
        self.outside.mkdir()
        self.never = self.base / "Precious"
        self.never.mkdir()
        (self.repo / "Code").mkdir(parents=True)
        (self.repo / "Code" / "a.cs").write_text("1", encoding="utf-8")
        (self.repo / "Tools" / "Build").mkdir(parents=True)
        (self.repo / "Tools" / "Build" / "job.txt").write_text("branch: claude/after-build\n", encoding="utf-8")
        (self.repo / "Big").mkdir()
        for number in range(5):
            (self.repo / "Big" / f"{number}.txt").write_text("x", encoding="utf-8")
        (self.repo / "docs").mkdir()
        guard = {"branchFiles": ["Tools/Build", "*.xml", "Jenkinsfile"], "neverTouch": [self.never.as_posix()], "bigFolderFiles": 5}
        (self.repo / "docs" / "shine.config.json").write_text(json.dumps({"batch": BATCH, "guard": guard}), encoding="utf-8")
        git(self.repo, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@t"), ("user.name", "t"), ("core.autocrlf", "false")):
            git(self.repo, "config", key, value)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "첫 커밋")

    def check(self, command: str, scratch: Path | None = None) -> str:
        with mock.patch.object(danger_guard, "scratch_folder", lambda: scratch or self.base / "scratch"):
            return danger_guard.Guard(self.repo).check(command)

    def test_force_push_is_blocked(self) -> None:
        for command in ("git push --force origin a", "git push -f", "git push origin +a", "git push --force-with-lease origin a",
                        "cd x && git push -fu origin a"):
            self.assertIn("강제 push", self.check(command), command)

    def test_deleting_a_branch_the_build_names_is_blocked(self) -> None:
        for command in ("git push origin --delete claude/after-build", "git push origin :claude/after-build",
                        "git push -d origin refs/heads/claude/after-build"):
            self.assertIn("Tools/Build/job.txt", self.check(command), command)
        self.assertIn("기본 분기", self.check("git push origin --delete main"))
        self.assertEqual(self.check("git push origin --delete claude/old-work"), "")
        self.assertEqual(self.check("git push origin --delete claude/after"), "", "이름 일부만 같은 분기")

    def test_main_push_needs_a_full_pass_of_that_content(self) -> None:
        for command in ("git push origin main", "git push origin HEAD:main", "git push", "git -C . push origin claude/x:refs/heads/main"):
            if "claude/x" in command:
                git(self.repo, "branch", "claude/x")
            self.assertIn("전체 시험 기록이 없습니다", self.check(command), command)
        batch.remember_full(self.repo, self.repo, "HEAD", BATCH, 3)
        self.assertEqual(self.check("git push origin main"), "")
        (self.repo / "README.md").write_text("문서만", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "문서")
        self.assertEqual(self.check("git push origin HEAD:main"), "", "시험하는 폴더가 같으면 같은 기록")
        (self.repo / "Code" / "a.cs").write_text("2", encoding="utf-8")
        git(self.repo, "commit", "-qam", "코드")
        self.assertNotEqual(self.check("git push origin main"), "")
        self.assertEqual(self.check("git push origin main:claude/x"), "", "다른 분기로는 그냥")

    def test_branch_and_worktree_force_are_blocked(self) -> None:
        for command in ("git branch -D a", "git branch -dF a".replace("F", "f"), "git branch --delete --force a"):
            self.assertIn("branch -D", self.check(command), command)
        self.assertIn("worktree remove --force", self.check("git worktree remove --force ../x"))
        self.assertEqual(self.check("git branch -d a"), "")
        self.assertEqual(self.check("git worktree remove ../x"), "")

    def test_recursive_delete_outside_or_big_is_blocked(self) -> None:
        self.assertIn("밖", self.check(f'rm -rf "{self.outside.as_posix()}"'))
        self.assertIn("밖", self.check(f"Remove-Item -Recurse -Force {self.outside}"))
        self.assertIn("저장소 자체", self.check("rm -rf ."))
        self.assertIn("저장소 자체", self.check(f"cd {self.repo.as_posix()}/Code && rm -rf .."))
        self.assertIn("git 기록", self.check("rm -rf .git"))
        self.assertIn("5개 넘게", self.check("rm -rf Big"))
        self.assertIn("풀 수 없습니다", self.check("rm -rf $NOT_SET_ANYWHERE_123/x"))
        self.assertEqual(self.check("rm -rf Code"), "")
        self.assertEqual(self.check(f"rm -f {self.outside.as_posix()}/a.txt"), "", "폴더째가 아니면 그냥")
        (self.base / "scratch" / "x").mkdir(parents=True)
        self.assertEqual(self.check(f'rm -rf "{(self.base / "scratch" / "x").as_posix()}"'), "", "임시 폴더는 지워도 됨")

    def test_never_touch_folder_is_blocked_whatever_the_command(self) -> None:
        for command in (f"rm -rf {self.never.as_posix()}/Assets", f"git -C {self.never} reset --hard", f"cd {self.never} && rm a.txt",
                        f"mv {self.never.as_posix()} x"):
            self.assertIn("건드리지 않는", self.check(command), command)
        self.assertEqual(self.check(f"ls {self.never.as_posix()}"), "")

    def test_ordinary_commands_pass(self) -> None:
        for command in ("git status", "git push origin claude/work", "git commit -m 'git push --force 금지'", "rm a.txt", "ls -la",
                        'grep -rn "rm -rf" docs', "git push -u origin claude/work"):
            self.assertEqual(self.check(command), "", command)

    def test_hook_exits_two_with_a_reason(self) -> None:
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push --force"}, "cwd": str(self.repo)})
        done = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "danger_guard.py")], input=event.encode("utf-8"), capture_output=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("강제 push", done.stderr.decode("utf-8"))
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": str(self.repo)})
        done = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "danger_guard.py")], input=event.encode("utf-8"), capture_output=True)
        self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
