"""유니티 없는 시험이 통과한 것을 에디터에서 빼기."""

from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import batch  # noqa: E402
import crew  # noqa: E402
import quick  # noqa: E402

TRX = """<?xml version="1.0" encoding="utf-8"?>
<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>{results}</Results>
<TestDefinitions>{tests}</TestDefinitions></TestRun>"""


def trx(*rows: tuple[str, str, str]) -> str:
    results = "".join(f'<UnitTestResult testId="{i}" outcome="{outcome}" />' for i, (_, _, outcome) in enumerate(rows))
    tests = "".join(f'<UnitTest id="{i}"><TestMethod className="{owner}" name="{name}" /></UnitTest>' for i, (owner, name, _) in enumerate(rows))
    return TRX.format(results=results, tests=tests)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


class QuickTests(unittest.TestCase):
    CONFIG = {"integrate": "main", "quickTest": "x", "quickPaths": ["Code"], "quickResults": "Out/quick.trx", "testedPaths": ["Code"]}

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        (self.repo / "Code").mkdir(parents=True)
        (self.repo / "Code" / "a.cs").write_text("1", encoding="utf-8")
        (self.repo / ".gitignore").write_text("Out/\n", encoding="utf-8")
        git(self.repo, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@t"), ("user.name", "t"), ("core.autocrlf", "false")):
            git(self.repo, "config", key, value)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "첫 커밋")

    def results(self, *rows: tuple[str, str, str]) -> Path:
        path = self.repo / "Out" / "quick.trx"
        path.parent.mkdir(exist_ok=True)
        path.write_text(trx(*rows), encoding="utf-8")
        return path

    def keep(self, *names: str) -> None:
        quick.keep(self.repo, quick.key(self.repo, "HEAD", self.CONFIG), {name: 1 for name in names})

    def test_only_methods_whose_every_case_passed_are_kept(self) -> None:
        path = self.results(("T.A", "One(1)", "Passed"), ("T.A", "One(2)", "Passed"), ("T.A", "Half(1)", "Passed"), ("T.A", "Half(2)", "Failed"),
                            ("T.A", "Later", "NotExecuted"), ("T.A+In", "Two", "Passed"))
        self.assertEqual(quick.read(path), {"T.A.One": 2, "T.A+In.Two": 1})

    def test_missing_or_broken_results_give_nothing(self) -> None:
        self.assertIsNone(quick.read(self.repo / "none.trx"))
        broken = self.repo / "broken.trx"
        broken.write_text("<a", encoding="utf-8")
        self.assertIsNone(quick.read(broken))
        self.assertIsNone(quick.read(self.results()))

    def test_pattern_takes_every_case_of_the_method_and_nothing_else(self) -> None:
        pattern = quick.pattern(["T.A.One", "T.A+In.Two", "T.AB.Three"])
        for name in ("T.A.One", 'T.A.One("x.y")', "T.A+In.Two", "T.AB.Three(1)"):
            self.assertTrue(re.search(pattern, name), name)
        for name in ("T", "T.A", "T.A.OneMore", "T.A.Two", "X.T.A.One", "TxA.One", "T.AB.One"):
            self.assertIsNone(re.search(pattern, name), name)

    def test_list_belongs_to_the_content_it_was_made_from(self) -> None:
        self.keep("T.A.One")
        self.assertEqual(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), {"T.A.One": 1})
        (self.repo / "Code" / "a.cs.meta").write_text("", encoding="utf-8")
        self.assertIsNotNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), ".meta는 유니티 없는 시험과 무관")
        (self.repo / "Code" / "b.cs").write_text("2", encoding="utf-8")
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "목록을 만든 뒤 생긴 파일")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "둘째")
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "다른 내용")

    def quick_test(self, code: int, rows: tuple) -> str | None:
        body = self.repo / "Out" / "run.py"
        body.parent.mkdir(exist_ok=True)
        body.write_text(f"import pathlib,sys\nif {bool(rows)}: pathlib.Path('Out/quick.trx').write_text({trx(*rows)!r}, encoding='utf-8')\nsys.exit({code})\n", encoding="utf-8")
        config = {**self.CONFIG, "quickTest": f'"{Path(sys.executable).as_posix()}" Out/run.py'}
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(crew, "heavy_limit", lambda root: crew.heavy.Limit(1, 1)), \
                mock.patch.dict(os.environ, {"SHINE_HEAVY_DIR": str(self.repo.parent / "줄")}):
            return crew.quick_test(self.repo, self.repo, git(self.repo, "rev-parse", "HEAD"), config, "a")

    def test_passing_run_leaves_its_list_and_old_results_are_not_reused(self) -> None:
        self.results(("T.Old", "One", "Passed"))
        self.assertIsNone(self.quick_test(0, ()))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "이번에 안 쓴 결과는 앞선 것")
        self.assertIsNone(self.quick_test(0, (("T.New", "One", "Passed"),)), "목록이 없으면 통과 기록이 있어도 다시 돈다")
        self.assertEqual(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), {"T.New.One": 1})

    def test_failing_run_leaves_no_list(self) -> None:
        self.assertIsNotNone(self.quick_test(1, (("T.New", "One", "Passed"),)))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG))

    def run_batch(self, skips: list, rows: list[str]) -> batch.Outcome:
        tree = self.repo / ".claude" / "worktrees" / "pool_a"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "main")
        git(self.repo, "checkout", "-q", "-b", "a")
        (self.repo / "Code" / "a.cs").write_text("3", encoding="utf-8")
        git(self.repo, "commit", "-qam", "a")
        self.before_batch()
        editor = mock.Mock(prepare=lambda: None, run_tests=lambda groups, skip=None: skips.append(skip) or [batch.TestRow(n, "Passed", 0) for n in rows])
        sub = batch.Submission("a", "a", git(self.repo, "rev-parse", "HEAD"), ["One", "Nowhere"])
        return batch.run_batch(self.repo, tree, "main", [sub], editor, self.CONFIG)["a"]

    def test_batch_leaves_out_what_passed_and_still_counts_it(self) -> None:
        self.before_batch = lambda: self.keep("T.A.One")
        skips = []
        out = self.run_batch(skips, ["T.B.Two"])
        self.assertEqual((out.status, out.total, skips), ("통과", 2, [{"T.A.One": 1}]))
        self.assertIn("Nowhere", out.note)
        self.assertNotIn("One,", out.note)

    def test_batch_without_a_list_runs_everything(self) -> None:
        self.before_batch = lambda: None
        skips = []
        self.assertEqual((self.run_batch(skips, ["T.A.One"]).total, skips), (1, [None]))


if __name__ == "__main__":
    unittest.main()
