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
import heavy  # noqa: E402
import pool_test  # noqa: E402
import pure_test  # noqa: E402
import quick  # noqa: E402
import unity_editor  # noqa: E402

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
        editor = unity_editor.UnityEditor("unity", self.repo, "pool_a")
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
        with mock.patch.object(heavy, "limit_of", lambda root: heavy.Limit(1, 1)), \
                mock.patch.dict(os.environ, {"DRAGON_SHINE_HEAVY_DIR": str(self.repo.parent / "줄")}):
            yield

    def quick_test(self, code: int, rows: tuple) -> str | None:
        self.script(code, rows)
        with contextlib.redirect_stdout(io.StringIO()), self.heavy():
            return pure_test.quick_test(self.repo, self.repo, git(self.repo, "rev-parse", "HEAD"), self.config(), "a")

    def test_passing_run_leaves_its_list_and_old_results_are_not_reused(self) -> None:
        self.results(("T.Old", "One", "Passed"))
        self.assertIsNone(self.quick_test(0, ()))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "이번에 안 쓴 결과는 앞선 것")
        self.assertIsNone(self.quick_test(0, (("T.New", "One", "Passed"),)), "목록이 없으면 통과 기록이 있어도 다시 돈다")
        self.assertEqual(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), {"T.New.One": 1})

    def test_failing_run_leaves_no_list(self) -> None:
        self.assertIsNotNone(self.quick_test(1, (("T.New", "One", "Passed"),)))
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG))

    def compile_run(self, code: int, quick_code: int = 0, with_test: bool = True) -> str | None:
        self.script(quick_code, ())
        body = self.repo / "Out" / "compile.py"
        body.write_text("import pathlib,sys\npathlib.Path('Out/compiled').write_text('x')\n"
                        "print('A.cs(80,13): error CS0103: x  [p.csproj]')\nprint('A.cs(80,13): error CS0103: x  [p.csproj]')\n"
                        f"sys.exit({code})\n", encoding="utf-8")
        config = {**self.config(), "quickCompile": [f'"{Path(sys.executable).as_posix()}" Out/compile.py']}
        if not with_test:
            config.pop("quickTest")
        with contextlib.redirect_stdout(io.StringIO()), self.heavy():
            return pure_test.quick_test(self.repo, self.repo, git(self.repo, "rev-parse", "HEAD"), config, "a")

    def test_compile_error_stops_before_the_pure_tests_and_shows_only_error_lines(self) -> None:
        said = self.compile_run(1)
        self.assertTrue(said.startswith("에디터 없는 컴파일 실패"), said)
        self.assertEqual(said.count("error CS0103"), 1, "같은 오류 줄은 하나로")
        self.assertIsNone(quick.covered(self.repo, self.repo, "HEAD", self.CONFIG), "순수 시험은 돌지 않음")

    def test_compile_pass_goes_on_to_the_pure_tests(self) -> None:
        self.assertIsNotNone(self.compile_run(0, quick_code=1), "순수 시험 실패는 그대로 실패")
        self.assertIsNone(self.compile_run(0, quick_code=0))

    def test_compile_only_pass_is_remembered_for_the_same_content(self) -> None:
        self.assertIsNone(self.compile_run(0, with_test=False))
        (self.repo / "Out" / "compiled").unlink()
        self.assertIsNone(self.compile_run(0, with_test=False))
        self.assertFalse((self.repo / "Out" / "compiled").exists(), "같은 내용은 다시 컴파일하지 않음")

    def after_quick(self, code: int, rows: tuple, failed: bool = False) -> tuple[int, list, str]:
        skips = []
        editor = mock.Mock(run_tests=lambda groups, skip=None: skips.append(skip) or [batch.TestRow("T.B.Two", "Failed" if failed else "Passed", 0)])
        self.script(code, rows)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.heavy():
            reason = pool_test.quick_first(self.repo, self.repo, "a", self.config())
            return pool_test.run_rest(self.repo, self.repo, editor, self.config(), reason), skips, said.getvalue()

    def test_pool_test_runs_only_the_rest_after_passing(self) -> None:
        code, skips, said = self.after_quick(0, (("T.A", "One", "Passed"),))
        self.assertEqual((code, skips), (0, [{"T.A.One": 1}]))
        self.assertIn("에디터 1 + 뺀 것 1 = 2", said)

    def test_pool_test_rest_stays_whole_with_the_area_switch_on(self) -> None:
        groups = []
        editor = mock.Mock(run_tests=lambda chosen, skip=None: groups.append(chosen) or [batch.TestRow("T.B.Two", "Passed", 0)])
        self.script(0, (("T.A", "One", "Passed"),))
        config = {**self.config(), "areaMode": "changed", "areas": {"전투": {"paths": ["Code/"], "editmode": ["Battle"], "playmode": ["P"]}}}
        with contextlib.redirect_stdout(io.StringIO()), self.heavy():
            reason = pool_test.quick_first(self.repo, self.repo, "a", config)
            self.assertEqual(pool_test.run_rest(self.repo, self.repo, editor, config, reason), 0)
        self.assertEqual(groups, [None], "통합 검증(pool test --rest)은 늘 전체")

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

    def run_batch(self, skips: list, rows: list[str], pure=None) -> batch.Outcome:
        tree = self.repo / ".claude" / "worktrees" / "pool_a"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "main")
        git(self.repo, "checkout", "-q", "-b", "a")
        (self.repo / "Code" / "a.cs").write_text("3", encoding="utf-8")
        git(self.repo, "commit", "-qam", "a")
        self.before_batch()
        editor = mock.Mock(prepare=lambda: None, run_tests=lambda groups, skip=None: skips.append(skip) or [batch.TestRow(n, "Passed", 0) for n in rows])
        sub = batch.Submission("a", "a", git(self.repo, "rev-parse", "HEAD"), ["One", "Nowhere"])
        return batch.run_batch(self.repo, tree, "main", [sub], editor, self.CONFIG, pure=pure)["a"]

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

    def test_batch_runs_pure_tests_on_the_merged_commit_while_the_editor_builds(self) -> None:
        called = []

        def pure(sha: str) -> None:
            called.append(sha)
            quick.keep(self.repo, quick.key(self.repo, sha, self.CONFIG), {"T.A.One": 3})

        self.before_batch = lambda: None
        skips = []
        out = self.run_batch(skips, ["T.B.Two"], pure)
        self.assertEqual((out.status, out.total, skips, len(called)), ("통과", 4, [{"T.A.One": 3}], 1))

    def test_batch_does_not_rerun_pure_tests_with_a_list(self) -> None:
        self.before_batch = lambda: self.keep("T.A.One")
        called, skips = [], []
        self.run_batch(skips, ["T.B.Two"], called.append)
        self.assertEqual((called, skips), ([], [{"T.A.One": 1}]))

    def test_batch_runs_everything_when_merged_pure_tests_fail(self) -> None:
        self.before_batch = lambda: None
        skips = []
        out = self.run_batch(skips, ["T.A.One"], lambda sha: "유니티 없는 시험 실패:\nT.A.One")
        self.assertEqual((out.status, skips), ("통과", [None]))
        self.assertIn("에디터가 전부 돌림", out.note)

    def test_full_editor_pass_is_kept_for_the_commit_only_when_clean(self) -> None:
        sha = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.after_quick(0, (("T.A", "One", "Passed"),))[0], 0)
        self.assertEqual(batch.full_passed(self.repo, self.repo, sha, self.CONFIG)["total"], 2)
        (self.repo / "Code" / "a.cs").write_text("바뀜", encoding="utf-8")
        git(self.repo, "commit", "-qam", "둘째")
        (self.repo / "Code" / "b.cs").write_text("안 올림", encoding="utf-8")
        self.after_quick(0, ())
        self.assertIsNone(batch.full_passed(self.repo, self.repo, "HEAD", self.CONFIG), "커밋 안 한 파일이 있으면 남기지 않음")

    def test_pure_test_command_runs_once_and_reports_what_the_editor_leaves_out(self) -> None:
        (self.repo / "docs").mkdir()
        self.script(0, (("T.A", "One", "Passed"),))
        config = self.config()
        (self.repo / "docs" / "shine.config.json").write_text(json.dumps({"batch": config}), encoding="utf-8")
        git(self.repo, "add", "docs")
        git(self.repo, "commit", "-qm", "설정")
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.heavy(), contextlib.chdir(self.repo):
            self.assertEqual(crew.main(["pure-test", "--root", str(self.repo), "--who", "a"]), 0)
            (self.repo / "Out" / "run.py").write_text("raise SystemExit(1)", encoding="utf-8")
            self.assertEqual(crew.main(["pure-test", "--root", str(self.repo), "--who", "a"]), 0, "같은 내용은 다시 돌리지 않음")
        self.assertIn("에디터에서 뺄 시험 1개", said.getvalue())


if __name__ == "__main__":
    unittest.main()
