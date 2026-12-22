"""잠금 파일: 주인 이름과 잡은 시각 한 줄. 먼저 잡은 쪽이 주인이고, 남의 잠금은 풀지 못한다."""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import lock_file  # noqa: E402

NOON = datetime(2026, 12, 22, 12, 0, 0)


class LockFileTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "locks" / "editor.lock"
        clock = mock.patch.object(lock_file, "now", lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        self.time = NOON

    def run_lock(self, action: str, who: str = "", stale_min: int = lock_file.STALE_MINUTES) -> tuple[int, str]:
        args = argparse.Namespace(file=str(self.path), action=action, who=who, stale_min=stale_min)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = lock_file.cmd_lock(args)
        return code, out.getvalue()

    def test_take_writes_owner_and_time_and_makes_the_folder(self) -> None:
        self.assertEqual(lock_file.take(self.path, "lead_ui"), "2026-12-22T12:00:00")
        self.assertEqual(lock_file.read(self.path), ("lead_ui", NOON))
        with self.assertRaises(FileExistsError):
            lock_file.take(self.path, "lead_art")
        self.assertEqual(lock_file.read(self.path)[0], "lead_ui", "늦게 온 쪽이 덮어쓰지 않음")

    def test_read_survives_a_line_without_time(self) -> None:
        self.path.parent.mkdir(parents=True)
        for text, expected in (("lead_ui", ("lead_ui", None)), ("lead_ui 언제인지모름", ("lead_ui", None)), ("", ("", None))):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(lock_file.read(self.path), expected, text)

    def test_age_in_minutes(self) -> None:
        self.assertIsNone(lock_file.age_minutes(None))
        self.assertEqual(lock_file.age_minutes(NOON - timedelta(minutes=45)), 45)

    def test_command_take_busy_stale_and_show(self) -> None:
        self.assertEqual(self.run_lock("show"), (0, "[잠금] 비어 있음\n"))
        self.assertEqual(self.run_lock("take")[0], 2, "이름 없이는 못 잡음")
        self.assertEqual(self.run_lock("take", "lead_ui")[0], 0)
        code, said = self.run_lock("take", "lead_art")
        self.assertEqual((code, "lead_ui가 쓰는 중" in said), (1, True))
        self.time = NOON + timedelta(minutes=lock_file.STALE_MINUTES)
        code, said = self.run_lock("take", "lead_art")
        self.assertEqual((code, "빼앗지 말고" in said), (3, True))
        self.assertIn("lead_ui 사용 중 (30분째)", self.run_lock("show")[1])
        self.assertEqual(lock_file.read(self.path)[0], "lead_ui", "오래돼도 저절로 넘어가지 않음")

    def test_only_the_owner_frees(self) -> None:
        self.assertEqual(self.run_lock("free", "lead_ui"), (0, "[잠금] 이미 비어 있음\n"))
        lock_file.take(self.path, "lead_ui")
        code, said = self.run_lock("free", "lead_art")
        self.assertEqual((code, "남의 잠금은 풀지 않습니다" in said, self.path.exists()), (1, True, True))
        self.assertEqual(self.run_lock("free", "lead_ui")[0], 0)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
