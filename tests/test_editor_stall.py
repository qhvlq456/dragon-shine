"""멈춘 에디터 지킴이(editor_stall.py): 알아채기와 무인 복구."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import editor_stall  # noqa: E402


class WatchTests(unittest.TestCase):
    def watch(self, quiet_seconds: float, responding: bool | None, minutes: float = 10):
        asked = []
        watch = editor_stall.Watch(minutes, Path("Editor.log"), clock=lambda: 1000.0 + quiet_seconds,
                                   last_write=lambda path: 1000.0, pid=lambda: 7,
                                   responding=lambda pid: asked.append(pid) or responding)
        return watch(), asked

    def test_quiet_log_and_not_responding_is_a_stall(self) -> None:
        reason, _ = self.watch(11 * 60, False)
        self.assertIn("11분", reason)

    def test_quiet_log_but_responding_is_not(self) -> None:
        self.assertIsNone(self.watch(11 * 60, True)[0])

    def test_busy_log_does_not_ask_the_process(self) -> None:
        reason, asked = self.watch(5 * 60, False)
        self.assertIsNone(reason)
        self.assertEqual(asked, [], "로그가 움직이면 프로세스를 묻지 않는다")

    def test_zero_minutes_turns_it_off(self) -> None:
        self.assertIsNone(self.watch(60 * 60, False, minutes=0)[0])


class FakeUnity:
    """close는 closes_on에 든 선택지에서만 닫히고, open이면 켜진다."""

    def __init__(self, closes_on: tuple[str, ...]) -> None:
        self.on, self.closes_on, self.calls = True, closes_on, []

    def __call__(self, args, **_):
        flag = next((a for a in args if a in ("--discard", "--force")), "")
        self.calls.append(" ".join([args[1], flag]).strip())
        if args[1] == "close" and flag in self.closes_on:
            self.on = False
        if args[1] == "open":
            self.on = True
        return subprocess.CompletedProcess(args, 0, "", "")


class RecoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "repo"
        self.tree = self.root / ".claude" / "worktrees" / "pool_a"
        (self.tree / "Assets").mkdir(parents=True)
        (self.tree / "Temp" / "__Backupscenes").mkdir(parents=True)
        (self.tree / "Temp" / "__Backupscenes" / "0.backup").write_text("x", encoding="utf-8")
        (self.tree / "Assets" / "InitTestScene638.unity").write_text("x", encoding="utf-8")
        (self.tree / "Assets" / "InitTestScene638.unity.meta").write_text("x", encoding="utf-8")
        (self.tree / "Assets" / "Game.unity").write_text("x", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def recover(self, unity: FakeUnity, tree: Path) -> list[str]:
        return editor_stall.recover("unity", self.root, tree, run=unity, pid=lambda: 7 if unity.on else None,
                                    answered=lambda: unity.on, sleep=lambda s: None)

    def test_close_steps_up_and_cleans_before_open(self) -> None:
        # 12-24 07:44: 정상 닫기 둘 다 실패, --force 뒤 'Recovering Scene Backups' 창이 떴다
        unity = FakeUnity(closes_on=("--force",))
        notes = self.recover(unity, self.tree)
        self.assertEqual(unity.calls, ["close", "close --discard", "close --force", "open"])
        self.assertFalse(list((self.tree / "Assets").glob("InitTestScene*")))
        self.assertTrue((self.tree / "Assets" / "Game.unity").exists())
        self.assertFalse((self.tree / "Temp" / "__Backupscenes").exists(), "씬 백업 복구 창이 안 뜨게")
        self.assertTrue(any("다시 켬" in note for note in notes))

    def test_stops_at_the_first_close_that_works(self) -> None:
        unity = FakeUnity(closes_on=("--discard",))
        self.recover(unity, self.tree)
        self.assertEqual(unity.calls, ["close", "close --discard", "open"])

    def test_never_touches_the_main_folder_editor(self) -> None:
        unity = FakeUnity(closes_on=("", "--discard", "--force"))
        notes = self.recover(unity, self.root)
        self.assertEqual(unity.calls, [])
        self.assertIn("메인 폴더", notes[0])


if __name__ == "__main__":
    unittest.main()
