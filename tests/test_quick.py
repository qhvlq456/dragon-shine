"""유니티 없는 시험이 통과한 것을 에디터에서 빼기."""

from __future__ import annotations

import contextlib
import io
import json
import os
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

    def test_editor_gets_one_exact_name_per_line(self) -> None:
        editor = crew.UnityEditor("unity", self.repo, "pool_a")
        editor.result.parent.mkdir(parents=True)
        sent = []
        editor.call = lambda *args, timeout: sent.extend(args) or editor.result.write_text("Passed\t0.1\tT.B.Two\n", encoding="utf-8") and mock.Mock(returncode=0)
        for skip, text in (({"T.A.One": 2, "T.A+In.Two": 1}, "T.A.One\nT.A+In.Two"), (None, "")):
            sent.clear()
            self.assertEqual([row.name for row in editor.run_tests(None, skip)], ["T.B.Two"])
            self.assertEqual(Path(json.loads(sent[-1])[3]).read_text(encoding="utf-8"), text)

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

    def script(self, code: int, rows: tuple) -> None:
        body = self.repo / "Out" / "run.py"
        body.parent.mkdir(exist_ok=True)
        body.write_text(f"import pathlib,sys\nif {bool(rows)}: pathlib.Path('Out/quick.trx').write_text({trx(*rows)!r}, encoding='utf-8')\nsys.exit({code})\n", encoding="utf-8")

    def config(self) -> dict:
        return {**self.CONFIG, "quickTest": f'"{Path(sys.executable).as_posix()}" Out/run.py'}

    @contextlib.contextmanager
    def heavy(self):
        with mock.patch.object(crew, "heavy_limit", lambda root: crew.heavy.Limit(1, 1)), \
                mock.patch.dict(os.environ, {"DRAGON_SHINE_HEAVY_DIR": str(self.repo.parent / "줄")}):
            yield

    def quick_test(self, code: int, rows: tuple) -> str | None:
        self.script(code, rows)
        with contextlib.redirect_stdout(io.StringIO()), self.heavy():
            return crew.quick_test(self.repo, self.repo, git(self.repo, "rev-parse", "HEAD"), self.config(), "a")

    def test_passing_run_leaves_its_list_and_old_results_are_not_reused(self) -> None:
        self.results(("T.Old", "One", "Passed"))
        self.assertIsNone(self.quick_test(0, ()))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "이번에 안 쓴 결과는 앞선 것")
        self.assertIsNone(self.quick_test(0, (("T.New", "One", "Passed"),)), "목록이 없으면 통과 기록이 있어도 다시 돈다")
        self.assertEqual(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), {"T.New.One": 1})

    def test_failing_run_leaves_no_list(self) -> None:
        self.assertIsNotNone(self.quick_test(1, (("T.New", "One", "Passed"),)))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG))

    def after_quick(self, code: int, rows: tuple, failed: bool = False) -> tuple[int, list, str]:
        skips = []
        editor = mock.Mock(run_tests=lambda groups, skip=None: skips.append(skip) or [batch.TestRow("T.B.Two", "Failed" if failed else "Passed", 0)])
        self.script(code, rows)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.heavy():
            reason = crew.quick_first(self.repo, self.repo, "a", self.config())
            return crew.run_rest(self.repo, self.repo, editor, self.config(), reason), skips, said.getvalue()

    def test_pool_test_runs_only_the_rest_after_passing(self) -> None:
        code, skips, said = self.after_quick(0, (("T.A", "One", "Passed"),))
        self.assertEqual((code, skips), (0, [{"T.A.One": 1}]))
        self.assertIn("에디터 1 + 뺀 것 1 = 2", said)

    def test_pool_test_runs_everything_and_fails_when_quick_fails(self) -> None:
        code, skips, _ = self.after_quick(1, (("T.A", "One", "Passed"),))
        self.assertEqual((code, skips), (1, [None]))

    def test_pool_test_runs_everything_without_a_list(self) -> None:
        self.assertEqual(self.after_quick(0, ())[:2], (0, [None]))
        self.assertEqual(self.after_quick(0, (), failed=True)[0], 1)

    def test_baked_files_do_not_stop_the_quick_run(self) -> None:
        (self.repo / "scene.txt").write_text("1", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "씬")
        (self.repo / "scene.txt").write_text("구움", encoding="utf-8")
        self.assertEqual(self.after_quick(0, (("T.A", "One", "Passed"),))[1], [{"T.A.One": 1}])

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
