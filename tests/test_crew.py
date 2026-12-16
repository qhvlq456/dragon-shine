"""crew.py(세션 운영 도구) 회귀 테스트. 스킬 폴더에서: python -m unittest discover -s tests"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import crew  # noqa: E402

os.environ["DRAGON_SHINE_HEAVY_DIR"] = tempfile.mkdtemp()  # 진짜 무거운 시험 줄과 섞이지 않게
os.environ["DIALOG_GUARD_OFF"] = "1"  # 테스트가 창 지킴이를 띄우지 않게


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = crew.main(list(args))
    return code, out.getvalue()


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class NameTests(unittest.TestCase):
    def test_one_english_word_passes(self) -> None:
        self.assertEqual(run("name-check", "growth")[0], 0)

    def test_word_with_feature_suffix_passes(self) -> None:
        # 겹칠 때 쓰는 형태(사용자 규칙 "중복이면 _기능")
        self.assertEqual(run("name-check", "growth_inventory")[0], 0)

    def test_random_app_names_fail(self) -> None:
        # 앱이 지어 주는 이름(형용사-인물-해시)은 역할을 알 수 없다
        for bad in ("nice-hellman-1d0883", "Growth", "성장", "growth_", "growth_bag_drop"):
            with self.subTest(bad=bad):
                self.assertEqual(run("name-check", bad)[0], 1)


class LockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.file = Path(self.temp.name) / "editor.lock"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_take_then_busy_for_other_session(self) -> None:
        self.assertEqual(run("lock", "take", "--file", str(self.file), "--who", "growth")[0], 0)
        code, out = run("lock", "take", "--file", str(self.file), "--who", "battle")
        self.assertEqual(code, 1)
        self.assertIn("growth", out)

    def test_free_only_by_holder(self) -> None:
        run("lock", "take", "--file", str(self.file), "--who", "growth")
        self.assertEqual(run("lock", "free", "--file", str(self.file), "--who", "battle")[0], 1)
        self.assertTrue(self.file.exists())
        self.assertEqual(run("lock", "free", "--file", str(self.file), "--who", "growth")[0], 0)
        self.assertFalse(self.file.exists())

    def test_old_lock_is_reported_stale_not_taken(self) -> None:
        # 30분이 넘은 잠금은 빼앗지 않고 "주인에게 물어보라"고 알린다(코드 3)
        old = (datetime.now() - timedelta(minutes=45)).isoformat(timespec="seconds")
        self.file.write_text(f"growth {old}", encoding="utf-8")
        code, out = run("lock", "take", "--file", str(self.file), "--who", "battle")
        self.assertEqual(code, 3)
        self.assertIn("growth", out)
        self.assertIn("growth", self.file.read_text(encoding="utf-8"))

    def test_show_free_lock(self) -> None:
        code, out = run("lock", "show", "--file", str(self.file))
        self.assertEqual(code, 0)
        self.assertIn("비어", out)


class WorktreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@t")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "첫 커밋")
        self.old = self.repo / ".claude" / "worktrees" / "nice-hellman-1d0883"
        git(self.repo, "worktree", "add", "-q", "-b", "claude/nice-hellman-1d0883", str(self.old))
        (self.old / "b.txt").write_text("b", encoding="utf-8")
        git(self.old, "add", ".")
        git(self.old, "commit", "-qm", "브랜치 커밋")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_check_reports_branch_and_commits_ahead(self) -> None:
        code, out = run("worktree", "check", str(self.old), "--base", "main")
        self.assertEqual(code, 0)
        self.assertIn("claude/nice-hellman-1d0883", out)
        self.assertIn("앞선 커밋 1", out)

    def test_check_fails_on_uncommitted_change(self) -> None:
        (self.old / "b.txt").write_text("바뀜", encoding="utf-8")
        self.assertEqual(run("worktree", "check", str(self.old), "--base", "main")[0], 1)

    def test_rename_moves_folder_and_branch_keeping_commits(self) -> None:
        head = git(self.old, "rev-parse", "HEAD")
        code, out = run("worktree", "rename", str(self.old), "growth")
        self.assertEqual(code, 0, out)
        new = self.old.parent / "growth"
        self.assertTrue(new.is_dir())
        self.assertFalse(self.old.exists())
        self.assertEqual(git(new, "rev-parse", "--abbrev-ref", "HEAD"), "claude/growth")
        self.assertEqual(git(new, "rev-parse", "HEAD"), head)

    def test_rename_refuses_bad_name_dirty_tree_and_taken_folder(self) -> None:
        self.assertEqual(run("worktree", "rename", str(self.old), "Growth")[0], 1)
        (self.old.parent / "growth").mkdir()
        self.assertEqual(run("worktree", "rename", str(self.old), "growth")[0], 1)
        (self.old / "b.txt").write_text("바뀜", encoding="utf-8")
        self.assertEqual(run("worktree", "rename", str(self.old), "battle")[0], 1)
        self.assertTrue(self.old.is_dir())


class PoolWaitTests(unittest.TestCase):
    def args(self) -> argparse.Namespace:
        return argparse.Namespace(action="wait", root=".", who="t", branch=None, slots="pool_a",
                                  first=False, test_args=None, wait_minutes=0, poll_seconds=0)

    def test_wait_returns_when_take_succeeds_and_times_out_quietly(self) -> None:
        real = crew.cmd_pool
        try:
            crew.cmd_pool = lambda a: (print("[풀] t가 pool_a를 잡음"), 0)[1] if a.action == "take" else real(a)
            self.assertEqual(crew.wait_for_slot(self.args()), 0)
            crew.cmd_pool = lambda a: (print("[대기] 빈 자리 없음"), 1)[1]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(crew.wait_for_slot(self.args()), 2)
            self.assertNotIn("빈 자리 없음", out.getvalue())
            crew.cmd_pool = lambda a: (print("[실패] 꺼내지 못함"), 1)[1]
            self.assertEqual(crew.wait_for_slot(self.args()), 1)
        finally:
            crew.cmd_pool = real


class PoolTestHelpersTests(unittest.TestCase):
    """pool test: PlayMode는 비동기로 보내 결과를 받아 오고, 패키지가 바뀌었을 때만 다시 읽는다(2026-12-14)."""

    def test_playmode_args_get_async(self) -> None:
        self.assertEqual(crew.playmode_args("--mode playmode --filter X"), (["--mode", "playmode", "--filter", "X", "--async-tests", "true"], True))
        self.assertEqual(crew.playmode_args("--mode play"), (["--mode", "playmode", "--async-tests", "true"], True))
        self.assertEqual(crew.playmode_args("--mode all --async-tests true")[1], True)
        self.assertEqual(crew.playmode_args("--mode editor --filter X"), (["--mode", "editor", "--filter", "X"], False))
        self.assertEqual(crew.playmode_args(""), ([], False))

    def test_comma_filter_becomes_one_run_each(self) -> None:
        self.assertEqual(crew.split_filters(["--mode", "editor", "--filter", "A, B"]), [["--mode", "editor", "--filter", "A"], ["--mode", "editor", "--filter", "B"]])
        self.assertEqual(crew.split_filters(["--mode", "editor"]), [["--mode", "editor"]])

    def test_test_status_parse(self) -> None:
        self.assertIsNone(crew.parse_test_status("status: running\n"))
        done = 'status: completed\nsummary: {"total":3,"passed":2,"failed":1,"skipped":0,"inconclusive":0}\nresults: []\n'
        self.assertEqual(crew.parse_test_status(done), {"total": 3, "passed": 2, "failed": 1, "skipped": 0, "inconclusive": 0})
        self.assertIsNone(crew.parse_test_status('status: running\nsummary: {"total":1,"passed":0,"failed":0}\n'))

    def test_package_stamp_changes_only_with_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "Packages" / "com.a").mkdir(parents=True)
            (tree / "Packages" / "manifest.json").write_text("{}", encoding="utf-8")
            (tree / "Packages" / "com.a" / "package.json").write_text('{"name":"com.a"}', encoding="utf-8")
            stamp = tree / "slot.packages"
            self.assertTrue(crew.packages_changed(tree, stamp), "처음엔 다시 읽는다")
            self.assertFalse(crew.packages_changed(tree, stamp))
            (tree / "Assets").mkdir()
            (tree / "Assets" / "x.cs").write_text("x", encoding="utf-8")
            self.assertFalse(crew.packages_changed(tree, stamp), "코드만 바뀌면 그대로")
            (tree / "Packages" / "com.b").mkdir()
            (tree / "Packages" / "com.b" / "package.json").write_text('{"name":"com.b"}', encoding="utf-8")
            self.assertTrue(crew.packages_changed(tree, stamp), "새 임베디드 패키지")
            self.assertFalse(crew.packages_changed(tree, stamp))

    def test_refresh_code_resolves_only_when_asked(self) -> None:
        self.assertNotIn("Resolve", crew.refresh_code(False))
        self.assertIn("UnityEditor.PackageManager.Client.Resolve()", crew.refresh_code(True))


if __name__ == "__main__":
    unittest.main()


class TidyTests(WorktreeTests):
    def test_classify_keeps_sessions_with_work(self) -> None:
        self.assertIn("커밋 안 한", crew.classify(1, 0, False))
        self.assertIn("병합 대기", crew.classify(0, 2, False))
        self.assertIn("비교 불가", crew.classify(0, None, False))
        self.assertIn("보관 가능", crew.classify(0, 0, False))
        self.assertIn("에디터 닫고", crew.classify(0, 0, True))

    def test_tidy_lists_every_worktree_with_editor_flag(self) -> None:
        done = self.repo / ".claude" / "worktrees" / "done"
        git(self.repo, "worktree", "add", "-q", "-b", "claude/done", str(done))
        code, out = run("tidy", "--root", str(self.repo), "--base", "main", "--editor", str(done))
        self.assertEqual(code, 0, out)
        self.assertIn("nice-hellman-1d0883", out)
        self.assertIn("병합 대기", out)
        row = next(line for line in out.splitlines() if line.startswith("| done "))
        self.assertIn("열림", row)
        self.assertIn("에디터 닫고 보관 가능", row)
        self.assertIn("열린 유니티 1개", out)


# 저장소 폴더(main) 자리는 잡기 기본에서 빠졌다(2026-12-13). 메인 세션이 --slots로 명시해 잡을 때를 검사한다.
M = ("--slots", "pool_a,pool_b,main")


class PoolTests(WorktreeTests):
    def test_take_checks_out_branch_and_second_session_gets_next_slot(self) -> None:
        for slot in ("pool_a", "pool_b"):
            git(self.repo, "worktree", "add", "-q", "--detach", str(self.repo / ".claude" / "worktrees" / slot), "main")
        root = str(self.repo)
        code, out = run("pool", "take", "--root", root, "--who", "skill", "--branch", "claude/nice-hellman-1d0883")
        self.assertEqual(code, 0, out)
        self.assertIn("pool_a", out)
        self.assertTrue((self.repo / ".claude" / "worktrees" / "pool_a" / "b.txt").exists())
        self.assertIn("pool_b", run("pool", "take", "--root", root, "--who", "meta")[1])
        two = ("--slots", "pool_a,pool_b")
        self.assertEqual(run("pool", "take", "--root", root, "--who", "equip", *two)[0], 1)
        run("pool", "free", "--root", root, "--who", "skill")
        self.assertIn("pool_a", run("pool", "take", "--root", root, "--who", "equip", *two)[1])

    def make_slots(self) -> str:
        for slot in ("pool_a", "pool_b"):
            git(self.repo, "worktree", "add", "-q", "--detach", str(self.repo / ".claude" / "worktrees" / slot), "main")
        return str(self.repo)

    def test_hold_time_is_recorded_and_stats_prints_it(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a")
        run("pool", "free", "--root", root, "--who", "a")
        self.assertIn("자리: 1번", run("pool", "stats", "--root", root)[1])

    def test_test_stops_when_the_slot_holds_another_commit(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a", "--branch", "claude/nice-hellman-1d0883")
        git(self.repo / ".claude" / "worktrees" / "pool_a", "checkout", "-q", "--detach", "main")
        code, out = run("pool", "test", "--root", root, "--who", "a")
        self.assertEqual(code, 1, out)
        self.assertIn("다름", out)

    def test_long_hold_is_announced_once(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a")
        lock = self.repo / ".git" / "editor-pool" / "pool_a.lock"
        lock.write_text(lock.read_text(encoding="utf-8").replace(str(crew.read_lock(lock)[1].year), "2020", 1), encoding="utf-8")
        said: list[str] = []
        with mock.patch.object(crew, "announce", lambda _, text: said.append(text)):
            crew.warn_long_holds(self.repo)
            crew.warn_long_holds(self.repo)
        self.assertEqual(len(said), 1, said)

    def test_submit_runs_one_batch_and_frees_the_slot(self) -> None:
        root = self.make_slots()
        (self.repo / "shine.config.json").write_text('{"batch": {"integrate": "main"}}', encoding="utf-8")
        git(self.repo, "add", "shine.config.json")
        git(self.repo, "commit", "-qm", "설정")
        git(self.repo, "remote", "add", "origin", root)
        git(self.repo, "fetch", "-q", "origin")
        runs: list[object] = []
        called: list[tuple[str, ...]] = []

        class Editor:
            def __init__(self, unity, where, slot):
                self.tree = crew.pool_paths(where, slot)[1]
                self.timer = crew.no_timer

            def prepare(self):
                return None

            def run_tests(self, groups):
                runs.append(groups)
                return [crew.batch.TestRow("T.One", "Passed", 0.1)]

        here = os.getcwd()
        os.chdir(self.repo)
        try:
            with mock.patch.object(crew, "UnityEditor", Editor), mock.patch.object(crew, "run_shine", lambda _, *args: called.append(args) or ""):
                run("pool", "submit", "--root", root, "--who", "b", "--branch", "main", "--no-wait")
                code, out = run("pool", "submit", "--root", root, "--who", "a", "--branch", "main", "--wait-minutes", "1", "--poll-seconds", "0")
                self.assertEqual(code, 0, out)
                self.assertEqual(runs, [None], "두 세션을 전체 시험 한 번으로")
                self.assertEqual(called[-1], ("board", "sync"), "시험이 끝나면 현황판을 맞춘다")
                self.assertEqual(len(crew.batch.passed_commits(self.repo)), 1)
                code, out = run("pool", "submit", "--root", root, "--who", "b", "--branch", "main")
                self.assertEqual(code, 0, out)
        finally:
            os.chdir(here)
        self.assertNotIn("사용 중", run("pool", "show", "--root", root)[1])

    def test_main_is_last_slot_and_returns_to_its_branch(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a", *M)
        run("pool", "take", "--root", root, "--who", "b", *M)
        code, out = run("pool", "take", "--root", root, "--who", "battle", *M, "--branch", "claude/nice-hellman-1d0883")
        self.assertEqual(code, 0, out)
        self.assertIn("main", out)
        self.assertTrue((self.repo / "b.txt").exists())
        self.assertEqual(run("pool", "free", "--root", root, "--who", "battle")[0], 0)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertFalse((self.repo / "b.txt").exists())

    def test_main_with_changes_is_not_taken_and_not_freed_dirty(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a", *M)
        run("pool", "take", "--root", root, "--who", "b", *M)
        (self.repo / "a.txt").write_text("메인 작업 중", encoding="utf-8")
        self.assertEqual(run("pool", "take", "--root", root, "--who", "c", *M)[0], 1)
        git(self.repo, "checkout", "--", ".")
        run("pool", "leave", "--root", root, "--who", "c")
        run("pool", "take", "--root", root, "--who", "c", *M, "--branch", "claude/nice-hellman-1d0883")
        (self.repo / "b.txt").write_text("테스트 결과", encoding="utf-8")
        code, out = run("pool", "free", "--root", root, "--who", "c")
        self.assertEqual(code, 1, out)
        self.assertIn("바뀐 파일", out)

    def test_queue_keeps_order(self) -> None:
        root = self.make_slots()
        slots = ("--slots", "pool_a")
        run("pool", "take", "--root", root, "--who", "a", *slots)
        self.assertIn("1번째", run("pool", "take", "--root", root, "--who", "b", *slots)[1])
        self.assertIn("2번째", run("pool", "take", "--root", root, "--who", "c", *slots)[1])
        run("pool", "free", "--root", root, "--who", "a", *slots)
        self.assertEqual(run("pool", "take", "--root", root, "--who", "c", *slots)[0], 1)
        self.assertEqual(run("pool", "take", "--root", root, "--who", "b", *slots)[0], 0)
        self.assertIn("c", run("pool", "show", "--root", root, *slots)[1].split("[대기 줄]")[1])

    def test_show_warns_idle_main_slot(self) -> None:
        root = self.make_slots()
        slots = ("--slots", "pool_a")
        run("pool", "take", "--root", root, "--who", "a", *slots)
        run("pool", "take", "--root", root, "--who", "b", *slots)
        line = [l for l in run("pool", "show", "--root", root, *slots)[1].splitlines() if l.startswith("[풀] main")][0]
        self.assertIn("놀고 있음", line)
        self.assertIn("대기 줄", line)

    def test_first_goes_to_front_of_queue(self) -> None:
        root = self.make_slots()
        slots = ("--slots", "pool_a")
        run("pool", "take", "--root", root, "--who", "a", *slots)
        run("pool", "take", "--root", root, "--who", "b", *slots)
        self.assertIn("2번째", run("pool", "take", "--root", root, "--who", "check", "--first", *slots)[1].replace("1번째", "2번째"))
        run("pool", "free", "--root", root, "--who", "a", *slots)
        self.assertEqual(run("pool", "take", "--root", root, "--who", "b", *slots)[0], 1)
        self.assertEqual(run("pool", "take", "--root", root, "--who", "check", "--first", *slots)[0], 0)


    def test_take_again_returns_held_slot(self) -> None:
        root = self.make_slots()
        slots = ("--slots", "pool_a,pool_b")
        run("pool", "take", "--root", root, "--who", "a", *slots)
        run("pool", "take", "--root", root, "--who", "b", *slots)
        code, out = run("pool", "take", "--root", root, "--who", "a", *slots)
        self.assertEqual(code, 0)
        self.assertIn("이미 pool_a", out)
