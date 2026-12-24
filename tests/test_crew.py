"""crew.py(세션 운영 도구) 회귀 테스트. 스킬 폴더에서: python -m unittest discover -s tests"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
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

import batch  # noqa: E402
import crew  # noqa: E402
import editor_stall  # noqa: E402
import gitcmd  # noqa: E402
import lock_file  # noqa: E402
import memory  # noqa: E402
import pool_files  # noqa: E402
import pool_take  # noqa: E402
import pool_test  # noqa: E402
import precheck  # noqa: E402
import settings  # noqa: E402
import tell  # noqa: E402
import tidy  # noqa: E402
import unity_editor  # noqa: E402

os.environ["DRAGON_SHINE_HEAVY_DIR"] = tempfile.mkdtemp()  # 진짜 무거운 시험 줄과 섞이지 않게
os.environ["DIALOG_GUARD_OFF"] = "1"  # 테스트가 창 지킴이를 띄우지 않게


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = crew.main(list(args))
    return code, out.getvalue()


def git(cwd: Path, *args: str) -> str:
    return gitcmd.must(cwd, *args)


class ImportTests(unittest.TestCase):
    def test_every_script_imports_on_its_own(self) -> None:
        """서로 물려 부르면 먼저 부른 순서에 따라 떨어진다. 하나씩 새로 띄워 확인한다."""
        scripts = Path(crew.__file__).resolve().parent
        for module in sorted(path.stem for path in scripts.glob("*.py")):
            with self.subTest(module):
                done = subprocess.run([sys.executable, "-c", f"import {module}"], cwd=scripts, capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(done.returncode, 0, done.stderr)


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

    def test_branch_name_tells_the_work(self) -> None:
        for good in ("claude/art-archer-pose", "claude/batch-lead_external", "claude/m3-integrate", "claude/stage-1-view"):
            with self.subTest(good=good):
                self.assertEqual(run("name-check", good)[0], 0)
        for bad in ("claude/art-b43ac8-swamp", "claude/balance-fe3b8b", "claude/nice-hellman-1d0883", "claude/build-2300", "claude/성장"):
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
        return argparse.Namespace(action="wait", root=".", who="t", branch=None, slots="main",
                                  first=False, test_args=None, wait_minutes=0, poll_seconds=0)

    def test_wait_returns_when_take_succeeds_and_times_out_quietly(self) -> None:
        real = pool_take.take_pool
        try:
            pool_take.take_pool = lambda *_: (print("[풀] t가 pool_a를 잡음"), (0, "pool_a"))[1]
            self.assertEqual(pool_take.wait_for_slot(self.args()), 0)
            pool_take.take_pool = lambda *_: (print("[대기] 빈 자리 없음"), (1, ""))[1]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(pool_take.wait_for_slot(self.args()), 2)
            self.assertNotIn("빈 자리 없음", out.getvalue())
            pool_take.take_pool = lambda *_: (print("[실패] 꺼내지 못함"), (1, ""))[1]
            self.assertEqual(pool_take.wait_for_slot(self.args()), 1)
        finally:
            pool_take.take_pool = real


class PoolTestHelpersTests(unittest.TestCase):
    """pool test: PlayMode는 비동기로 보내 결과를 받아 오고, 패키지가 바뀌었을 때만 다시 읽는다(2026-12-14)."""

    def test_playmode_args_get_async(self) -> None:
        self.assertEqual(pool_test.playmode_args("--mode playmode --filter X"), (["--mode", "playmode", "--filter", "X", "--async-tests", "true"], True))
        self.assertEqual(pool_test.playmode_args("--mode play"), (["--mode", "playmode", "--async-tests", "true"], True))
        self.assertEqual(pool_test.playmode_args("--mode all --async-tests true")[1], True)
        self.assertEqual(pool_test.playmode_args("--mode editor --filter X"), (["--mode", "editor", "--filter", "X"], False))
        self.assertEqual(pool_test.playmode_args(""), ([], False))

    def test_comma_filter_becomes_one_run_each(self) -> None:
        self.assertEqual(pool_test.split_filters(["--mode", "editor", "--filter", "A, B"]), [["--mode", "editor", "--filter", "A"], ["--mode", "editor", "--filter", "B"]])
        self.assertEqual(pool_test.split_filters(["--mode", "editor"]), [["--mode", "editor"]])
        # 12-24: ;·|로 이으면 이름 하나로 넘어가 0개가 돌았다 — 쉼표처럼 나눈다
        self.assertEqual(pool_test.split_filters(["--filter", "A;B|C"]), [["--filter", "A"], ["--filter", "B"], ["--filter", "C"]])

    def test_no_test_ran_is_a_failure(self) -> None:
        done = 'status: completed\nsummary: {"total":0,"passed":0,"failed":0,"skipped":0,"inconclusive":0}\nresults: []\n'
        with mock.patch.object(unity_editor, "answer", return_value=done), mock.patch.object(unity_editor.time, "sleep"):
            self.assertEqual(unity_editor.wait_test_status("unity", Path(".")), 1)

    def test_failed_of_turns_last_failures_into_test_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = batch.Submission("lead", "fix", "abc")
            batch.remember(root, sub, batch.Outcome("실패", "", [("A.B(1)", "x"), ("[PlayMode] P.C", "y")], stage="EditMode"))
            self.assertEqual(pool_test.failed_args(root, "lead"), ["--mode editmode --filter 'A.B(1)'", "--mode playmode --filter P.C"])
            batch.remember(root, sub, batch.Outcome("통과", ""))
            self.assertEqual(pool_test.failed_args(root, "lead"), [], "마지막이 통과면 다시 돌 것 없음")

    def test_watch_stops_a_quiet_test_wait(self) -> None:
        running = "status: running\n"
        with mock.patch.object(unity_editor, "answer", return_value=running), mock.patch.object(unity_editor.time, "sleep"), \
                unity_editor.watching(lambda: "Editor.log 10분 조용·응답 없음"):
            with self.assertRaises(editor_stall.Stalled):
                unity_editor.wait_test_status("unity", Path("."))

    def test_empty_failure_message_gets_log_tail(self) -> None:
        rows = unity_editor.parse_rows("Failed\t1\tA.B\t\t\nPassed\t1\tA.C\t\t\n", lambda: "끝 줄")
        self.assertEqual(rows[0].message, "(실패 문구 없음) 에디터 로그 끝: 끝 줄")
        self.assertEqual(rows[1].message, "")

    def test_test_status_parse(self) -> None:
        self.assertIsNone(unity_editor.parse_test_status("status: running\n"))
        done = 'status: completed\nsummary: {"total":3,"passed":2,"failed":1,"skipped":0,"inconclusive":0}\nresults: []\n'
        self.assertEqual(unity_editor.parse_test_status(done), {"total": 3, "passed": 2, "failed": 1, "skipped": 0, "inconclusive": 0})
        self.assertIsNone(unity_editor.parse_test_status('status: running\nsummary: {"total":1,"passed":0,"failed":0}\n'))

    def test_package_stamp_changes_only_with_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "Packages" / "com.a").mkdir(parents=True)
            (tree / "Packages" / "manifest.json").write_text("{}", encoding="utf-8")
            (tree / "Packages" / "com.a" / "package.json").write_text('{"name":"com.a"}', encoding="utf-8")
            stamp = tree / "slot.packages"
            self.assertTrue(unity_editor.packages_changed(tree, stamp), "처음엔 다시 읽는다")
            self.assertFalse(unity_editor.packages_changed(tree, stamp))
            (tree / "Assets").mkdir()
            (tree / "Assets" / "x.cs").write_text("x", encoding="utf-8")
            self.assertFalse(unity_editor.packages_changed(tree, stamp), "코드만 바뀌면 그대로")
            (tree / "Packages" / "com.b").mkdir()
            (tree / "Packages" / "com.b" / "package.json").write_text('{"name":"com.b"}', encoding="utf-8")
            self.assertTrue(unity_editor.packages_changed(tree, stamp), "새 임베디드 패키지")
            self.assertFalse(unity_editor.packages_changed(tree, stamp))

    def test_refresh_code_resolves_only_when_asked(self) -> None:
        self.assertNotIn("Resolve", unity_editor.refresh_code(False))
        self.assertIn("UnityEditor.PackageManager.Client.Resolve()", unity_editor.refresh_code(True))


if __name__ == "__main__":
    unittest.main()


class TidyTests(WorktreeTests):
    def test_classify_keeps_sessions_with_work(self) -> None:
        self.assertIn("커밋 안 한", tidy.classify(1, 0, False))
        self.assertIn("병합 대기", tidy.classify(0, 2, False))
        self.assertIn("비교 불가", tidy.classify(0, None, False))
        self.assertIn("보관 가능", tidy.classify(0, 0, False))
        self.assertIn("에디터 닫고", tidy.classify(0, 0, True))

    def test_tidy_names_unclear_merged_and_repeated_branches(self) -> None:
        git(self.repo, "branch", "claude/old-merged", "main")
        git(self.repo, "branch", "claude/copy-fe3b8b", "claude/nice-hellman-1d0883")
        out = run("tidy", "--root", str(self.repo), "--base", "main", "--editor", "x")[1]
        line = {text.strip().split(" ")[0]: text for text in out.splitlines() if text.startswith("  ")}
        self.assertIn("claude/copy-fe3b8b", line["이름을"])
        self.assertIn("claude/nice-hellman-1d0883", line["이름을"])
        self.assertIn("claude/old-merged", line["합쳐져서"])
        self.assertNotIn("main,", line["합쳐져서"])
        self.assertIn("claude/copy-fe3b8b ⊂ claude/nice-hellman-1d0883", line["다른"])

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

    def test_tidy_skips_signals_without_config(self) -> None:
        out = run("tidy", "--root", str(self.repo), "--base", "main", "--editor", "x", "--ref", "main")[1]
        self.assertNotIn("[정리 신호]", out)

    def test_tidy_signals_compare_with_config_limits(self) -> None:
        remote = Path(self.temp.name) / "remote.git"
        git(Path(self.temp.name), "init", "-q", "--bare", str(remote))
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "branch", "claude/art-done", "main")
        git(self.repo, "branch", "claude/build-2300", "main")
        git(self.repo, "push", "-q", "origin", "main", "claude/art-done", "claude/build-2300", "claude/nice-hellman-1d0883")
        docs = self.repo / "docs"
        (docs / "qa").mkdir(parents=True)
        for name in ("2026-12-01-a.md", "2026-12-02-b.md", "2026-12-03-c.md", "notes.md"):
            (docs / "qa" / name).write_text("x", encoding="utf-8")
        (docs / "DECISIONS.md").write_text("\n".join(["줄"] * 5), encoding="utf-8")
        (docs / "lead.md").write_text("| 대장 | 일 |\n|---|---|\n| 아트 `lead_art` | 그림 |\n", encoding="utf-8")
        (self.repo / "Jenkinsfile").write_text("branch: claude/build-2300", encoding="utf-8")
        (docs / "shine.config.json").write_text(json.dumps({
            "board": {"leads": "docs/lead.md"}, "editors": {"pool": 1},
            "tidy": {"decisions": "docs/DECISIONS.md", "decisionsMaxLines": 3, "reports": "docs/qa", "reportsMax": 5}}), encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "설정")
        out = run("tidy", "--root", str(self.repo), "--base", "main", "--editor", "x", "--ref", "main")[1]
        signal = out[out.index("[정리 신호]"):]
        self.assertIn("워크트리 2개 / 3개(본체 1 + 대장 1 + 통합 0 + 풀 1)", signal)
        self.assertIn("다 들어간 것 1개: origin/claude/art-done", signal)
        self.assertIn("남길 것: origin/claude/build-2300", signal, "빌드 설정이 이름으로 가리키는 분기는 지울 후보가 아니다")
        self.assertNotIn("nice-hellman", signal)
        self.assertIn("5줄 / 3줄 — 넘음", signal)
        self.assertIn("날짜 보고 docs/qa 3개 / 5개", signal)
        self.assertNotIn("3개 / 5개 — 넘음", signal)
        extra = self.repo / ".claude" / "worktrees" / "scratch"
        git(self.repo, "worktree", "add", "-q", "-b", "claude/scratch-note", str(extra))
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.repo / ".claude" / "worktrees" / "pool_a"))
        out = run("tidy", "--root", str(self.repo), "--base", "main", "--editor", "x", "--ref", "main")[1]
        self.assertIn("워크트리 4개 / 3개", out)
        self.assertIn("설정 밖 nice-hellman-1d0883, scratch", out)


# 저장소 폴더(main) 자리는 잡기 기본에서 빠졌다(2026-12-13). 메인 세션이 --slots로 명시해 잡을 때를 검사한다.
M = ("--slots", "pool_a,pool_b,main")


class PoolTests(WorktreeTests):
    def test_take_checks_out_branch_and_second_session_gets_next_slot(self) -> None:
        root = self.make_slots()
        code, out = run("pool", "take", "--root", root, "--who", "skill", "--branch", "claude/nice-hellman-1d0883")
        self.assertEqual(code, 0, out)
        self.assertIn("pool_a", out)
        self.assertTrue((self.repo / ".claude" / "worktrees" / "pool_a" / "b.txt").exists())
        self.assertIn("pool_b", run("pool", "take", "--root", root, "--who", "meta")[1])
        two = ("--slots", "pool_a,pool_b")
        self.assertEqual(run("pool", "take", "--root", root, "--who", "equip", *two)[0], 1)
        run("pool", "free", "--root", root, "--who", "skill")
        self.assertIn("pool_a", run("pool", "take", "--root", root, "--who", "equip", *two)[1])

    def setting(self, **sections) -> None:
        """본체가 꺼낸 커밋에 설정을 적는다(통합 분기를 쓰지 않는 프로젝트)."""
        (self.repo / "shine.config.json").write_text(json.dumps(sections), encoding="utf-8")
        git(self.repo, "add", "shine.config.json")
        git(self.repo, "commit", "-qm", "설정")

    def make_slots(self) -> str:
        self.setting(editors={"pool": 2})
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
        lock.write_text(lock.read_text(encoding="utf-8").replace(str(lock_file.read(lock)[1].year), "2020", 1), encoding="utf-8")
        said: list[str] = []
        with mock.patch.object(tell, "announce", lambda _, text: said.append(text)):
            pool_take.warn_long_holds(self.repo)
            pool_take.warn_long_holds(self.repo)
        self.assertEqual(len(said), 1, said)

    def test_submit_runs_one_batch_and_frees_the_slot(self) -> None:
        root = self.make_slots()
        self.setting(batch={"integrate": "main"}, editors={"pool": 2, "restartAboveGB": 0})  # 진짜 unity status를 부르지 않게
        git(self.repo, "remote", "add", "origin", root)
        git(self.repo, "fetch", "-q", "origin")
        runs: list[object] = []
        called: list[tuple[str, ...]] = []

        class Editor:
            def __init__(self, unity, where, slot):
                self.tree = pool_files.pool_paths(where, slot)[1]
                self.timer = unity_editor.no_timer

            def prepare(self):
                return None

            def run_tests(self, groups):
                runs.append(groups)
                return [batch.TestRow("T.One", "Passed", 0.1)]

        here = os.getcwd()
        os.chdir(self.repo)
        try:
            with mock.patch.object(unity_editor, "UnityEditor", Editor), mock.patch.object(tell, "run_shine", lambda _, *args: called.append(args) or ""):
                run("pool", "submit", "--root", root, "--who", "b", "--branch", "main", "--no-wait")
                code, out = run("pool", "submit", "--root", root, "--who", "a", "--branch", "main", "--wait-minutes", "1", "--poll-seconds", "0")
                self.assertEqual(code, 0, out)
                self.assertEqual(runs, [None], "두 세션을 전체 시험 한 번으로")
                self.assertEqual(called[-1], ("board", "sync"), "시험이 끝나면 현황판을 맞춘다")
                self.assertEqual(len(batch.passed_commits(self.repo)), 1)
                code, out = run("pool", "submit", "--root", root, "--who", "b", "--branch", "main")
                self.assertEqual(code, 0, out)
        finally:
            os.chdir(here)
        self.assertNotIn("사용 중", run("pool", "show", "--root", root)[1])

    @contextlib.contextmanager
    def batches(self, free_gb: float = 99, **editors):
        """묶음을 돌릴 준비. 돌려주는 during에 할 일을 넣으면 그 이름의 묶음이 시험을 도는 도중에 부른다. runs = 시험이 돈 자리."""
        root = self.make_slots()
        # 다시 켜기(restartAboveGB)는 끈다: 켜 두면 묶음 끝마다 진짜 unity status를 불러 PC에 도는 에디터에 따라 느려진다(test_editor_memory가 따로 봄)
        self.setting(batch={"integrate": "main"}, editors={"pool": 2, "restartAboveGB": 0, **editors})
        git(self.repo, "remote", "add", "origin", root)
        during, runs = {}, []

        class Editor:
            def __init__(self, unity, where, slot):
                self.slot, self.tree, self.timer = slot, pool_files.pool_paths(where, slot)[1], unity_editor.no_timer

            def prepare(self):
                return None

            def run_tests(self, groups):
                runs.append(self.slot)
                for who in [path.stem for path in batch.batch_dir(Path(root), "running", self.slot).glob("*.json")]:
                    during.pop(who, lambda: None)()
                return [batch.TestRow("T.One", "Passed", 0.1)]

        def submit(who: str, minutes: str = "1") -> tuple[int, str]:
            name = f"claude/{who}"
            if not git(self.repo, "branch", "--list", name):
                git(self.repo, "branch", name, "main")
                tree = self.repo.parent / f"tree_{who}"
                git(self.repo, "worktree", "add", "-q", str(tree), name)
                (tree / f"새_{who}.txt").write_text(who, encoding="utf-8")
                git(tree, "add", "-A")
                git(tree, "commit", "-qm", who)
            return run("pool", "submit", "--root", root, "--who", who, "--branch", name, "--wait-minutes", minutes, "--poll-seconds", "0.1")

        here = os.getcwd()
        os.chdir(self.repo)
        try:
            with mock.patch.object(unity_editor, "UnityEditor", Editor), mock.patch.object(tell, "run_shine", lambda *_: ""), \
                    mock.patch.object(memory, "free_gb", lambda: free_gb):
                yield argparse.Namespace(root=root, submit=submit, during=during, runs=runs, show=lambda: run("pool", "show", "--root", root)[1])
        finally:
            os.chdir(here)

    def test_second_batch_starts_in_the_free_slot_while_one_runs(self) -> None:
        with self.batches(minFreeMemoryGb=4) as pool:
            seen = {}

            def both_busy() -> None:
                seen["c"] = pool.submit("c", "0.02")
                seen["show"] = pool.show()

            pool.during["b"] = both_busy
            pool.during["a"] = lambda: seen.update(b=pool.submit("b"), after_b=pool.show())
            code, out = pool.submit("a")
            self.assertEqual((code, seen["b"][0]), (0, 0), out + seen["b"][1])
            self.assertEqual(pool.runs, ["pool_a", "pool_b"], "a가 도는 동안 b가 다른 자리에서 시작해 먼저 끝남")
            self.assertEqual(seen["c"][0], 2, "자리 수만큼만 돈다")
            self.assertIn("[묶음 도는 중] pool_a(a), pool_b(b)", seen["show"])
            self.assertIn("[다음 묶음] c", seen["show"])
            self.assertIn("[묶음 도는 중] pool_a(a)\n", seen["after_b"], "b가 끝나도 도는 a는 그대로")
            refs = {word for text in (out, seen["b"][1]) for word in text.split() if word.startswith("batch/")}
            self.assertEqual(len(refs), 2, "같은 초에 끝나도 결과 분기가 섞이지 않음")
            self.assertEqual(pool.submit("c")[0], 0)
            self.assertNotIn("사용 중", pool.show())

    def test_second_batch_waits_and_says_why_when_memory_is_short(self) -> None:
        for editors, why in (({"minFreeMemoryGb": 4}, "남은 메모리 3.2GB < 설정 4GB"), ({}, "minFreeMemoryGb")):
            with self.subTest(editors), self.batches(free_gb=3.2, **editors) as pool:
                seen = {}
                pool.during["a"] = lambda: seen.update(b=pool.submit("b", "0.02"), show=pool.show(), other=run("pool", "take", "--root", pool.root, "--who", "x"))
                self.assertEqual(pool.submit("a")[0], 0, "첫 묶음은 메모리와 상관없이 돈다")
                self.assertEqual((seen["b"][0], pool.runs), (2, ["pool_a"]))
                line = next(line for line in seen["show"].splitlines() if line.startswith("[다음 묶음] b"))
                self.assertIn(why, line)
                self.assertEqual(seen["other"][0], 0, "기다리는 묶음이 빈 자리를 막지 않음")
                self.assertEqual(pool.submit("b")[0], 0, "앞 묶음이 끝나면 돈다")
            self.tearDown()
            self.setUp()

    def test_same_session_never_runs_twice_at_once(self) -> None:
        with self.batches(minFreeMemoryGb=4) as pool:
            seen = {}

            def again() -> None:
                git(self.repo.parent / "tree_a", "commit", "-q", "--allow-empty", "-m", "고침")
                seen["again"] = pool.submit("a", "0.02")

            pool.during["a"] = again
            self.assertEqual(pool.submit("a")[0], 0)
            self.assertEqual((seen["again"][0], pool.runs), (2, ["pool_a"]), "앞의 것이 끝난 뒤에 돈다")
            self.assertEqual(pool.submit("a")[0], 0)

    def test_batch_that_died_is_run_again_and_its_slot_is_returned(self) -> None:
        with self.batches(minFreeMemoryGb=4) as pool:
            sha = git(self.repo, "rev-parse", "main")
            batch.put(self.repo, batch.Submission("dead", "main", sha))
            batch.collect(self.repo, "pool_a")
            lock = pool_files.pool_paths(self.repo, "pool_a")[0]
            lock.write_text(f"{pool_files.BATCH_WHO} {datetime.now().isoformat(timespec='seconds')}", encoding="utf-8")
            self.assertEqual(pool.submit("a")[0], 0)
            self.assertEqual(pool.runs, ["pool_a"], "죽은 묶음의 자리를 돌려받아 같이 돌린다")
            self.assertEqual(batch.take_result(self.repo, "dead", sha).status, "통과")

    def test_requests_left_by_a_dead_submit_are_picked_up_by_pool_run(self) -> None:
        with self.batches() as pool:
            sha = git(self.repo, "rev-parse", "main")
            for who in ("dead1", "dead2"):
                batch.put(self.repo, batch.Submission(who, "main", sha))  # 올린 뒤 앱이 다시 켜져 기다림이 끊김
            self.assertIn("⚠⚠ [기다리는 쪽 없음] dead1, dead2", pool.show())
            code, out = run("pool", "run", "--root", pool.root, "--wait-minutes", "1", "--poll-seconds", "0.1")
            self.assertEqual(code, 0, out)
            self.assertEqual(pool.runs, ["pool_a"], "같은 분기·커밋은 한 번만 돈다")
            self.assertIn("같이 받음: dead2←dead1", out)
            for who in ("dead1", "dead2"):
                self.assertEqual(batch.take_result(self.repo, who, sha).status, "통과")
            self.assertIn("이어 돌릴 것이 없음", run("pool", "run", "--root", pool.root)[1])
            self.assertNotIn("기다리는 쪽 없음", pool.show())

    def test_batch_waits_and_says_why_when_every_editor_is_off(self) -> None:
        with self.batches() as pool:
            for slot in ("pool_a", "pool_b"):
                versions = self.repo / ".claude" / "worktrees" / slot / "ProjectSettings"
                versions.mkdir()
                (versions / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.0f1\n", encoding="utf-8")
            code, out = pool.submit("a", "0.02")
            self.assertEqual((code, pool.runs), (2, []), out)
            self.assertIn("에디터가 꺼진 자리에는 묶음을 보내지 않음: pool_a 에디터 꺼짐(Temp/UnityLockfile 없음), pool_b 에디터 꺼짐", out)
            self.assertNotIn("[멈춤]", out)
            self.assertIn("pool_a: 비어 있음 ⚠ 에디터 꺼짐", pool.show())
            lockfile = self.repo / ".claude" / "worktrees" / "pool_b" / "Temp" / "UnityLockfile"
            lockfile.parent.mkdir()
            lockfile.write_text("", encoding="utf-8")
            self.assertEqual(pool.submit("a")[0], 0, "켜진 자리로 간다")
            self.assertEqual(pool.runs, ["pool_b"])

    def test_pool_size_comes_from_settings_and_setup_is_repeatable(self) -> None:
        root = str(self.repo)
        trees = self.repo / ".claude" / "worktrees"
        for size, names in ((1, ["pool_a"]), (2, ["pool_a", "pool_b"]), (3, ["pool_a", "pool_b", "pool_c"])):
            self.setting(editors={"pool": size})
            code, out = run("pool", "setup", "--root", root)
            self.assertEqual(code, 0, out)
            self.assertEqual(out.count("unity open"), 1, "새로 만든 자리만 켜는 명령을 안내")
            self.assertEqual(sorted(t.name for t in trees.glob("pool_*")), names)
            (trees / names[-1] / "내것.txt").write_text("두 번째 setup이 지우면 안 됨", encoding="utf-8")
            code, out = run("pool", "setup", "--root", root)
            self.assertEqual((code, out.count("이미 있음"), out.count("만듦(")), (0, size, 0), out)
            self.assertTrue((trees / names[-1] / "내것.txt").exists())
            taken = [run("pool", "take", "--root", root, "--who", f"s{i}")[0] for i in range(size + 1)]
            self.assertEqual(taken, [0] * size + [1], "개수만큼만 잡힌다")
            run("pool", "leave", "--root", root, "--who", f"s{size}")
            for i in range(size):
                self.assertEqual(run("pool", "free", "--root", root, "--who", f"s{i}")[0], 0)

    def test_slot_without_folder_is_shown_as_not_made_and_never_made_by_taking(self) -> None:
        root = self.make_slots()
        self.setting(editors={"pool": 3})
        missing = self.repo / ".claude" / "worktrees" / "pool_c"
        line = next(l for l in run("pool", "show", "--root", root)[1].splitlines() if l.startswith("[풀] pool_c"))
        self.assertIn("아직 안 만듦", line)
        self.assertNotIn("비어 있음", line)
        real, asked = subprocess.run, []

        def watched(command, *args, **options):
            asked.append([str(part) for part in command])
            return real(command, *args, **options)

        with mock.patch.object(subprocess, "run", watched):
            taken = [run("pool", "take", "--root", root, "--who", who)[0] for who in "abc"]
            code, out = run("pool", "wait", "--root", root, "--who", "c", "--wait-minutes", "0", "--poll-seconds", "0")
        self.assertEqual(taken, [0, 0, 1], "폴더가 없는 자리는 건너뛴다")
        self.assertEqual(code, 2, out)
        self.assertIn("pool_c 아직 안 만듦", out)
        self.assertFalse(missing.exists())
        self.assertFalse(pool_files.pool_paths(self.repo, "pool_c")[0].exists(), "잠금도 남기지 않는다")
        self.assertEqual([c for c in asked if "open" in c or c[1:3] == ["worktree", "add"]], [], "폴더를 만들거나 에디터를 켜지 않는다")

    def test_shrinking_keeps_the_holder_but_gives_the_slot_to_no_one_new(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a")
        run("pool", "take", "--root", root, "--who", "b")
        self.setting(editors={"pool": 1})
        self.assertIn("[풀] pool_b: 설정 밖, 남은 자리 — b 사용 중", run("pool", "show", "--root", root)[1])
        self.assertIn("이미 pool_b", run("pool", "take", "--root", root, "--who", "b")[1])
        self.assertIn("pool_b을 풂(b)", run("pool", "free", "--root", root, "--who", "b")[1])
        self.assertEqual(run("pool", "take", "--root", root, "--who", "c")[0], 1, "남은 자리가 비어도 기다린다")
        code, out = run("pool", "take", "--root", root, "--who", "c", "--slots", "pool_b")
        self.assertEqual(code, 2, out)
        self.assertIn("설정 밖", out)
        out = run("pool", "setup", "--root", root)[1]
        self.assertIn("git worktree remove", out)
        self.assertTrue((self.repo / ".claude" / "worktrees" / "pool_b").exists(), "지우는 것은 안내만 한다")

    def test_missing_or_bad_pool_size_stops_but_main_and_free_still_work(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a")
        for value in ({}, {"editors": {"pool": 0}}, {"editors": {"pool": "2"}}, {"editors": {"pool": 1.5}}):
            with self.subTest(value):
                self.setting(**value)
                for action in ("take", "show", "setup"):
                    code, out = run("pool", action, "--root", root, "--who", "b")
                    self.assertEqual(code, 2, out)
                    self.assertIn('shine.config.json 맨 바깥에 "editors": {"pool": 개수}', out)
        self.assertEqual(run("pool", "take", "--root", root, "--who", "m", "--slots", "main")[0], 0)
        self.assertEqual(run("pool", "free", "--root", root, "--who", "a")[0], 0)

    def test_size_is_read_from_the_integration_branch_not_the_callers(self) -> None:
        self.setting(batch={"integrate": "모으기"}, editors={"pool": 2})
        git(self.repo, "branch", "모으기")
        git(self.repo, "rm", "-q", "shine.config.json")
        git(self.repo, "commit", "-qm", "설정이 없는 옛 분기")
        (self.repo / ".shine").mkdir()
        (self.repo / ".shine" / "board.json").write_text('{"integrate": "모으기"}', encoding="utf-8")
        self.assertEqual(settings.pool_slots(self.repo), ["pool_a", "pool_b"])
        git(self.repo, "update-ref", "refs/remotes/origin/모으기", "main")
        with self.assertRaises(settings.SettingError) as caught:
            settings.pool_slots(self.repo)
        self.assertIn("origin/모으기 분기", str(caught.exception), "올라간 통합 분기가 내 컴퓨터의 것보다 먼저다")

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

    def test_waiting_for_main_tells_why_and_never_blocks_the_pool_queue(self) -> None:
        root = self.make_slots()
        jenkins = ("--root", root, "--who", "jenkins", "--slots", "main")
        wait = ("pool", "wait", *jenkins, "--wait-minutes", "0", "--poll-seconds", "0")

        def blocked(reason: str) -> None:
            pool_files.join_queue(self.repo, "jenkins")  # 예전 도구가 남긴 줄
            for out in (run("pool", "take", *jenkins)[1], run(*wait)[1], run("pool", "take", *jenkins, "--first")[1]):
                self.assertIn(reason, out)
                self.assertNotIn("번째", out)
                self.assertNotIn("줄에는 남아", out)
            self.assertEqual(pool_files.read_queue(self.repo), [])
            self.assertEqual(run("pool", "take", "--root", root, "--who", "ui", "--slots", "pool_a")[0], 0, "빈 풀 자리는 바로 잡힌다")
            run("pool", "free", "--root", root, "--who", "ui")

        (self.repo / "a.txt").write_text("메인 작업 중", encoding="utf-8")
        blocked("main에 커밋 안 한 파일 1개")
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "메인 작업 중", "남의 변경은 그대로")
        git(self.repo, "checkout", "--", "a.txt")
        self.assertEqual(run(*wait)[0], 0, "변경이 없어지면 잡는다")
        self.assertIn("main을 풂(jenkins)", run("pool", "free", "--root", root, "--who", "jenkins")[1])
        run("pool", "take", "--root", root, "--who", "main", "--slots", "main")
        blocked("main 사용 중(main)")

    def test_pool_wait_timeout_tells_who_holds_the_slot(self) -> None:
        root = self.make_slots()
        run("pool", "take", "--root", root, "--who", "a", "--slots", "pool_a")
        code, out = run("pool", "wait", "--root", root, "--who", "b", "--slots", "pool_a", "--wait-minutes", "0", "--poll-seconds", "0")
        self.assertEqual(code, 2)
        self.assertIn("pool_a 사용 중(a)", out.splitlines()[-1])
        self.assertIn("대기 줄에는 남아", out)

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


class PrecheckTests(unittest.TestCase):
    """pool submit 사전 점검(precheck.py)."""

    def repo(self, tmp: str) -> Path:
        root = Path(tmp)
        git(root, "init", "-q", "-b", "base")
        git(root, "config", "user.email", "a@b.c")
        git(root, "config", "user.name", "t")
        (root / "Assets").mkdir()
        (root / "Assets" / "t.xlsx").write_bytes(b"0")
        (root / "Assets" / "A.cs").write_text("class A {}\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "init")
        git(root, "checkout", "-qb", "mine")
        return root

    def commit(self, root: Path, name: str, text: str) -> str:
        (root / name).write_text(text, encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-qm", name)
        return git(root, "rev-parse", "HEAD").strip()

    def test_bake_required_for_builder_and_serialized_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            sha = self.commit(root, "Assets/GameSceneBuilder.cs", "class B {}\n")
            self.assertIn("--bake", precheck.bake_reason(root, "base", sha, False))
            self.assertIsNone(precheck.bake_reason(root, "base", sha, True))
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            sha = self.commit(root, "Assets/A.cs", "class A {\n    [SerializeField] int x;\n}\n")
            self.assertIn("직렬화", precheck.bake_reason(root, "base", sha, False))

    def test_plain_code_needs_no_bake(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            sha = self.commit(root, "Assets/A.cs", "class A { int x; }\n")
            self.assertIsNone(precheck.bake_reason(root, "base", sha, False))

    def test_xlsx_changed_on_both_sides_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            mine = self.commit(root, "Assets/t.xlsx", "1")
            self.assertIsNone(precheck.xlsx_reason(root, "base", mine))
            git(root, "checkout", "-q", "base")
            self.commit(root, "Assets/t.xlsx", "2")
            self.assertIn("겹쳐", precheck.xlsx_reason(root, "base", mine))

    def test_busy_warning(self) -> None:
        self.assertIn("heavy", precheck.busy_warning(["a"], [{"who": "a", "running": True}]))
        self.assertIsNone(precheck.busy_warning(["a"], [{"who": "b", "running": True}]))
