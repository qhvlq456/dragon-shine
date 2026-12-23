"""에디터 자리의 임대·거두기·저절로 풀기. 가짜 저장소와 가짜 시계만 쓰고 유니티는 부르지 않는다."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests.test_lease로 불러도 옆 시험을 찾게
import test_crew  # noqa: E402
from test_crew import crew, git, run  # noqa: E402 — scripts 폴더를 찾는 길도 여기서 열린다

import batch
import lease
import lock_file
import pool_files
import pool_health
import pool_slots
import pool_submit
import pool_test
import tell
import unity_editor

BRANCH = "claude/nice-hellman-1d0883"
EDITOR_OPEN = unity_editor.editor_open  # 바꿔 끼우기 전의 진짜


class LeaseTests(test_crew.WorktreeTests):
    def setUp(self) -> None:
        super().setUp()
        self.clock = datetime(2030, 1, 1, 12, 0)
        self.said: list[str] = []
        self.busy = ""
        self.tests: list[str] = []
        self.during = lambda: None
        self.code = 0

        def fake_test(root, slot, *_):
            self.tests.append(slot)
            self.during()
            return self.code

        for module, name, fake in ((unity_editor, "editor_busy", lambda tree: self.busy), (unity_editor, "blank_editor_scene", lambda tree: None),
                                   (pool_test, "test_slot", fake_test), (tell, "announce", lambda _, text: self.said.append(text)),
                                   (pool_slots, "USE_WAIT_SECONDS", 0.2)):
            patch = mock.patch.object(module, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(lock_file, "now", lambda: self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.setting(editors={"pool": 1}, batch={"generatedIgnore": ["늘바뀜/*"]})
        self.tree = self.repo / ".claude" / "worktrees" / "pool_a"
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.tree), "main")
        self.lock = pool_files.pool_paths(self.repo, "pool_a")[0]

    def setting(self, **sections) -> None:
        (self.repo / "shine.config.json").write_text(json.dumps(sections), encoding="utf-8")
        git(self.repo, "add", "shine.config.json")
        git(self.repo, "commit", "-qm", "설정")

    def pool(self, action: str, who: str = "a", *args: str) -> tuple[int, str]:
        return run("pool", action, "--root", str(self.repo), "--who", who, *args)

    def later(self, minutes: float) -> None:
        self.clock += timedelta(minutes=minutes)

    def line(self, slot: str = "pool_a") -> str:
        return next(line for line in self.pool("show")[1].splitlines() if line.startswith(f"[풀] {slot}"))

    def holder(self) -> str:
        return pool_slots.holder(self.repo, "pool_a")

    # ---------- 임대와 거두기 ----------
    def test_expired_slot_goes_to_the_next_one_who_asks(self) -> None:
        self.pool("take")
        self.assertIn("남은 임대 20분", self.line())
        self.later(19)
        self.assertEqual(self.pool("take", "b")[0], 1, "임대가 남은 자리는 거두지 않는다")
        self.later(2)
        self.assertIn("임대 만료 1분 지남(놀고 있음)", self.line())
        code, out = self.pool("wait", "b", "--wait-minutes", "0", "--poll-seconds", "0")
        self.assertEqual((code, self.holder()), (0, "b"), out)
        self.assertIn("b가 거둠", " ".join(self.said))

    def test_lease_length_comes_from_settings(self) -> None:
        self.setting(editors={"pool": 1, "leaseMinutes": 7})
        self.pool("take")
        self.assertIn("남은 임대 7분", self.line())
        self.setting(editors={"pool": 1, "leaseMinutes": 0})
        code, out = self.pool("take", "b")
        self.assertEqual(code, 2)
        self.assertIn("leaseMinutes", out)

    def test_changes_are_saved_and_the_old_owner_is_told_where(self) -> None:
        self.pool("take", "a", "--branch", BRANCH)
        (self.tree / "a.txt").write_bytes("고침\r\n".encode())
        (self.tree / "b.txt").unlink()
        (self.tree / "새 폴더").mkdir()
        (self.tree / "새 폴더" / "그림.bin").write_bytes(b"\x00\xff\r\n")
        self.later(21)
        self.assertEqual(self.pool("take", "b", "--branch", "main")[0], 0)
        self.assertFalse((self.tree / "새 폴더").exists(), "다음 사람은 깨끗한 자리를 받는다")
        place = next((self.repo / ".git" / "editor-pool" / "saved").iterdir())
        self.assertEqual((place / "files" / "a.txt").read_bytes(), "고침\r\n".encode())
        self.assertEqual((place / "files" / "새 폴더" / "그림.bin").read_bytes(), b"\x00\xff\r\n")
        self.assertIn("deleted file", (place / "changes.patch").read_text(encoding="utf-8"))
        self.assertTrue((place / "README.txt").exists())
        for action, code in (("test", 1), ("free", 0), ("free", 0)):
            got, out = self.pool(action)
            self.assertEqual(got, code)
            self.assertIn("거둠", out)
            self.assertIn(str(place), out)
        self.assertEqual((self.tests, self.holder()), ([], "b"), "옛 주인이 새 주인의 자리를 건드리지 않는다")
        self.pool("free", "b")
        self.assertIn(str(place), self.pool("take")[1])
        self.assertNotIn(str(place), self.pool("free")[1], "다시 잡을 때 알렸으면 끝")

    def test_commit_made_in_the_slot_is_kept_on_a_branch(self) -> None:
        self.pool("take")
        (self.tree / "c.txt").write_text("c", encoding="utf-8")
        git(self.tree, "add", ".")
        git(self.tree, "commit", "-qm", "자리에서 한 커밋")
        sha = git(self.tree, "rev-parse", "HEAD")
        self.later(21)
        self.pool("take", "b", "--branch", "main")
        self.assertIn("saved/", git(self.repo, "branch", "--contains", sha))
        self.assertFalse((self.repo / ".git" / "editor-pool" / "saved").exists(), "커밋 안 한 것은 없었다")

    def test_slot_is_not_reclaimed_when_changes_cannot_be_saved(self) -> None:
        self.pool("take")
        (self.tree / "새것.txt").write_text("새것", encoding="utf-8")
        self.later(21)
        with mock.patch.object(lease.shutil, "copy2", side_effect=OSError("디스크 가득")):
            self.assertEqual(self.pool("take", "b", "--branch", "main")[0], 1)
        self.assertEqual(self.holder(), "a")
        self.assertTrue((self.tree / "새것.txt").exists())
        self.assertIn("디스크 가득", self.line())

    def test_busy_editor_is_not_reclaimed_and_is_announced_once(self) -> None:
        self.pool("take")
        self.busy = "에디터가 플레이 중"
        for _ in range(3):
            self.later(21)
            self.assertEqual(self.pool("take", "b")[0], 1)
        self.assertEqual(self.holder(), "a")
        self.assertEqual(len([text for text in self.said if "거두지 않음" in text]), 1, self.said)
        self.busy = ""
        self.later(6)
        self.assertEqual(self.pool("take", "b")[0], 0)

    def test_only_one_of_two_reclaimers_gets_the_slot(self) -> None:
        self.pool("take")
        self.later(21)
        gate, got = threading.Barrier(2), []

        def grab(who: str) -> None:
            gate.wait()
            if pool_slots.reclaim(self.repo, "pool_a", who):
                got.append(("거둠", who))
            if pool_slots.take_slot(self.repo, "pool_a", who, None) is None:
                got.append(("잡음", who))

        threads = [threading.Thread(target=grab, args=(who,)) for who in "bc"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(what for what, _ in got), ["거둠", "잡음"], got)

    def test_batch_and_main_are_never_reclaimed(self) -> None:
        self.assertIsNone(pool_slots.take_slot(self.repo, "pool_a", pool_files.BATCH_WHO, None))
        self.pool("take", "m", "--slots", "main")
        self.later(500)
        self.assertEqual(self.pool("take", "b")[0], 1)
        self.assertEqual(self.pool("take", "c", "--slots", "main")[0], 1)
        self.assertEqual((self.holder(), pool_slots.holder(self.repo, "main")), (pool_files.BATCH_WHO, "m"))
        self.assertNotIn("만료", self.line())

    def test_submit_reclaims_an_expired_slot(self) -> None:
        self.setting(batch={"integrate": "main"}, editors={"pool": 1})
        git(self.repo, "remote", "add", "origin", str(self.repo))
        self.pool("take")
        self.later(21)
        batch.put(self.repo, batch.Submission("b", "main", git(self.repo, "rev-parse", "main")))
        args = crew.build_parser().parse_args(["pool", "submit", "--root", str(self.repo), "--who", "b"])
        self.assertEqual(pool_submit.open_batch(self.repo, args, "main"), "pool_a")
        self.assertEqual(self.holder(), pool_files.BATCH_WHO)

    def test_any_waiter_runs_what_others_left_in_the_inbox(self) -> None:
        # 올린 쪽의 기다림이 꺼져도, 살아 있는 다른 기다림이 빈 자리에서 대신 돌린다
        self.setting(batch={"integrate": "main"}, editors={"pool": 1})
        git(self.repo, "remote", "add", "origin", str(self.repo))
        batch.put(self.repo, batch.Submission("gone", "main", git(self.repo, "rev-parse", "main")))
        args = crew.build_parser().parse_args(["pool", "submit", "--root", str(self.repo), "--who", "alive"])
        self.assertEqual(pool_submit.open_batch(self.repo, args, "main"), "pool_a")
        self.assertEqual(self.holder(), pool_files.BATCH_WHO)

    def test_lock_from_the_old_tool_starts_its_lease_when_someone_asks(self) -> None:
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        self.lock.write_text(f"old {(self.clock - timedelta(minutes=99)).isoformat(timespec='seconds')}", encoding="utf-8")
        self.assertIn("old 사용 중 (99분째)", self.line())
        self.assertEqual(self.pool("take", "b")[0], 1, "모르고 잡은 사람에게서 바로 빼앗지 않는다")
        self.assertIn("남은 임대 20분", self.line())
        self.later(21)
        self.assertEqual(self.pool("take", "b")[0], 0)
        # 옛 도구가 풀고 다시 잡으면 앞사람의 임대 파일이 남아 있다
        self.lock.write_text(f"old {self.clock.isoformat(timespec='seconds')}", encoding="utf-8")
        self.assertIsNone(lease.read(self.lock))
        self.assertEqual(self.pool("free", "old")[0], 0)
        self.assertEqual(list(self.lock.parent.glob("pool_a.lease")), [])

    # ---------- keep ----------
    def test_keep_extends_and_shows_why(self) -> None:
        self.pool("take")
        self.assertEqual(self.pool("keep", "a", "--minutes", "60")[0], 2, "이유 없이는 못 늘린다")
        self.assertEqual(self.pool("keep", "a", "--minutes", "0", "--why", "확인")[0], 2)
        self.assertEqual(self.pool("keep", "b", "--minutes", "60", "--why", "확인")[0], 1, "남의 자리는 못 늘린다")
        self.assertEqual(self.pool("keep", "a", "--minutes", "60", "--why", "사용자 확인")[0], 2, "상한(20분)을 넘으면 --reason이 있어야 한다")
        self.assertEqual(self.pool("keep", "a", "--minutes", "60", "--why", "사용자 확인", "--reason", "사용자가 돌아와 볼 때까지")[0], 0)
        self.later(50)
        self.assertIn("남은 임대 10분 · 이유: 사용자 확인", self.line())
        self.assertEqual(self.pool("take", "b")[0], 1)
        self.pool("test")
        self.assertEqual(self.holder(), "a", "이유를 대고 잡아 둔 자리는 시험이 끝나도 풀지 않는다")
        self.later(21)
        self.assertEqual(self.pool("take", "b")[0], 0)

    def test_keep_over_the_cap_needs_a_reason_and_show_warns_the_queue(self) -> None:
        self.pool("take")
        self.assertEqual(self.pool("keep", "a", "--minutes", "20", "--why", "캡처")[0], 0, "상한까지는 이유(--why)만으로")
        self.assertNotIn("상한", self.line())
        code, out = self.pool("keep", "a", "--minutes", "21", "--why", "캡처")
        self.assertEqual(code, 2)
        self.assertIn("editors.leaseMaxMinutes", out)
        self.assertEqual(self.pool("keep", "a", "--minutes", "60", "--why", "캡처", "--reason", "긴 측정")[0], 0)
        self.assertIn("⚠ 상한 20분 넘는 임대(이유: 긴 측정)", self.line())
        self.assertNotIn("[임대 상한 넘음]", self.pool("show")[1], "기다리는 쪽이 없으면 경고하지 않는다")
        self.pool("take", "b")
        self.assertIn("⚠⚠ [임대 상한 넘음] pool_a(a 남은 60분, 상한 20분, 이유: 긴 측정) ← 기다림: b", self.pool("show")[1])
        self.pool("free")
        self.pool("leave", "b")
        self.setting(editors={"pool": 1, "leaseMaxMinutes": 90})
        self.assertEqual(self.pool("take")[0], 0)
        self.assertEqual(self.pool("keep", "a", "--minutes", "60", "--why", "캡처")[0], 0, "상한은 설정으로 바꾼다")

    # ---------- 에디터 꺼짐·설정 밖 자리 ----------
    def unity_tree(self, tree: Path, editor_on: bool) -> None:
        (tree / "ProjectSettings").mkdir(exist_ok=True)
        (tree / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.0f1\n", encoding="utf-8")
        lockfile = tree / "Temp" / "UnityLockfile"
        if editor_on:
            lockfile.parent.mkdir(exist_ok=True)
            lockfile.write_text("", encoding="utf-8")
        else:
            lockfile.unlink(missing_ok=True)

    def test_slot_without_an_open_editor_is_skipped_and_shown(self) -> None:
        self.setting(editors={"pool": 2})
        other = self.repo / ".claude" / "worktrees" / "pool_b"
        git(self.repo, "worktree", "add", "-q", "--detach", str(other), "main")
        self.unity_tree(self.tree, editor_on=False)
        self.unity_tree(other, editor_on=True)
        self.assertIn("에디터 꺼짐(Temp/UnityLockfile 없음)", self.line())
        code, out = self.pool("take", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("a가 pool_b을 잡음", out, "꺼진 자리를 건너 켜진 자리로")
        self.assertNotIn("[실패]", out, "꺼진 자리는 고장이 아니다")
        code, out = self.pool("take", "b")
        self.assertEqual(code, 1)
        self.assertIn("pool_a 에디터 꺼짐", out)
        self.pool("free", "a")
        self.unity_tree(other, editor_on=False)
        code, out = self.pool("take", "b")
        self.assertEqual(code, 1)
        self.assertIn("모든 자리의 에디터가 꺼져 있어 켜질 때까지 기다림", out)
        self.unity_tree(self.tree, editor_on=True)
        self.assertEqual(self.pool("take", "b")[0], 0, "켜지면 바로 잡힌다")

    def test_slot_left_out_of_the_settings_takes_no_new_work_or_lease(self) -> None:
        other = self.repo / ".claude" / "worktrees" / "pool_b"
        git(self.repo, "worktree", "add", "-q", "--detach", str(other), "main")
        lock_b = pool_files.pool_paths(self.repo, "pool_b")[0]
        lock_file.take(lock_b, "b")  # 설정을 1로 줄이기 전에 잡은 자리
        self.assertTrue(pool_slots.outside(self.repo, "pool_b"))
        self.assertIn("새 묶음·임대를 받지 않음", self.line("pool_b"))
        code, out = self.pool("keep", "b", "--minutes", "10", "--why", "확인")
        self.assertEqual(code, 1)
        self.assertIn("설정 밖 자리라 임대를 늘리지 않음", out)
        self.assertIn("임대를 늘리지 않음", self.pool("take", "b")[1], "쓰던 사람은 계속 쓰지만 늘지 않는다")
        self.assertIsNone(lease.read(lock_b))
        self.assertEqual(self.pool("free", "b")[0], 0)
        self.assertTrue(pool_slots.skipped(pool_slots.take_slot(self.repo, "pool_b", pool_files.BATCH_WHO, None)), "묶음도 받지 않는다")
        self.assertFalse(lock_b.exists())

    # ---------- 시험 ----------
    def test_slot_is_freed_after_a_test_pass_or_fail(self) -> None:
        for code in (0, 1):
            self.pool("take")
            self.code = code
            self.assertEqual(self.pool("test")[0], code)
            self.assertEqual(self.holder(), "")
        code, out = self.pool("test")
        self.assertEqual(code, 1)
        self.assertIn("pool take", out)

    def test_keep_flag_holds_the_slot_with_a_fresh_lease(self) -> None:
        self.pool("take")
        self.later(15)
        self.assertEqual(self.pool("test", "a", "--keep")[0], 0)
        self.assertEqual(self.holder(), "a")
        self.assertIn("남은 임대 20분", self.line())

    def test_lease_never_ends_while_a_test_runs(self) -> None:
        seen = {}

        def long_test() -> None:
            self.later(300)
            seen.update(take=self.pool("take", "b")[0], show=self.line(), free=self.pool("free")[0], holder=self.holder())

        self.during = long_test
        self.pool("take")
        self.pool("test", "a", "--keep")
        self.assertEqual((seen["take"], seen["free"], seen["holder"]), (1, 1, "a"))
        self.assertIn("도구가 일하는 중", seen["show"])
        self.assertIn("남은 임대 20분", self.line(), "끝난 때부터 다시 잰다")

    def test_generated_files_keep_the_slot_on_a_short_lease(self) -> None:
        self.pool("take", "a", "--branch", "main")
        self.during = lambda: (self.tree / "새것.meta").write_text("guid", encoding="utf-8")
        code, out = self.pool("test")
        self.assertEqual((code, self.holder()), (0, "a"))
        self.assertIn("새것.meta", out)
        self.assertIn("pool free", out)
        self.assertIn("남은 임대 5분", self.line())
        self.later(6)
        self.assertEqual(self.pool("take", "b", "--branch", "main")[0], 0)
        self.assertEqual(len(list((self.repo / ".git" / "editor-pool" / "saved").glob("*/files/새것.meta"))), 1)

    def test_files_the_editor_always_touches_do_not_hold_the_slot(self) -> None:
        self.pool("take", "a", "--branch", "main")

        def touch() -> None:
            (self.tree / "늘바뀜").mkdir()
            (self.tree / "늘바뀜" / "글꼴.asset").write_text("x", encoding="utf-8")

        self.during = touch
        self.pool("test")
        self.assertEqual(self.holder(), "")

    def test_timed_out_test_still_running_in_the_editor_keeps_the_slot(self) -> None:
        self.pool("take")
        self.code, self.busy = 1, "에디터가 시험 중"
        self.assertIn("에디터가 시험 중", self.pool("test")[1])
        self.assertEqual(self.holder(), "a")

    def test_main_returns_to_its_branch_after_a_test(self) -> None:
        self.pool("take", "m", "--slots", "main", "--branch", BRANCH)
        self.assertEqual(self.pool("test", "m")[0], 0)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(pool_slots.holder(self.repo, "main"), "")

    # ---------- show ----------
    def test_show_shouts_when_a_slot_idles_while_someone_waits(self) -> None:
        self.assertNotIn("자리가 놀고 있음", self.pool("show")[1], "기다리는 쪽이 없으면 조용히")
        self.pool("take")
        self.pool("take", "b")
        self.assertNotIn("자리가 놀고 있음", self.pool("show")[1])
        self.later(21)
        pool_files.join_queue(self.repo, "b")
        self.assertIn("[자리가 놀고 있음] pool_a(a의 임대 만료) ← 기다림: b", self.pool("show")[1])
        self.pool("free")
        pool_files.leave_queue(self.repo, "b")
        batch.put(self.repo, batch.Submission("c", "main", "0" * 40))
        self.assertIn("[자리가 놀고 있음] pool_a(비어 있음) ← 기다림: c", self.pool("show")[1])

    # ---------- 못 꺼내는 자리와 멈춘 묶음 ----------
    def left_index_lock(self, minutes: float) -> Path:
        lock = Path(git(self.tree, "rev-parse", "--absolute-git-dir")) / "index.lock"
        lock.write_bytes(b"")
        old = time.time() - minutes * 60
        os.utime(lock, (old, old))
        return lock

    def two_slots(self) -> argparse.Namespace:
        self.setting(batch={"integrate": "main"}, editors={"pool": 2, "minFreeMemoryGb": 0})
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.tree.with_name("pool_b")), "main")
        git(self.repo, "remote", "add", "origin", str(self.repo))
        batch.put(self.repo, batch.Submission("b", "main", git(self.repo, "rev-parse", "main")))
        return crew.build_parser().parse_args(["pool", "submit", "--root", str(self.repo), "--who", "b", "--poll-seconds", "0", "--wait-minutes", "240"])

    def test_submit_killed_midway_is_shown(self) -> None:
        # 세션이 쉬며 올리던 명령이 같이 끊겨 두 시간 동안 아무도 몰랐다(2026-12-21)
        self.setting(batch={"integrate": "main"}, editors={"pool": 1})
        folder = batch.batch_dir(self.repo, "asking")
        with pool_health.asking(folder, "b", "일"):
            self.assertNotIn("올리다 끊김", self.pool("show")[1])
            kept = (folder / "b.json").read_text(encoding="utf-8")
        self.assertNotIn("올리다 끊김", self.pool("show")[1])
        (folder / "b.json").write_text(kept, encoding="utf-8")
        self.assertRegex(self.pool("show")[1], r"올리다 끊김\] b\(일")

    def test_index_lock_left_by_a_killed_git_is_cleared(self) -> None:
        # 끊긴 git이 남긴 index.lock 하나로 네 세션의 시험이 31분 멈췄다(2026-12-21)
        args, lock = self.two_slots(), self.left_index_lock(30)
        self.assertEqual(pool_submit.open_batch(self.repo, args, "main"), "pool_a")
        self.assertFalse(lock.exists())

    def test_fresh_index_lock_is_kept_and_the_next_slot_is_used(self) -> None:
        args, lock = self.two_slots(), self.left_index_lock(0)
        self.assertEqual(pool_submit.open_batch(self.repo, args, "main"), "pool_b")
        self.assertTrue(lock.exists(), "방금 생긴 잠금은 도는 git의 것일 수 있다")
        self.assertEqual(self.holder(), "", "못 꺼낸 자리는 놓는다")

    def test_waiting_ends_with_a_reason_when_nothing_starts(self) -> None:
        args = self.two_slots()
        clock = iter(range(0, 100000, 60))
        with mock.patch.object(pool_submit, "lead_batch", lambda *_: False), mock.patch.object(pool_submit.time, "monotonic", lambda: next(clock)):
            with self.assertRaises(pool_health.Stalled) as stopped:
                pool_submit.wait_result(self.repo, args, "없는커밋", "main", {})
        self.assertIn("pool_a", str(stopped.exception))
        self.assertIn("멈춤", " ".join(self.said))

    def test_waiting_ends_when_a_batch_runs_too_long(self) -> None:
        args = self.two_slots()
        pool_slots.take_slot(self.repo, "pool_a", pool_files.BATCH_WHO, None)
        batch.collect(self.repo, "pool_a")
        self.later(59)
        self.assertEqual(pool_health.too_long(pool_submit.busy_minutes(self.repo)), "")
        self.later(2)
        with mock.patch.object(pool_submit, "lead_batch", lambda *_: False), self.assertRaises(pool_health.Stalled) as stopped:
            pool_submit.wait_result(self.repo, args, "없는커밋", "main", {})
        self.assertIn("너무 오래", str(stopped.exception))

    def test_fetch_that_never_answers_does_not_hold_the_others(self) -> None:
        def silent(*_, timeout=None, **__):
            raise subprocess.TimeoutExpired("git", timeout)

        with mock.patch.object(pool_health.subprocess, "run", silent):
            pool_health.fetch(self.repo, 1)

    def test_waiting_goes_on_while_every_slot_is_used(self) -> None:
        args = self.two_slots()
        args.wait_minutes = 30
        self.pool("take", "x")
        self.pool("take", "y")
        clock = iter(range(0, 100000, 60))
        with mock.patch.object(pool_submit, "lead_batch", lambda *_: False), mock.patch.object(pool_submit.time, "monotonic", lambda: next(clock)):
            self.assertIsNone(pool_submit.wait_result(self.repo, args, "없는커밋", "main", {}))


class EditorBusyTests(unittest.TestCase):
    TREE = Path("가짜") / "pool_a"

    def ask(self, editor: str, tests: str = "", opened: bool = True) -> str:
        def fake(command, **_):
            out = f"1\tready\t{self.TREE}\tx\n" if command[1:] == ["status"] and opened else editor if "editor" in command else tests if "test" in command else ""
            return subprocess.CompletedProcess(command, 0, out, "")

        with mock.patch.object(unity_editor.shutil, "which", lambda _: "unity"), mock.patch.object(unity_editor.subprocess, "run", fake):
            return unity_editor.editor_busy(self.TREE)

    def test_only_a_resting_or_closed_editor_is_free(self) -> None:
        rest = '{"playMode": "stopped", "compiling": false}'
        self.assertEqual(self.ask(rest, "status: no_tests"), "")
        self.assertEqual(self.ask("", opened=False), "")
        self.assertIn("시험", self.ask(rest, "status: running"))
        self.assertIn("플레이", self.ask('{"playMode": "paused"}'))
        self.assertIn("컴파일", self.ask('{"playMode": "stopped", "compiling": true}'))
        self.assertIn("답하지 않음", self.ask(""))



class EditorGoneTests(unittest.TestCase):
    """에디터가 없으면 빨리 실패하고, 답하는 동안의 긴 컴파일은 끝까지 기다린다."""

    def setUp(self) -> None:
        self.temp = test_crew.tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tree = Path(self.temp.name) / "pool_a"
        (self.tree / "ProjectSettings").mkdir(parents=True)
        (self.tree / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.0f1\n", encoding="utf-8")
        (self.tree / "Temp").mkdir()
        self.lockfile = self.tree / "Temp" / "UnityLockfile"
        self.lockfile.write_text("", encoding="utf-8")
        self.clock = 0.0
        self.opened: bool | None = True
        self.status_asked = 0
        for name, fake in (("COMPILE_POLL_SECONDS", 1), ("SILENT_SECONDS", 90)):
            patch = mock.patch.object(unity_editor, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        for name, fake in (("monotonic", lambda: self.clock), ("sleep", self.tick)):
            patch = mock.patch.object(unity_editor.time, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(unity_editor, "editor_open", self.editor_open)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def tick(self, seconds: float) -> None:
        self.clock += seconds

    def editor_open(self, unity: str, tree: Path) -> bool | None:
        self.status_asked += 1
        return self.opened

    def wait(self, answers: list[str]) -> str | None:
        said = iter(answers)
        with mock.patch.object(unity_editor, "answer", lambda *_: next(said, "")):
            return unity_editor.wait_compiled("unity", self.tree)

    def test_missing_lockfile_fails_at_once(self) -> None:
        self.lockfile.unlink()
        self.assertIn("에디터 꺼짐(Temp/UnityLockfile 없음)", self.wait([]))
        self.assertLess(self.clock, 5)
        with mock.patch.object(unity_editor, "ask", lambda *_, **__: self.fail("꺼진 에디터에 새로 고침을 보내지 않는다")):
            self.assertIn("새로 고침을 보내지 않음", unity_editor.refresh_and_compile("unity", self.tree))

    def test_editor_process_gone_fails_within_two_minutes(self) -> None:
        self.opened = False
        problem = self.wait([])
        self.assertIn("에디터 프로세스 없음", problem)
        self.assertLessEqual(self.clock, 120)

    def test_long_compile_that_answers_keeps_waiting(self) -> None:
        self.opened = False  # 답하는 동안은 프로세스를 묻지도 않는다
        busy = ['{"compiling":true}'] * 400  # 20분 가까이
        self.assertIsNone(self.wait([*busy, '{"compiling":false}']))
        self.assertEqual(self.status_asked, 0)
        self.assertGreater(self.clock, 300)

    def test_silent_but_alive_editor_is_waited_for(self) -> None:
        self.assertIsNone(self.wait([""] * 100 + ['{"compiling":false}']), "도메인 다시 읽기처럼 잠깐 답이 없어도 에디터가 있으면 기다린다")
        self.assertGreater(self.status_asked, 0)

    def test_pool_slot_with_a_stale_lockfile_counts_as_off(self) -> None:
        main = Path(self.temp.name) / "repo"
        (main / "ProjectSettings").mkdir(parents=True)
        (main / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.0f1\n", encoding="utf-8")

        def fake(command, **_):
            return subprocess.CompletedProcess(command, 0, "1\tready\telsewhere\tx\n", "")

        with mock.patch.object(unity_editor.shutil, "which", lambda _: "unity"), mock.patch.object(unity_editor.subprocess, "run", fake), \
                mock.patch.object(unity_editor, "editor_open", EDITOR_OPEN):
            self.assertTrue(unity_editor.blank_editor_scene(self.tree).startswith(unity_editor.EDITOR_OFF), "잠금 파일만 남고 에디터가 없음")
            self.assertIsNone(unity_editor.blank_editor_scene(main), "풀 자리가 아니면(메인) 그대로 넘어간다")

if __name__ == "__main__":
    unittest.main()
