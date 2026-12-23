"""불어난 에디터를 묶음 사이에 닫았다 다시 켜기(editor_memory.py)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import editor_memory  # noqa: E402
import memory  # noqa: E402

TREE = Path("C:/work/pool_a")


class FakeUnity:
    """unity status·close·open을 흉내 낸다. close를 받으면 꺼지고 open을 받으면 켜진다."""

    def __init__(self, closes: bool = True) -> None:
        self.on, self.closes, self.calls = True, closes, []

    def __call__(self, args, **_):
        self.calls.append(args[1])
        if args[1] == "close" and self.closes:
            self.on = False
        if args[1] == "open":
            self.on = True
        row = f"7800\tready\t{TREE}\t6000.0\t2172\n" if self.on else ""
        return subprocess.CompletedProcess(args, 0, "port\tstate\tproject\tversion\tpid\n" + row, "")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def restarter(unity: FakeUnity, used: float | None, said: list[str]) -> editor_memory.Restarter:
    clock = Clock()
    return editor_memory.Restarter("unity", TREE, said.append, run=unity, measure=lambda pid: used, sleep=clock.sleep, clock=lambda: clock.now)


class RestartTests(unittest.TestCase):
    def test_reads_the_pid_of_that_folder_only(self) -> None:
        listing = f"port\tstate\tproject\tversion\tpid\n1\tready\tC:/work/pool_b\t6000\t11\n2\tready\t{TREE}\t6000\t22\n"
        self.assertEqual(editor_memory.editor_pid(listing, TREE), 22)
        self.assertIsNone(editor_memory.editor_pid(listing, Path("C:/work/main")))

    def test_over_the_limit_closes_then_opens(self) -> None:
        unity, said = FakeUnity(), []
        told = restarter(unity, 18.6, said).check(12, "pool_a")
        self.assertEqual([c for c in unity.calls if c != "status"], ["close", "open"])
        self.assertIn("18.6GB > 한도 12GB", said[0])
        self.assertIn("다시 켬", told)
        self.assertTrue(unity.on)

    def test_under_the_limit_or_off_or_unmeasured_does_nothing(self) -> None:
        for limit, used in ((12, 8.0), (0, 30.0), (12, None)):
            unity = FakeUnity()
            self.assertEqual(restarter(unity, used, []).check(limit, "pool_a"), "")
            self.assertNotIn("close", unity.calls)

    def test_editor_that_will_not_close_is_left_alone_and_said(self) -> None:
        unity = FakeUnity(closes=False)
        told = restarter(unity, 20.0, []).check(12, "pool_a")
        self.assertNotIn("open", unity.calls)
        self.assertIn("닫히지 않음", told)

    def test_limit_comes_from_the_setting_and_zero_turns_it_off(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = Path(folder)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            self.assertEqual(editor_memory.limit_gb(root), editor_memory.DEFAULT_LIMIT_GB)
            for value, want in ((16, 16), (0, 0)):
                (root / "shine.config.json").write_text(json.dumps({"editors": {"restartAboveGB": value}}), encoding="utf-8")
                git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
                subprocess.run([*git, "add", "shine.config.json"], cwd=root, check=True)
                subprocess.run([*git, "commit", "-qm", "설정"], cwd=root, check=True)
                self.assertEqual(editor_memory.limit_gb(root), want)

    def test_measures_this_process(self) -> None:
        import os
        used = memory.process_gb(os.getpid())
        self.assertIsNotNone(used)
        self.assertGreater(used, 0)
        self.assertLess(used, 64)


if __name__ == "__main__":
    unittest.main()
