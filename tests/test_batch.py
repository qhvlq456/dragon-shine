"""묶음 검증(batch.py)·걸린 시간 기록(pool_log.py) 회귀 테스트. 에디터는 가짜로, git은 진짜로 쓴다."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
os.environ["DIALOG_GUARD_OFF"] = "1"

import batch  # noqa: E402
import gitcmd  # noqa: E402
import heavy  # noqa: E402
import pool_log  # noqa: E402
import shine_files  # noqa: E402

os.environ["DRAGON_SHINE_HEAVY_DIR"] = tempfile.mkdtemp()  # 진짜 무거운 시험 줄과 섞이지 않게


def git(cwd: Path, *args: str) -> str:
    return gitcmd.must(cwd, *args)


class FakeEditor:
    """트리 내용을 보고 실패를 흉내 낸다: rules = {시험 이름: (트리) -> 실패 글 또는 None}."""

    def __init__(self, tree: Path, rules: dict) -> None:
        self.tree, self.rules = tree, rules
        self.calls: list[str] = []
        self.compile_error = lambda tree: None

    def prepare(self) -> str | None:
        self.calls.append("prepare")
        for source in self.tree.glob("Assets/*.cs"):  # 에디터처럼 새 파일의 .meta를 만든다
            meta = source.with_name(source.name + ".meta")
            if not meta.exists():
                meta.write_text("guid", encoding="utf-8")
        return self.compile_error(self.tree)

    def bake(self, codes: list[str]) -> str | None:
        self.calls.append("bake")
        (self.tree / "Assets" / "Game.unity").write_text("구움", encoding="utf-8")
        (self.tree / "Assets" / "Font.asset").write_text("무시할 것", encoding="utf-8")
        return None

    def run_tests(self, groups: list[str] | None) -> list[batch.TestRow] | None:
        self.calls.append("full" if groups is None else "some")
        names = [n for n in self.rules if groups is None or any(re.search(g, n) for g in groups)]
        return [batch.TestRow(n, "Failed" if self.rules[n](self.tree) else "Passed", 0.1, self.rules[n](self.tree) or "") for n in names]

    def run_playmode(self, name: str) -> list[batch.TestRow] | None:
        self.calls.append("play")
        return [batch.TestRow(name, "Passed", 1, "")]


class BatchTests(unittest.TestCase):
    CONFIG = {"integrate": "main", "bake": ["굽기"], "generatedIgnore": ["Assets/Font*"], "testedPaths": ["Assets"], "generated": ["Assets/*.unity"]}

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = Path(self.temp.name) / "repo"
        (self.repo / "Assets").mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@t")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "core.autocrlf", "false")
        (self.repo / "Assets" / "base.txt").write_text("1\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "첫 커밋")
        self.tree = self.repo / ".claude" / "worktrees" / "pool_a"
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.tree), "main")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def branch(self, name: str, file: str, text: str, **extra) -> batch.Submission:
        git(self.repo, "checkout", "-q", "-b", name, "main")
        (self.repo / "Assets" / file).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / "Assets" / file).write_text(text, encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", name)
        sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        return batch.Submission(who=name, branch=name, sha=sha, **extra)

    def run_batch(self, subs, rules, editor=None):
        self.editor = editor or FakeEditor(self.tree, rules)
        return batch.run_batch(self.repo, self.tree, "main", subs, self.editor, self.CONFIG)

    def test_all_pass_in_one_run_and_meta_comes_back(self) -> None:
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual([out[w].status for w in "ab"], ["통과", "통과"])
        self.assertEqual(self.editor.calls, ["prepare", "full"], "새로 고침·시험 한 번씩, 굽기 없음")
        files = git(self.repo, "ls-tree", "-r", "--name-only", out["a"].ref).splitlines()
        self.assertIn("Assets/A.cs.meta", files)
        self.assertIn("Assets/B.cs.meta", files)
        self.assertEqual(out["a"].ref, out["b"].ref)

    def test_before_tests_codes_run_after_bake_even_without_bake(self) -> None:
        config = {**self.CONFIG, "beforeTests": ["맞추기"]}
        for name, bake, expected in (("a", False, [["맞추기"]]), ("b", True, [["굽기"], ["맞추기"]])):
            editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
            ran, plain = [], editor.bake
            editor.bake = lambda codes: ran.append(codes) or plain(codes)
            subs = [self.branch(name, f"{name.upper()}.cs", name, bake=bake)]
            out = batch.run_batch(self.repo, self.tree, "main", subs, editor, config)
            self.assertEqual(out[name].status, "통과")
            self.assertEqual(ran, expected)
            self.assertEqual(editor.calls[-1], "full", "맞춘 뒤에 시험")

    def test_code_change_runs_whole_playmode_without_names(self) -> None:
        config = {**self.CONFIG, "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"]}
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        names, plain = [], editor.run_playmode
        editor.run_playmode = lambda name: names.append(name) or plain(name)
        out = batch.run_batch(self.repo, self.tree, "main", [self.branch("a", "A.cs", "a")], editor, config)
        self.assertEqual(out["a"].status, "통과")
        self.assertEqual(names, ["Game.Tests"], "이름을 안 올려도 바뀐 화면·코드면 PlayMode 전체")

    def test_whole_playmode_failure_fails_the_batch(self) -> None:
        config = {**self.CONFIG, "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"]}
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        editor.run_playmode = lambda name: [batch.TestRow("P.Window", "Failed", 1, "창이 안 열림")]
        out = batch.run_batch(self.repo, self.tree, "main", [self.branch("a", "A.cs", "a")], editor, config)
        self.assertEqual(out["a"].status, "실패")
        self.assertEqual([n for n, _ in out["a"].failures], ["P.Window"])

    def whole_play(self, subs: list, broken) -> tuple[dict, list[str]]:
        """PlayMode 전체가 broken(트리, 시험 이름)이 참인 시험에서 떨어진다. 돈 이름들도 돌려준다."""
        config = {**self.CONFIG, "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"]}
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        names = []

        def play(name):
            names.append(name)
            tests = ["P.Window", "P.Alpha.X", "P.Beta.Y"] if name == "Game.Tests" else [name]
            return [batch.TestRow(t, "Failed" if broken(self.tree, t) else "Passed", 1, "창이 안 열림") for t in tests]

        editor.run_playmode = play
        return batch.run_batch(self.repo, self.tree, "main", subs, editor, config), names

    def test_playmode_failure_of_one_branch_fails_only_that_branch(self) -> None:
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        out, names = self.whole_play(subs, lambda tree, test: test == "P.Window" and (tree / "Assets" / "B.cs").exists())
        self.assertEqual([(out[w].status, out[w].stage) for w in "ab"], [("통과", ""), ("실패", "PlayMode")])
        self.assertEqual([n for n, _ in out["b"].failures], ["P.Window"])
        self.assertIn("이 분기를 빼면 통과함", out["b"].note)
        self.assertEqual(names, ["Game.Tests", "P.Window", "P.Window"], "실패한 시험만 다시 돈다")
        self.assertIn("PlayMode 실패를 가리려고 2번 다시 돎", out["a"].note)
        files = git(self.repo, "ls-tree", "-r", "--name-only", out["a"].ref).splitlines()
        self.assertNotIn("Assets/B.cs", files)
        self.assertIsNone(batch.full_passed(self.repo, self.repo, out["a"].ref, self.CONFIG), "분기를 뺀 결과는 통합 전체 통과로 치지 않음")

    def test_playmode_failure_that_stays_without_any_branch_fails_all(self) -> None:
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        out, names = self.whole_play(subs, lambda tree, test: test == "P.Window")
        self.assertEqual([out[w].status for w in "ab"], ["실패", "실패"])
        self.assertIn("누구 것인지 가리지 못함", out["a"].note)
        self.assertIn("PlayMode 실패를 가리려고 2번 다시 돎", out["b"].note)
        self.assertEqual(len(names), 3)

    def test_playmode_failure_of_one_branch_batch_is_as_before(self) -> None:
        out, names = self.whole_play([self.branch("a", "A.cs", "a")], lambda tree, test: test == "P.Window")
        self.assertEqual((out["a"].status, out["a"].stage), ("실패", "PlayMode"))
        self.assertIn("누구 것인지 가리지 않음", out["a"].note)
        self.assertNotIn("다시 돎", out["a"].note)
        self.assertEqual(names, ["Game.Tests"], "다시 돌지 않음")

    def test_playmode_retries_stop_at_the_number_of_branches(self) -> None:
        # 두 실패가 a·b 필터에 맞아 {a, b}를 먼저 빼 보고, 그 뒤 하나씩: 가능한 4번 가운데 실린 분기 수(3)까지만
        subs = [self.branch("a", "A.cs", "a", filters=["Alpha"]), self.branch("b", "B.cs", "b", filters=["Beta"]), self.branch("c", "C.cs", "c")]
        out, names = self.whole_play(subs, lambda tree, test: test in ("P.Alpha.X", "P.Beta.Y"))
        self.assertEqual([out[w].status for w in "abc"], ["실패"] * 3)
        self.assertEqual(names.count("Game.Tests"), 1)
        self.assertEqual(len(names), 1 + 3 * 2, "다시 돌 때마다 실패한 두 시험만")
        self.assertIn("PlayMode 실패를 가리려고 3번 다시 돎", out["c"].note)

    def test_change_outside_playmode_paths_skips_whole_playmode(self) -> None:
        config = {**self.CONFIG, "playmodeAll": "Game.Tests", "playmodePaths": ["Assets/Scripts"]}
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        out = batch.run_batch(self.repo, self.tree, "main", [self.branch("a", "A.cs", "a")], editor, config)
        self.assertEqual(out["a"].status, "통과")
        self.assertNotIn("play", editor.calls)

    AREAS = {"areaMode": "changed", "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"], "playmodeCommon": ["CommonPlay"], "areas": {
        "전투": {"paths": ["Assets/Battle/"], "playmode": ["BattlePlay", "SkillPlay"]},
        "UI": {"paths": ["Assets/Ui/", "Assets/Art/*.png"], "playmode": ["UiPlay"]},
        "시험": {"paths": ["Assets/Tests/"], "playmode": []}}}

    def play_names(self, subs: list, config: dict, rows=None) -> tuple[dict, list[str]]:
        """PlayMode로 돈 이름들. rows를 주면 그 결과를 돌려준다."""
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        names, plain = [], editor.run_playmode
        editor.run_playmode = lambda name: names.append(name) or (rows(name) if rows else plain(name))
        return batch.run_batch(self.repo, self.tree, "main", subs, editor, {**self.CONFIG, **config}), names

    def test_changed_area_runs_its_playmode_and_the_common_one_only(self) -> None:
        out, names = self.play_names([self.branch("a", "Battle/A.cs", "a")], self.AREAS)
        self.assertEqual(out["a"].status, "통과")
        self.assertEqual(names, ["CommonPlay", "BattlePlay", "SkillPlay"], "전체(Game.Tests)는 돌지 않음")
        self.assertIn("전투", out["a"].note)
        self.assertIn("전체 통과 기록 아님", out["a"].note)

    def test_areas_of_every_branch_are_added_up(self) -> None:
        subs = [self.branch("a", "Battle/A.cs", "a"), self.branch("b", "Art/icon.png", "b"), self.branch("c", "Tests/T.cs", "c")]
        out, names = self.play_names(subs, self.AREAS)
        self.assertEqual([out[w].status for w in "abc"], ["통과"] * 3)
        self.assertEqual(names, ["CommonPlay", "BattlePlay", "SkillPlay", "UiPlay"])

    def test_file_of_no_area_runs_whole_playmode(self) -> None:
        subs = [self.branch("a", "Battle/A.cs", "a"), self.branch("b", "Framework/Pool.cs", "b")]
        out, names = self.play_names(subs, self.AREAS)
        self.assertEqual(names, ["Game.Tests"], "어느 분야에도 안 맞는 파일이 하나라도 있으면 전체")
        self.assertNotIn("전체 통과 기록 아님", out["a"].note)
        self.assertTrue(batch.full_passed(self.repo, self.repo, out["a"].ref, {**self.CONFIG, **self.AREAS}))

    def test_area_pass_is_not_kept_as_a_full_pass(self) -> None:
        sub = self.branch("a", "Battle/A.cs", "a")
        out, _ = self.play_names([sub], self.AREAS)
        self.assertIsNone(batch.full_passed(self.repo, self.repo, out["a"].ref, {**self.CONFIG, **self.AREAS}), "main push 지킴이가 보는 기록")
        self.assertIsNone(batch.full_passed(self.repo, self.repo, sub.sha, {**self.CONFIG, **self.AREAS}))
        out, names = self.play_names([sub], self.AREAS)
        self.assertEqual(names, ["CommonPlay", "BattlePlay", "SkillPlay"], "기록이 없으니 같은 내용도 다시 돈다")
        self.assertNotIn("이미", out["a"].note)

    def test_without_the_area_table_whole_playmode_runs_and_is_kept(self) -> None:
        config = {"areaMode": "changed", "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"], "playmodeCommon": ["CommonPlay"]}
        out, names = self.play_names([self.branch("a", "Battle/A.cs", "a")], config)
        self.assertEqual(names, ["Game.Tests"])
        self.assertTrue(batch.full_passed(self.repo, self.repo, out["a"].ref, {**self.CONFIG, **config}))

    def test_area_playmode_failure_fails_the_batch_and_names_the_area(self) -> None:
        rows = lambda name: [batch.TestRow("P.Window", "Failed", 1, "창이 안 열림")] if name == "CommonPlay" else [batch.TestRow(name, "Passed", 1)]  # noqa: E731
        out, names = self.play_names([self.branch("a", "Ui/A.cs", "a")], self.AREAS, rows)
        self.assertEqual((out["a"].status, out["a"].stage), ("실패", "PlayMode"))
        self.assertEqual([n for n, _ in out["a"].failures], ["P.Window"])
        self.assertEqual(names, ["CommonPlay", "UiPlay"], "하나가 떨어져도 고른 것은 끝까지 돈다")
        self.assertIn("UI", out["a"].note)

    def test_area_playmode_that_does_not_run_is_a_failure(self) -> None:
        out, _ = self.play_names([self.branch("a", "Ui/A.cs", "a")], self.AREAS, lambda name: None)
        self.assertEqual(out["a"].status, "실패")
        self.assertIn(("UiPlay", "돌지 않음"), out["a"].failures)

    def test_baked_files_follow_their_sources_only_when_the_batch_bakes(self) -> None:
        for name, bake, expected in (("a", True, ["CommonPlay", "BattlePlay", "SkillPlay"]), ("b", False, ["Game.Tests"])):
            sub = self.branch(name, f"Battle/{name}.cs", name, bake=bake)
            git(self.repo, "checkout", "-q", name)
            (self.repo / "Assets" / "Game.unity").write_text(f"{name}가 구움", encoding="utf-8")
            git(self.repo, "add", ".")
            git(self.repo, "commit", "-qm", "구운 씬")
            sub.sha = git(self.repo, "rev-parse", "HEAD")
            git(self.repo, "checkout", "-q", "main")
            _, names = self.play_names([sub], self.AREAS)
            self.assertEqual(names, expected, "굽지 않는 묶음에 든 씬은 손으로 고친 것일 수 있어 전체")

    def test_only_baked_files_changed_runs_whole_playmode(self) -> None:
        _, names = self.play_names([self.branch("a", "Game.unity", "손으로 고침", bake=True)], self.AREAS)
        self.assertEqual(names, ["Game.Tests"])

    def test_name_the_branch_already_ran_is_not_run_again_for_the_area(self) -> None:
        _, names = self.play_names([self.branch("a", "Battle/A.cs", "a", playmode=["BattlePlay", "P.Mine"])], self.AREAS)
        self.assertEqual(names, ["BattlePlay", "P.Mine", "CommonPlay", "SkillPlay"])

    def test_branch_that_failed_its_own_playmode_still_counts_for_the_areas(self) -> None:
        subs = [self.branch("a", "Framework/Pool.cs", "a", playmode=["P.Mine"]), self.branch("b", "Battle/B.cs", "b")]
        rows = lambda name: [batch.TestRow(name, "Failed" if name == "P.Mine" else "Passed", 1, "")]  # noqa: E731
        out, names = self.play_names(subs, self.AREAS, rows)
        self.assertEqual((out["a"].status, out["b"].status), ("실패", "통과"))
        self.assertEqual(names, ["P.Mine", "Game.Tests"], "a의 파일도 묶음 커밋에 남아 있어 전체를 돈다")

    def test_change_outside_playmode_paths_and_areas_runs_no_playmode(self) -> None:
        config = {**self.AREAS, "playmodePaths": ["Assets/Scripts"]}
        out, names = self.play_names([self.branch("a", "Other/A.cs", "a")], config)
        self.assertEqual((out["a"].status, names), ("통과", []))
        self.assertTrue(batch.full_passed(self.repo, self.repo, out["a"].ref, {**self.CONFIG, **config}), "PlayMode가 볼 것이 없는 묶음은 지금처럼 기록")

    def test_switch_off_keeps_todays_whole_run_and_output(self) -> None:
        off = {key: value for key, value in self.AREAS.items() if key != "areaMode"}
        for config in (off, {**off, "areaMode": "all"}):
            out, names = self.play_names([self.branch(f"a{len(config)}", "Battle/A.cs", f"a{len(config)}")], config)
            plain, plain_names = self.play_names([self.branch(f"b{len(config)}", "Battle/A.cs", f"b{len(config)}")], {"playmodeAll": "Game.Tests", "playmodePaths": ["Assets"]})
            mine, theirs = out[f"a{len(config)}"], plain[f"b{len(config)}"]
            self.assertEqual(names, ["Game.Tests"], "분야 표가 있어도 스위치가 꺼져 있으면 전체")
            self.assertEqual((names, mine.status, mine.note, mine.total), (plain_names, theirs.status, theirs.note, theirs.total), "분야 표 없을 때와 출력이 같음")
            self.assertNotIn("돎", mine.note)
            self.assertTrue(batch.full_passed(self.repo, self.repo, mine.ref, {**self.CONFIG, **config}))

    def area_run(self, subs: list, config: dict, rules: dict | None = None) -> tuple[dict, list[str], FakeEditor]:
        editor = FakeEditor(self.tree, rules or {"T.One": lambda tree: None})
        names, plain = [], editor.run_playmode
        editor.run_playmode = lambda name: names.append(name) or plain(name)
        return batch.run_batch(self.repo, self.tree, "main", subs, editor, {**self.CONFIG, **config}), names, editor

    def test_scope_line_names_the_areas_that_ran(self) -> None:
        out, _ = self.play_names([self.branch("a", "Battle/A.cs", "a")], self.AREAS)
        self.assertTrue(out["a"].note.startswith("분야만 돎(전투·공통)"), out["a"].note)
        subs = [self.branch("b", "Battle/B.cs", "b"), self.branch("c", "Ui/C.cs", "c")]
        out, _ = self.play_names(subs, self.AREAS)
        self.assertTrue(out["b"].note.startswith("분야만 돎(전투·UI·공통)"), "여러 사람 묶음은 분야의 합")

    def test_file_of_no_area_makes_it_whole_and_says_which(self) -> None:
        subs = [self.branch("a", "Battle/A.cs", "a")] + [self.branch(f"x{n}", f"Framework/F{n}.cs", "x") for n in range(4)]
        out, names = self.play_names(subs, self.AREAS)
        self.assertEqual(names, ["Game.Tests"])
        self.assertTrue(out["a"].note.startswith("전체 돎(분야 밖 파일: Assets/Framework/F0.cs, Assets/Framework/F1.cs, Assets/Framework/F2.cs 외 1개)"), out["a"].note)

    def test_integrate_check_is_always_whole(self) -> None:
        for who, branch in (("main", "x"), ("메인", "main")):
            sub = self.branch(f"m{len(who)}", "Battle/A.cs", who)
            sub.who, sub.branch = who, branch
            out, names, _ = self.area_run([sub], self.AREAS)
            self.assertEqual(names, ["Game.Tests"], "통합 검증은 스위치와 상관없이 전체")
            self.assertTrue(out[who].note.startswith(f"전체 돎(통합 검증: {who})"), out[who].note)
            self.assertTrue(batch.full_passed(self.repo, self.repo, out[who].ref, {**self.CONFIG, **self.AREAS}))
        sub = self.branch("lead", "Battle/A.cs", "lead")
        out, names, _ = self.area_run([sub], {**self.AREAS, "fullWho": ["lead"]})
        self.assertEqual(names, ["Game.Tests"], "설정의 통합 검증 이름")

    EDIT = {"T.Battle.One": lambda tree: None, "T.Ui.One": lambda tree: None, "T.Common.One": lambda tree: None, "T.Mine.One": lambda tree: None}

    def edit_areas(self, ui_edit: bool) -> dict:
        areas = {"전투": {**self.AREAS["areas"]["전투"], "editmode": ["T\\.Battle"]}, "UI": dict(self.AREAS["areas"]["UI"])}
        if ui_edit:
            areas["UI"]["editmode"] = ["T\\.Ui"]
        return {**self.AREAS, "areas": areas, "editmodeCommon": ["T\\.Common"]}

    def test_editmode_column_narrows_editmode_to_the_area_and_common(self) -> None:
        out, _, editor = self.area_run([self.branch("a", "Battle/A.cs", "a", filters=["T.Mine"])], self.edit_areas(False), self.EDIT)
        self.assertEqual((out["a"].status, out["a"].total, editor.calls.count("some"), editor.calls.count("full")), ("통과", 3, 1, 0), "전투·공통·내 필터만")
        self.assertIsNone(batch.full_passed(self.repo, self.repo, out["a"].ref, {**self.CONFIG, **self.AREAS}))

    def test_area_without_editmode_column_runs_whole_editmode(self) -> None:
        for subs, ui_edit in (([self.branch("a", "Ui/A.cs", "a")], False), ([self.branch("b", "Battle/B.cs", "b"), self.branch("c", "Ui/C.cs", "c")], False)):
            out, names, editor = self.area_run(subs, self.edit_areas(ui_edit), self.EDIT)
            self.assertEqual((editor.calls.count("full"), out[subs[0].who].total), (1, 4), "칸이 없는 분야가 하나라도 끼면 EditMode 전체")
            self.assertNotIn("Game.Tests", names, "PlayMode는 그래도 분야만")
        out, _, editor = self.area_run([self.branch("d", "Battle/D.cs", "d"), self.branch("e", "Ui/E.cs", "e")], self.edit_areas(True), self.EDIT)
        self.assertEqual((editor.calls.count("some"), out["d"].total), (1, 3), "둘 다 칸이 있으면 합")

    def test_area_with_empty_editmode_skips_editmode(self) -> None:
        config = {**self.AREAS, "areas": {"전투": {**self.AREAS["areas"]["전투"], "editmode": []}}}
        out, names, editor = self.area_run([self.branch("a", "Battle/A.cs", "a")], config, self.EDIT)
        self.assertEqual((out["a"].status, editor.calls.count("some") + editor.calls.count("full")), ("통과", 0))
        self.assertIn("EditMode는 돌지 않음", out["a"].note)
        self.assertEqual(names, ["CommonPlay", "BattlePlay", "SkillPlay"])

    def test_playmode_holds_off_heavy_tests_until_it_ends(self) -> None:
        def playing() -> int:
            with heavy.locked(heavy.folder() / "state"):
                return len(heavy.live(heavy.PLAY))

        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        seen, full, play = [], editor.run_tests, editor.run_playmode
        editor.run_tests = lambda groups: seen.append(("전체", playing())) or full(groups)
        editor.run_playmode = lambda name: seen.append((name, playing())) or play(name)
        out = self.run_batch([self.branch("a", "A.cs", "a", playmode=["P.One", "P.Two"])], {}, editor)
        self.assertEqual(out["a"].status, "통과")
        self.assertEqual(seen, [("전체", 0), ("P.One", 1), ("P.Two", 1)])
        self.assertEqual(playing(), 0)

    def test_branch_note_stays_with_that_branch(self) -> None:
        # 12-24: 내용 분기의 PlayMode 실패 메모가 같이 실린 프레임워크 분기 결과에도 붙어 남의 실패로 읽혔다
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        editor.run_playmode = lambda name: [batch.TestRow(name, "Failed" if name == "P.Bad" else "Passed", 1, "깨짐")]
        subs = [self.branch("a", "A.cs", "a", playmode=["P.Bad"]), self.branch("b", "B.cs", "b", filters=["NoSuchTest"])]
        out = self.run_batch(subs, {}, editor)
        self.assertIn("PlayMode 실패한 분기가 묶음 커밋에 있음: a", out["a"].note)
        self.assertNotIn("묶음 커밋에 있음", out["b"].note)
        self.assertIn("b의 필터에 맞는 시험 없음", out["b"].note)
        self.assertNotIn("필터에 맞는 시험 없음", out["a"].note)

    def test_editmode_failure_still_runs_playmode_and_reports_both(self) -> None:
        # 12-24: EditMode가 떨어지면 PlayMode를 돌지 않아 ui-54가 한 바퀴에 실패 하나씩 일곱 번 돌았다
        config = {**self.CONFIG, "playmodeAll": "Game.Tests", "playmodePaths": ["Assets"]}
        editor = FakeEditor(self.tree, {"T.One": lambda tree: "깨짐" if (tree / "Assets" / "A.cs").exists() else None})
        editor.run_playmode = lambda name: [batch.TestRow("P.Window", "Failed", 1, "창이 안 열림")]
        out = batch.run_batch(self.repo, self.tree, "main", [self.branch("a", "A.cs", "a")], editor, config)
        self.assertEqual(out["a"].status, "실패")
        names = [n for n, _ in out["a"].failures]
        self.assertIn("T.One", names)
        self.assertIn("[PlayMode] P.Window", names, "EditMode 실패와 PlayMode 실패를 한 결과에")

    def test_same_binary_file_defers_the_later_branch(self) -> None:
        # 12-24: effects.xlsx를 두 분기가 같이 바꿔 콘텐츠·ui-54 묶음이 세 번 멈췄다
        subs = [self.branch("a", "T.xlsx", "a\x00표"), self.branch("b", "T.xlsx", "b\x00표")]
        out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual(out["a"].status, "통과", "앞 분기는 그대로 돈다")
        self.assertEqual(out["b"].status, "미룸")
        self.assertIn("Assets/T.xlsx", out["b"].note)

    def test_deferred_goes_back_to_the_queue_without_a_result(self) -> None:
        sub = self.branch("b", "B.cs", "b")
        batch.put(self.repo, sub)
        [got] = batch.collect(self.repo, "pool_a")
        batch.finish(self.repo, "pool_a", got, batch.Outcome("미룸", "다음 묶음으로 미룸"))
        self.assertEqual(len(batch.ready(self.repo)), 1, "다음 묶음이 가져가게 줄로 되돌림")
        self.assertIsNone(batch.take_result(self.repo, "b", sub.sha))

    def test_stalled_commit_is_refused_until_asked(self) -> None:
        sub = self.branch("a", "A.cs", "a")
        batch.mark_stalled(self.repo, [sub], "Editor.log 10분 조용·응답 없음")
        put, said = batch.put(self.repo, sub)
        self.assertFalse(put)
        self.assertIn("멈춤", said)
        self.assertTrue(batch.put(self.repo, sub, stalled_ok=True)[0])

    def test_bake_runs_once_and_ignored_files_stay_out(self) -> None:
        subs = [self.branch("a", "A.cs", "a", bake=True), self.branch("b", "B.cs", "b", bake=True)]
        out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual(self.editor.calls.count("bake"), 1)
        files = git(self.repo, "ls-tree", "-r", "--name-only", out["a"].ref).splitlines()
        self.assertIn("Assets/Game.unity", files)
        self.assertNotIn("Assets/Font.asset", files)

    def test_conflicting_branch_goes_back_and_the_rest_continues(self) -> None:
        subs = [self.branch("a", "base.txt", "a\n"), self.branch("b", "base.txt", "b\n"), self.branch("c", "C.cs", "c")]
        out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual([out[w].status for w in "abc"], ["통과", "충돌", "통과"])
        self.assertIn("Assets/base.txt", out["b"].note)

    def test_conflict_only_in_baked_files_is_baked_again(self) -> None:
        subs = [self.branch("a", "Game.unity", "a"), self.branch("b", "Game.unity", "b")]
        out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual([out[w].status for w in "ab"], ["통과", "통과"])
        self.assertEqual(self.editor.calls.count("bake"), 1)
        self.assertEqual(git(self.repo, "show", out["a"].ref + ":Assets/Game.unity"), "구움")

    def test_failing_branch_is_found_by_its_filter_and_taken_out(self) -> None:
        broken = lambda tree: "터짐" if (tree / "Assets" / "B.cs").exists() else None
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b", filters=["BagTests"])]
        out = self.run_batch(subs, {"T.One": lambda tree: None, "T.BagTests.X": broken})
        self.assertEqual([out[w].status for w in "ab"], ["통과", "실패"])
        self.assertEqual(out["b"].failures[0][0], "T.BagTests.X")
        self.assertEqual(self.editor.calls.count("full"), 1, "전체는 묶음마다 한 번")
        files = git(self.repo, "ls-tree", "-r", "--name-only", out["a"].ref).splitlines()
        self.assertNotIn("Assets/B.cs", files)

    def test_wrong_blame_is_corrected_by_leaving_one_out(self) -> None:
        # 필터는 a 것이지만 실제로 깨뜨린 것은 b
        broken = lambda tree: "터짐" if (tree / "Assets" / "B.cs").exists() else None
        subs = [self.branch("a", "A.cs", "a", filters=["BagTests"]), self.branch("b", "B.cs", "b"), self.branch("c", "C.cs", "c")]
        out = self.run_batch(subs, {"T.BagTests.X": broken})
        self.assertEqual([out[w].status for w in "abc"], ["통과", "실패", "통과"])

    @unittest.skipUnless(os.name == "nt", "열린 파일을 바꾸지 못하는 것은 윈도우뿐")
    def test_git_file_held_for_a_moment_is_not_a_conflict(self) -> None:
        """백신 같은 다른 프로그램이 git 파일을 잠깐 쥐면 git이 반쯤 하다 끝난다. 멀쩡한 분기를 충돌로 돌려보내면 안 된다."""
        inside, real, held = self.repo / ".git" / "worktrees" / "pool_a", subprocess.run, []

        def holding(command, *args, **options):
            step = next((word for word in ("merge", "commit", "checkout") if word in command), "")
            if step and step not in held:
                held.append(step)
                handle = (inside / ("HEAD" if step == "commit" else "index")).open("rb")
                threading.Timer(0.5, handle.close).start()
            return real(command, *args, **options)

        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        with mock.patch.object(subprocess, "run", holding):
            out = self.run_batch(subs, {"T.One": lambda tree: None})
        self.assertEqual(sorted(held), ["checkout", "commit", "merge"])
        self.assertEqual([out[w].status for w in "ab"], ["통과", "통과"])
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")

    def test_merge_that_fails_without_conflict_says_so(self) -> None:
        broken = batch.Submission(who="a", branch="a", sha="0" * 39 + "1")
        out = self.run_batch([broken, self.branch("b", "B.cs", "b")], {"T.One": lambda tree: None})
        self.assertEqual([out[w].status for w in "ab"], ["오류", "통과"])
        self.assertNotIn("충돌", out["a"].note)

    def test_failure_nobody_owns_is_reported_to_all(self) -> None:
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        out = self.run_batch(subs, {"T.One": lambda tree: "원래 터짐"})
        self.assertEqual([out[w].status for w in "ab"], ["실패", "실패"])
        self.assertIn("누구 것인지", out["a"].note)

    def test_compile_error_takes_out_the_branch_that_changed_the_file(self) -> None:
        subs = [self.branch("a", "A.cs", "a"), self.branch("b", "B.cs", "b")]
        editor = FakeEditor(self.tree, {"T.One": lambda tree: None})
        editor.compile_error = lambda tree: "Assets/B.cs(1,1): error CS0103" if (tree / "Assets" / "B.cs").exists() else None
        out = self.run_batch(subs, None, editor)
        self.assertEqual([out[w].status for w in "ab"], ["통과", "실패"])
        self.assertEqual(editor.calls.count("full"), 1)

    def test_broken_test_run_never_counts_as_pass(self) -> None:
        editor = FakeEditor(self.tree, {})
        editor.run_tests = lambda groups: None
        out = self.run_batch([self.branch("a", "A.cs", "a")], None, editor)
        self.assertEqual(out["a"].status, "오류")
        editor.run_tests = lambda groups: []
        out = self.run_batch([self.branch("b", "B.cs", "b")], None, editor)
        self.assertEqual(out["b"].status, "오류", "0개 실행도 통과가 아님")

    def test_filter_that_matches_nothing_is_told(self) -> None:
        out = self.run_batch([self.branch("a", "A.cs", "a", filters=["NoSuch"])], {"T.One": lambda tree: None})
        self.assertEqual(out["a"].status, "통과")
        self.assertIn("NoSuch", out["a"].note)

    def test_same_content_is_not_tested_twice(self) -> None:
        sub = self.branch("a", "A.cs", "a")
        self.run_batch([sub], {"T.One": lambda tree: None})
        (self.tree / "Assets" / "A.cs.meta").unlink(missing_ok=True)
        out = self.run_batch([sub], {"T.One": lambda tree: None})
        self.assertEqual(out["a"].status, "통과")
        self.assertEqual(self.editor.calls, [], "에디터를 쓰지 않음")
        self.assertIn("이미", out["a"].note)

    def test_head_is_back_on_base_before_merging(self) -> None:
        (self.tree / "Assets" / "남은것.txt").write_text("x", encoding="utf-8")
        out = self.run_batch([self.branch("a", "A.cs", "a")], {"T.One": lambda tree: None})
        self.assertNotIn("남은것", git(self.repo, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", out["a"].ref))


class InboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temp.name)
        (self.root / ".git").mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def sub(self, who: str, sha: str = "1") -> batch.Submission:
        return batch.Submission(who=who, branch=who, sha=sha, filters=["X"])

    def test_submit_again_replaces_and_collect_empties(self) -> None:
        batch.put(self.root, self.sub("a", "1"))
        batch.put(self.root, self.sub("b"))
        batch.put(self.root, self.sub("a", "2"))
        self.assertEqual(sorted((s.who, s.sha) for s in batch.collect(self.root, "pool_a")), [("a", "2"), ("b", "1")])
        self.assertEqual(batch.collect(self.root, "pool_a"), [])

    def test_another_branch_waiting_is_not_wiped(self) -> None:  # #196
        self.assertEqual(batch.put(self.root, self.sub("a", "1")), (True, ""))
        put, said = batch.put(self.root, batch.Submission(who="a", branch="other", sha="9"))
        self.assertFalse(put)
        self.assertIn("a 1", said)
        self.assertEqual([(s.branch, s.sha) for s in batch.collect(self.root, "pool_a")], [("a", "1")], "앞 것이 그대로 남음")

    def test_same_branch_and_commit_runs_once_and_everyone_gets_the_result(self) -> None:
        same = lambda who: batch.Submission(who=who, branch="x", sha="1")  # noqa: E731
        batch.put(self.root, same("a"))
        batch.put(self.root, same("b"))
        batch.put(self.root, self.sub("c"))
        subs = batch.collect(self.root, "pool_a")
        runs, riders = batch.unique(subs)
        self.assertEqual(sorted(s.who for s in runs), ["a", "c"], "같은 분기·커밋은 한 번만 돈다")
        self.assertEqual(riders, {"b": "a"})
        batch.put(self.root, same("d"))  # 도는 동안 다른 이름이 같은 것을 올림(끊긴 뒤 다시 올림)
        batch.put(self.root, same("a"))  # 같은 이름이 같은 것을 또 올림
        self.assertEqual(batch.ready(self.root), [], "도는 것과 같은 요청은 겹쳐 돌리지 않는다")
        for sub in subs:
            batch.finish(self.root, "pool_a", sub, batch.Outcome("통과"))
        self.assertEqual(list(batch.batch_dir(self.root, "inbox").glob("*.json")), [], "같은 요청은 그 결과로 끝난다")
        for who in ("a", "b", "c", "d"):
            self.assertEqual(batch.take_result(self.root, who, "1").status, "통과", who)
        self.assertEqual(batch.history(self.root, "d")[-1]["status"], "통과")

    def test_inbox_waits_again_when_the_same_request_dies_while_running(self) -> None:
        same = lambda who: batch.Submission(who=who, branch="x", sha="1")  # noqa: E731
        batch.put(self.root, same("a"))
        batch.collect(self.root, "pool_a")
        batch.put(self.root, same("b"))
        self.assertEqual(batch.ready(self.root), [])
        batch.recover(self.root)  # 돌리던 프로그램이 없음
        self.assertEqual(sorted(p.stem for p in batch.ready(self.root)), ["a", "b"], "죽은 것이 줄로 돌아오면 같이 다시 돈다")

    def test_replacing_says_what_was_dropped_and_keeps_the_unread_result(self) -> None:  # #196
        batch.put(self.root, self.sub("a", "1"))
        batch.collect(self.root, "pool_a")
        batch.finish(self.root, "pool_a", self.sub("a", "1"), batch.Outcome("실패", failures=[("T.X", "터짐")]))
        batch.put(self.root, self.sub("a", "2"))
        self.assertIn("1의 결과(실패)", batch.put(self.root, self.sub("a", "3"))[1])
        self.assertIn("아직 돌지 않은 3", batch.put(self.root, self.sub("a", "4"))[1])
        self.assertEqual(batch.take_result(self.root, "a", "1").failures, [("T.X", "터짐")], "받지 않은 결과는 지우지 않음")

    def test_results_pile_up_with_the_failure_and_stage(self) -> None:  # 다음 실행이 덮어쓰지 않음
        batch.finish(self.root, "pool_a", self.sub("a", "1"), batch.Outcome("실패", failures=[("T.X", "터짐 " * 300)], stage="PlayMode"))
        batch.take_result(self.root, "a", "1")
        batch.finish(self.root, "pool_a", self.sub("a", "2"), batch.Outcome("통과"))
        rows = batch.history(self.root, "a")
        self.assertEqual([(r["sha"], r["status"], r["stage"]) for r in rows], [("1", "실패", "PlayMode"), ("2", "통과", "")])
        self.assertEqual(rows[0]["failures"], [["T.X", "터짐 " * 300]], "실패 문구는 자르지 않음")
        self.assertIn("떨어진 단계: PlayMode", batch.describe(batch.Outcome("실패", stage="PlayMode")))

    def test_unfinished_batch_goes_back_to_the_inbox(self) -> None:
        batch.put(self.root, self.sub("a"))
        batch.collect(self.root, "pool_a")
        batch.recover(self.root)
        self.assertEqual([s.who for s in batch.collect(self.root, "pool_a")], ["a"])

    def test_result_is_read_once_and_only_for_the_same_commit(self) -> None:
        batch.put(self.root, self.sub("a", "1"))
        batch.finish(self.root, "pool_a", batch.Submission(who="a", branch="a", sha="0"), batch.Outcome("통과"))
        self.assertIsNone(batch.take_result(self.root, "a", "1"), "앞서 올린 커밋의 결과는 내 것이 아님")
        batch.collect(self.root, "pool_a")
        batch.finish(self.root, "pool_a", self.sub("a", "1"), batch.Outcome("실패", failures=[("T.X", "터짐")]))
        self.assertEqual(batch.take_result(self.root, "a", "1").failures, [("T.X", "터짐")])
        self.assertIsNone(batch.take_result(self.root, "a", "1"))

    def test_same_lead_next_batch_keeps_the_earlier_result(self) -> None:  # #196
        first = batch.Submission(who="a", branch="b1", sha="1")
        batch.put(self.root, first)
        batch.collect(self.root, "pool_a")
        second = batch.Submission(who="a", branch="b2", sha="2")
        ok, said = batch.put(self.root, second)
        self.assertTrue(ok)
        self.assertIn("pool_a에서 도는 앞 묶음도 그대로", said)
        batch.finish(self.root, "pool_a", first, batch.Outcome("실패", failures=[("T.X", "터짐")]))
        batch.collect(self.root, "pool_b")
        batch.finish(self.root, "pool_b", second, batch.Outcome("통과"))
        self.assertEqual(batch.take_result(self.root, "a", "2").status, "통과")
        self.assertEqual(batch.take_result(self.root, "a", "1").failures, [("T.X", "터짐")], "앞 결과가 덮이지 않음")
        self.assertEqual(batch.unclaimed(self.root, "a"), [])

    def test_waiter_started_before_the_fix_still_finds_its_result(self) -> None:
        old = batch.batch_dir(self.root, "done", "a.json")
        batch.finish(self.root, "pool_a", batch.Submission(who="a", branch="a", sha="1"), batch.Outcome("통과"))
        self.assertEqual(json.loads(old.read_text(encoding="utf-8"))["sha"], "1", "옛 자리에도 씀")
        batch.finish(self.root, "pool_a", batch.Submission(who="a", branch="b", sha="2"), batch.Outcome("실패"))
        self.assertEqual(json.loads(old.read_text(encoding="utf-8"))["sha"], "1", "옛 자리의 앞 결과를 덮지 않음")
        self.assertEqual(batch.take_result(self.root, "a", "1").status, "통과")
        self.assertFalse(old.exists(), "받으면 옛 자리도 지움")
        self.assertEqual(batch.take_result(self.root, "a", "2").status, "실패")

    def test_stale_old_file_is_replaced_so_an_old_waiter_ends(self) -> None:  # 고치기 전 코드로 기다리던 제출이 안 끝나던 일
        old = batch.batch_dir(self.root, "done", "a.json")
        batch.finish(self.root, "pool_a", batch.Submission(who="a", branch="a", sha="0"), batch.Outcome("충돌"))
        long_ago = time.time() - batch.STALE_SECONDS - 60
        os.utime(old, (long_ago, long_ago))
        batch.finish(self.root, "pool_a", batch.Submission(who="a", branch="a", sha="1"), batch.Outcome("통과"))
        self.assertEqual(json.loads(old.read_text(encoding="utf-8"))["sha"], "1", "아무도 안 받은 옛 결과는 새 결과로")
        self.assertEqual(batch.take_result(self.root, "a", "1").status, "통과")
        self.assertFalse(old.exists())

    def test_hold_is_exclusive_and_ends_with_the_process(self) -> None:
        path = batch.run_lock(self.root, "pool_a")
        code = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import shine_files\n"
                "with shine_files.hold(pathlib.Path(sys.argv[2])) as mine: print(mine, flush=True); sys.stdin.read()")
        other = subprocess.Popen([sys.executable, "-c", code, str(SKILL / "scripts"), str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(other.stdout.readline().strip(), "True")
            self.assertTrue(batch.alive(self.root, "pool_a"))
            with shine_files.hold(path) as mine:
                self.assertFalse(mine)
        finally:
            other.kill()
            other.communicate()
        with shine_files.hold(path, wait=10) as mine:
            self.assertTrue(mine, "죽은 프로그램의 잠금은 저절로 풀림")


class TimingTests(unittest.TestCase):
    def test_steps_are_summed_and_idle_is_what_is_left(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            at = datetime(2026, 12, 15, 10, 0, 0)
            for step, seconds in (("새로 고침", 60), ("시험", 300), ("시험", 60), ("자리", 600)):
                pool_log.record(root, "pool_a", "a", step, seconds, at=at)
            pool_log.record(root, "pool_a", "b", "시험", 5, at=datetime(2026, 12, 14, 10, 0, 0))
            text = pool_log.stats(root, "2026-12-15")
            self.assertIn("시험: 2번 6.0분", text)
            self.assertIn("도구 밖(빈 시간·직접 한 일): 3.0분", text)
            self.assertNotIn("| b |", text)

    def test_timer_records_even_when_the_step_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            timer = pool_log.Timer(root, "pool_a", "a")
            with self.assertRaises(ValueError):
                with timer("굽기"):
                    raise ValueError
            row = json.loads(pool_log.log_path(root).read_text(encoding="utf-8"))
            self.assertEqual((row["step"], row["who"], row["slot"]), ("굽기", "a", "pool_a"))


if __name__ == "__main__":
    unittest.main()
