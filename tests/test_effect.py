import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import effect  # noqa: E402
import pool_log  # noqa: E402

START, END = datetime(2026, 1, 1, 0, 0), datetime(2026, 1, 1, 12, 0)


def answer(message_id: str, at: datetime, usage: dict) -> str:
    return json.dumps({"type": "assistant", "timestamp": at.astimezone().isoformat(), "message": {"id": message_id, "usage": usage}})


class EffectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "game"
        self.root.mkdir()
        self.home = Path(self.temp.name).resolve() / "home"

    def test_pool_counts_only_the_window(self):
        for hour, step, seconds in ((1, "자리", 600), (2, "시험", 300), (13, "자리", 999)):  # 13시는 구간 밖
            pool_log.record(self.root, "a", "x", step, seconds, datetime(2026, 1, 1, hour))
        numbers = effect.pool_numbers(self.root, START, END)
        self.assertEqual((numbers["자리 횟수"], numbers["자리 분"], numbers["시험 분"]), (1, 10.0, 5.0))

    def test_repeated_answer_counts_once_and_other_projects_are_left_out(self):
        prefix = re.sub(r"[^A-Za-z0-9]", "-", str(self.root))
        one = answer("m1", datetime(2026, 1, 1, 3), {"output_tokens": 10, "input_tokens": 2, "cache_read_input_tokens": 100})
        split = answer("m2", datetime(2026, 1, 1, 4), {"output_tokens": 0, "iterations": [{"output_tokens": 7, "cache_creation_input_tokens": 5}]})
        for folder, lines in ((prefix, [one, one]), (prefix + "--worktree", [one, split]), (prefix + "Other", [answer("m3", datetime(2026, 1, 1, 3), {"output_tokens": 999})])):
            (self.home / folder).mkdir(parents=True)
            (self.home / folder / "s.jsonl").write_text("\n".join(lines), encoding="utf-8")
        numbers = effect.token_numbers(self.home, self.root, START, END)
        self.assertEqual(list(numbers.values()), [2, 17, 7, 100])

    def test_compare_says_which_way_is_better(self):
        base = dict.fromkeys(effect.FIELDS, 10) | {"이름": "전", "자리 분": 100, "시험 분": 40}
        now = base | {"이름": "후", "자리 분": 50}
        text = effect.compare(base, now)
        self.assertIn("| 자리 시간 중 시험(%) | 40.0 | 80.0 | +100% 좋아짐 |", text)
        self.assertIn("| 한 번 잡을 때(분) | 10.0 | 5.0 | -50% 좋아짐 |", text)
        self.assertIn("잴 수 없음", effect.compare(base, now | {"통합 커밋": 0}))

    def test_same_label_replaces_its_row(self):
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "a"]):
            subprocess.run(["git", "-C", str(self.root), *args], check=True)
        out = self.root / "effect.csv"
        call = ["--root", str(self.root), "--from", "2026-01-01T00:00", "--to", "2026-01-01T12:00", "--csv", str(out), "--home", str(self.home)]
        for label in ("전", "후", "후"):
            effect.main([*call, "--label", label])
        self.assertEqual(len(out.read_text(encoding="utf-8").splitlines()), 3)

    def test_commits_count_when_they_land_not_when_they_were_made(self):
        def git(hour, *args):
            stamp = f"{int(datetime(2026, 1, 1, hour).timestamp())} +0000"
            subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True, env=os.environ | {"GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_DATE": stamp})

        def commit(hour, name):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("x", encoding="utf-8")
            git(hour, "add", name)
            git(hour, "commit", "-q", "-m", name)

        git(1, "init", "-q", "-b", "main")
        commit(1, "Assets/a")
        git(1, "checkout", "-q", "-b", "work")
        commit(2, "Assets/b")  # 2시에 만들었지만 5시에 합쳐짐
        git(2, "checkout", "-q", "main")
        commit(3, "docs/c")
        git(5, "merge", "-q", "--no-ff", "-m", "merge", "work")
        at = lambda hour: datetime(2026, 1, 1, hour)
        self.assertEqual(effect.commits(self.root, "main", at(1), at(4), ["Assets"]), 0)
        self.assertEqual(effect.commits(self.root, "main", at(4), at(6), ["Assets"]), 1)
        self.assertEqual(effect.commits(self.root, "main", at(1), at(4), []), 1)


if __name__ == "__main__":
    unittest.main()
