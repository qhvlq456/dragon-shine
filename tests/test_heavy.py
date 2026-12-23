"""무거운 시험 자리(heavy.py, crew.py heavy) 회귀 시험. 무거운 명령 대신 짧은 파이썬 명령을 쓴다."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import heavy  # noqa: E402
import pure_test  # noqa: E402

CREW = str(SKILL / "scripts" / "crew.py")
WAIT_SECONDS = 120  # 컴퓨터가 바쁘면 우선순위를 낮춘 명령은 시작에만 몇 초가 걸린다
# 시작을 적고, 신호 파일이 생기면(없이 부르면 바로) 끝을 적는 짧은 명령
MARK = """import os, sys, time
with open(sys.argv[1], "a", encoding="utf-8") as log:
    log.write(sys.argv[2] + " 시작\\n")
    log.flush()
    while sys.argv[3:] and not os.path.exists(sys.argv[3]):
        time.sleep(0.05)
    log.write(sys.argv[2] + " 끝\\n")
"""
# 손자를 낳아 손자가 스스로의 우선순위와 스레드 수를 적는다
REPORT = """import ctypes
kernel = ctypes.WinDLL("kernel32")
me = ctypes.c_void_p(-1)
mine, system = ctypes.c_size_t(), ctypes.c_size_t()
kernel.GetProcessAffinityMask(me, ctypes.byref(mine), ctypes.byref(system))
print(kernel.GetPriorityClass(me), mine.value.bit_count())
"""
GRANDCHILD = "import subprocess,sys; sys.exit(subprocess.call([sys.executable, '-c', sys.argv[1], *sys.argv[2:]]))"


def until(check) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


class HeavyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.here = Path(self.temp.name)
        env = {heavy.FOLDER_ENV: str(self.here / "줄"), "PYTHONUTF8": "1"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop(heavy.TICKET_ENV, None)
        self.log = self.here / "log.txt"
        self.log.touch()
        self.go = self.here / "go"
        (self.here / "shine.config.json").write_text('{"heavy": {"slots": 1, "threads": 2}}', encoding="utf-8")
        self.git("init", "-q")
        self.commit()

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.here, check=True, capture_output=True)

    def commit(self) -> None:
        self.git("add", "shine.config.json")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "설정")

    def setting(self, text: str) -> None:
        (self.here / "shine.config.json").write_text(text, encoding="utf-8")
        self.commit()

    def start(self, who: str, *command: str) -> subprocess.Popen:
        child = subprocess.Popen([sys.executable, CREW, "heavy", "--who", who, "--", *command], cwd=self.here,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def mark(self, who: str, *until_file: Path) -> subprocess.Popen:
        return self.start(who, sys.executable, "-c", MARK, str(self.log), who, *map(str, until_file))

    def log_is_closed(self) -> bool:
        """윈도우는 누가 열고 있는 파일의 이름을 바꾸지 못한다."""
        try:
            os.replace(self.log, self.here / "닫힘")
            return True
        except PermissionError:
            return False

    def lines(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_one_at_a_time_in_arrival_order(self) -> None:
        first = self.mark("a", self.go)
        self.assertTrue(until(lambda: self.lines() == ["a 시작"]))
        second = self.mark("b")
        self.assertTrue(until(lambda: "b(앞에 a)" in heavy.describe()), heavy.describe())
        third = self.mark("c")
        self.assertTrue(until(lambda: "b(앞에 a) → c(앞에 a, b)" in heavy.describe()), heavy.describe())
        self.assertRegex(heavy.describe(), r"도는 중: a \d+분째")
        self.go.touch()
        self.assertEqual([child.wait(WAIT_SECONDS) for child in (first, second, third)], [0, 0, 0])
        self.assertEqual(self.lines(), [f"{who} {step}" for who in "abc" for step in ("시작", "끝")])
        self.assertIn("도는 중: 없음 | 기다림: 없음", heavy.describe())

    def test_command_that_never_ends_is_stopped_and_gives_the_seat_back(self) -> None:
        with tempfile.TemporaryFile() as out:
            with heavy.seat("a", "멈춘 시험", lambda: heavy.Limit(1, 1), print) as seat:
                begun = time.monotonic()
                code = seat.run([sys.executable, "-c", "import time; time.sleep(600)"], Path.cwd(), out, 1)
            out.seek(0)
            self.assertIn("멈춤", out.read().decode("utf-8"))
        self.assertEqual(code, heavy.TIMED_OUT)
        self.assertLess(time.monotonic() - begun, WAIT_SECONDS)
        self.assertIn("도는 중: 없음", heavy.describe())

    def test_exit_code_and_arguments_pass_through(self) -> None:
        child = self.start("a", sys.executable, "-c", "import sys; print(sys.argv[1:]); sys.exit(37)", "--who", "--", "한 글")
        out = child.communicate(timeout=WAIT_SECONDS)[0]
        self.assertEqual(child.returncode, 37, out)
        self.assertIn("['--who', '--', '한 글']", out)

    @unittest.skipUnless(os.name == "nt", "작업 개체는 윈도우에만 있음")
    def test_killed_owner_frees_the_seat_and_takes_its_children_along(self) -> None:
        owner = self.start("a", sys.executable, "-c", GRANDCHILD, MARK, str(self.log), "a", str(self.go))
        self.assertTrue(until(lambda: self.lines() == ["a 시작"]))
        dead = self.mark("줄에서 죽음")
        self.assertTrue(until(lambda: "줄에서 죽음" in heavy.describe()))
        after = self.mark("b")
        self.assertTrue(until(lambda: "b(" in heavy.describe()))
        dead.kill()
        owner.kill()
        self.assertEqual(after.wait(WAIT_SECONDS), 0)
        self.assertEqual(self.lines(), ["a 시작", "b 시작", "b 끝"])
        self.assertTrue(until(self.log_is_closed), "주인이 죽으면 로그를 연 손자도 죽는다")

    @unittest.skipUnless(os.name == "nt", "작업 개체는 윈도우에만 있음")
    def test_grandchild_is_limited(self) -> None:
        out = self.start("a", sys.executable, "-c", GRANDCHILD, REPORT).communicate(timeout=WAIT_SECONDS)[0]
        self.assertIn(f"{heavy.BELOW_NORMAL} 2", out)

    def test_waits_while_playmode_runs_but_playmode_does_not_wait(self) -> None:
        with heavy.playing("묶음"):
            child = self.mark("a", self.go)
            self.assertTrue(until(lambda: "a(묶음의 PlayMode 시험이 끝나야 함)" in heavy.describe()), heavy.describe())
            time.sleep(heavy.POLL_SECONDS * 2)
            self.assertEqual(self.lines(), [])
        self.assertTrue(until(lambda: self.lines() == ["a 시작"]))
        with heavy.playing("묶음"):
            self.assertEqual(self.lines(), ["a 시작"], "무거운 시험이 도는 중에도 바로 시작한다")
        self.go.touch()
        self.assertEqual(child.wait(WAIT_SECONDS), 0)

    def test_inside_a_seat_does_not_wait_for_itself(self) -> None:
        inner = [sys.executable, CREW, "heavy", "--", sys.executable, "-c", MARK, str(self.log), "안"]
        self.assertEqual(self.start("밖", *inner).wait(WAIT_SECONDS), 0)
        self.assertEqual(self.lines(), ["안 시작", "안 끝"])

    def test_leftover_mark_of_a_finished_seat_is_ignored(self) -> None:
        os.environ[heavy.TICKET_ENV] = str(self.here / "줄" / "queue" / "000000001.json")
        with heavy.seat("a", "x", lambda: heavy.Limit(1, 1), lambda _: None) as seat:
            self.assertIn("도는 중: a", heavy.describe())
            self.assertTrue(heavy.is_held(Path(seat.ticket)))

    def test_quick_test_takes_the_seat_and_reports_failure(self) -> None:
        root = self.here
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        seen = root / "seen.json"
        os.environ["SEEN"] = str(seen)
        body = root.parent / f"{root.name}.py"
        self.addCleanup(body.unlink)
        body.write_text("import json,os,sys\njson.dump({k: os.environ.get(k) for k in ('MSBUILDDISABLENODEREUSE', 'UseSharedCompilation', "
                        f"'{heavy.TICKET_ENV}')}}, open(os.environ['SEEN'], 'w'))\nprint('깨진 시험')\nsys.exit(1)\n", encoding="utf-8")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            reason = pure_test.quick_test(root, root, sha, {"quickTest": f'"{Path(sys.executable).as_posix()}" "{body.as_posix()}"'}, "a")
        self.assertIn("깨진 시험", reason or "", said.getvalue())
        env = json.loads(seen.read_text(encoding="utf-8"))
        self.assertEqual((env["MSBUILDDISABLENODEREUSE"], env["UseSharedCompilation"]), ("1", "false"))
        self.assertTrue(env[heavy.TICKET_ENV], "자리 안에서 돌았다")

    def test_threads_come_from_the_end_and_never_exceed_what_is_there(self) -> None:
        self.assertEqual([heavy.lane_threads(0b111111111111, 4, lane) for lane in range(3)], [0b111100000000, 0b11110000, 0b1111])
        self.assertEqual(heavy.lane_threads(0b10110, 1, 1), 0b100)

    @unittest.skipUnless((os.cpu_count() or 1) >= 4, "스레드 4개가 있어야 둘로 나눔")
    def test_two_slots_run_together_on_separate_threads(self) -> None:
        self.setting('{"heavy": {"slots": 2, "threads": 2}}')
        both = [self.mark(who, self.go) for who in "ab"]
        self.assertTrue(until(lambda: len(self.lines()) == 2), "둘이 같이 돈다")
        third = self.mark("c")
        self.assertTrue(until(lambda: "c(앞에" in heavy.describe()), heavy.describe())
        with heavy.locked(heavy.folder() / "state"):
            self.assertEqual(sorted(info["lane"] for _, info in heavy.live(heavy.QUEUE) if info["running"]), [0, 1])
        self.assertEqual(len(self.lines()), 2, "셋째는 기다린다")
        self.go.touch()
        self.assertEqual([child.wait(WAIT_SECONDS) for child in (*both, third)], [0, 0, 0])

    # 2026-12-23: 동시 수를 2로 올렸는데 그 전에 줄에 선 표가 1을 들고 있어 하나씩만 돌았다
    def test_raised_slots_reach_a_seat_already_waiting(self) -> None:
        first = self.mark("a", self.go)
        self.assertTrue(until(lambda: self.lines() == ["a 시작"]))
        second = self.mark("b")
        self.assertTrue(until(lambda: "b(앞에 a)" in heavy.describe()), heavy.describe())
        self.setting('{"heavy": {"slots": 2, "threads": 1}}')
        self.assertTrue(until(lambda: "b 시작" in self.lines()), "올린 동시 수를 기다리던 쪽이 읽어 같이 돈다: " + heavy.describe())
        self.go.touch()
        self.assertEqual([child.wait(WAIT_SECONDS) for child in (first, second)], [0, 0])

    def test_unreadable_setting_while_waiting_keeps_the_last_numbers(self) -> None:
        def broken() -> heavy.Limit:
            raise heavy.settings.SettingError("없음")
        self.assertEqual(heavy.fresh(broken, heavy.Limit(2, 3)), heavy.Limit(2, 3))

    def test_missing_or_bad_numbers_stop_and_say_where_to_write(self) -> None:
        for text in ("{}", '{"heavy": {"slots": 1}}', '{"heavy": {"slots": 0, "threads": 2}}', '{"heavy": {"slots": 1, "threads": "2"}}',
                     '{"heavy": {"slots": true, "threads": 2}}'):
            with self.subTest(text):
                self.setting(text)
                child = self.mark("a")
                out = child.communicate(timeout=WAIT_SECONDS)[0]
                self.assertEqual(child.returncode, 2, out)
                self.assertRegex(out, r'shine\.config\.json 맨 바깥에 "heavy": \{"(slots|threads)": 개수\}')
        self.setting('{"heavy": {"slots": 99, "threads": 99}}')
        self.assertIn("보다 많음", self.mark("a").communicate(timeout=WAIT_SECONDS)[0])
        self.assertEqual(self.lines(), [], "명령은 한 번도 돌지 않았다")

    def test_root_option_borrows_another_projects_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as bare:
            done = subprocess.run([sys.executable, CREW, "heavy", "--root", str(self.here), "--", sys.executable, "-c", "print('돎')"],
                                  cwd=bare, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "돎"), done.stderr)


if __name__ == "__main__":
    unittest.main()
