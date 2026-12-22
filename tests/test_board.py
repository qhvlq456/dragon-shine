"""shine.py board(개발 현황판) 회귀 테스트. 스킬 폴더에서: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import batch  # noqa: E402
import board  # noqa: E402
import shine  # noqa: E402

LEADS = """# 대장
| 대장(`--who`) | 맡는 일 |
|---|---|
| 화면 `lead_ui` | 창·토스트 |
| 전투 `lead_battle` | 적·스킬 |
"""
STAGES = """
## 중간 단계
| 이름 | 무엇까지 |
|---|---|
| 첫 합치기 | 보상 화면까지 |
| 둘째 합치기 | 숫자 맞추기까지 |
"""


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class BoardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temp.name).resolve() / "game"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        self.run_shine("init", "--project", "테스트 게임")
        config = json.loads((self.root / "shine.config.json").read_text(encoding="utf-8"))
        config.update(board={"leads": "docs/leads.md", "extraAreas": {"공통": "main"}}, batch={"integrate": "mix"})
        self.write("shine.config.json", json.dumps(config, ensure_ascii=False))
        self.write("docs/leads.md", LEADS)
        self.m1 = "docs/milestones/M1-first-playable.md"
        self.write(self.m1, (self.root / self.m1).read_text(encoding="utf-8") + STAGES)
        self.write(".gitignore", "/.shine/\n")
        self.commit("처음")
        git(self.root, "branch", "mix")
        self.ok("start", "M1")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, path: str, body: str) -> None:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding="utf-8")

    def commit(self, text: str) -> str:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", text)
        return git(self.root, "rev-parse", "HEAD")

    def run_shine(self, *args: str, root: Path | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = shine.main(["--root", str(root or self.root), *args])
        return code, out.getvalue()

    def ok(self, *args: str, root: Path | None = None) -> str:
        code, out = self.run_shine("board", *args, root=root)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, *args: str) -> str:
        before = board.read(self.root)
        code, out = self.run_shine("board", *args)
        self.assertEqual(code, 1, out)
        self.assertEqual(board.read(self.root), before, "거절했으면 자료가 그대로여야 함")
        return out

    def item(self, number: int = 1) -> dict:
        return next(i for i in board.read(self.root)["items"] if i["id"] == number)

    def history(self) -> list[dict]:
        return [json.loads(line) for line in (self.root / board.LOG_FILE).read_text(encoding="utf-8").splitlines()]

    # ---------- 넣고 고치고 빼기 ----------
    def test_add_set_show_round_trip_and_owner_comes_from_the_lead_table(self) -> None:
        self.ok("add", "화면", "토스트", "알림 모양 통일", "--who", "lead_ui", "--detail", "왜 하는지", "--file", "QA/a.png")
        self.ok("set", "1", "--step", "만드는 중", "--blocked", "그림 기다림")
        out = self.ok("show")
        for expected in ("화면", "lead_ui", "토스트", "#1 알림 모양 통일 — 만드는 중", "⛔ 그림 기다림", "끝남 0/1"):
            self.assertIn(expected, out)
        self.assertIn("왜 하는지", self.ok("show", "1"))
        self.assertIn("이미 있음", self.ok("add", "화면", "토스트", "알림 모양 통일"))
        self.assertEqual([(e["who"], e["what"]) for e in self.history()[1:]], [("lead_ui", "넣음"), ("", "고침")])

    def test_area_must_be_in_the_lead_table(self) -> None:
        self.assertIn("화면 · 전투 · 공통", self.refused("add", "없는 분야", "가", "나"))

    def test_changed_lead_table_is_followed_and_orphans_are_reported(self) -> None:
        self.ok("add", "전투", "적", "적 역할")
        self.write("docs/leads.md", LEADS.replace("| 전투 `lead_battle` | 적·스킬 |", "| 소리 `lead_sound` | 음악 |"))
        self.commit("대장 표 바꿈")
        git(self.root, "branch", "-f", "mix")
        self.assertIn("대장 표에 없는 대분류 '전투'", self.ok("sync", "--no-fetch"))
        self.ok("set", "1", "--area", "소리")
        self.assertIn("소리", self.ok("show"))

    def test_integration_branch_without_the_setting_does_not_wipe_the_areas(self) -> None:
        before = board.read(self.root)
        config = json.loads((self.root / "shine.config.json").read_text(encoding="utf-8"))
        del config["board"]
        self.write("shine.config.json", json.dumps(config, ensure_ascii=False))
        self.commit("설정이 아직 합쳐지지 않음")
        git(self.root, "branch", "-f", "mix")
        self.assertIn("그대로 씀", self.ok("sync", "--no-fetch"))
        after = board.read(self.root)
        self.assertEqual((after["areas"], after["stages"]), (before["areas"], before["stages"]))

    def test_drop_needs_a_reason_and_keeps_the_record(self) -> None:
        self.ok("add", "화면", "창", "안 쓰는 창")
        self.assertIn("이유", self.refused("drop", "1"))
        self.ok("drop", "1", "--reason", "사용자가 빼기로 함", "--who", "lead_ui")
        data = board.read(self.root)
        self.assertEqual((data["items"], data["dropped"][0]["reason"]), ([], "사용자가 빼기로 함"))
        self.assertEqual(self.history()[-1]["reason"], "사용자가 빼기로 함")
        self.ok("add", "화면", "창", "새 창")
        self.assertEqual(self.item(2)["title"], "새 창", "뺀 번호를 다시 쓰지 않음")

    def test_done_needs_user_approval(self) -> None:
        self.ok("add", "화면", "창", "새 창", "--blocked", "그림 기다림")
        self.assertIn("--approved", self.refused("set", "1", "--step", "끝남"))
        self.ok("set", "1", "--step", "끝남", "--approved", "사용자 2026-01-02 좋아")
        self.assertEqual((self.item()["blocked"], self.item()["approved"]), ("", "사용자 2026-01-02 좋아"))

    def test_bad_number_or_long_title_changes_nothing(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        self.assertIn("없는 번호: 9", self.refused("set", "1,9", "--step", "만드는 중"))
        self.assertIn("--detail", self.refused("add", "화면", "창", "가" * (board.TITLE_MAX + 1)))

    def test_many_sessions_writing_at_once_lose_nothing(self) -> None:
        script = str(SKILL / "scripts" / "shine.py")
        writers = [subprocess.Popen([sys.executable, script, "--root", str(self.root), *command], stdout=subprocess.DEVNULL)
                   for n in range(8) for command in (["board", "add", "화면", "창", f"일 {n}"], ["log", f"변화 {n}"])]
        self.assertEqual({writer.wait() for writer in writers}, {0})
        self.assertEqual(sorted(i["id"] for i in board.read(self.root)["items"]), list(range(1, 9)))
        status = json.loads((self.root / ".shine" / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(len(status["changes"]), 8)

    def test_worktree_writes_to_the_one_board(self) -> None:
        tree = self.root.parent / "tree"
        git(self.root, "worktree", "add", "-q", "-b", "job", str(tree))
        self.ok("add", "화면", "창", "워크트리에서", root=tree)
        self.run_shine("log", "워크트리 변화", root=tree)
        self.assertEqual(self.item()["title"], "워크트리에서")
        self.assertFalse((tree / ".shine").exists())

    # ---------- 분기로 단계 올리기 ----------
    def work_on(self, branch: str) -> str:
        git(self.root, "checkout", "-q", branch)
        sha = self.commit(f"{branch} 일")
        git(self.root, "checkout", "-q", "main")
        return sha

    def merge_into_mix(self, branch: str) -> None:
        git(self.root, "checkout", "-q", "mix")
        git(self.root, "merge", "-q", "--no-ff", "-m", "합침", branch)
        git(self.root, "checkout", "-q", "main")

    def synced_step(self) -> str:
        self.ok("sync", "--no-fetch")
        return self.item()["step"]

    def test_sync_lifts_the_step_from_branch_to_tested_to_merged(self) -> None:
        git(self.root, "branch", "job", "mix")
        self.ok("add", "화면", "창", "새 창", "--branch", "job")
        self.assertEqual(self.synced_step(), "할 일", "빈 분기는 합쳐진 것이 아님")
        sha = self.work_on("job")
        self.assertEqual(self.synced_step(), "만드는 중")
        batch.finish(self.root, "pool_a", batch.Submission("lead_ui", "job", sha), batch.Outcome("실패"))
        self.assertEqual(self.synced_step(), "만드는 중")
        batch.finish(self.root, "pool_a", batch.Submission("lead_ui", "job", sha), batch.Outcome("통과"))
        self.assertEqual(self.synced_step(), "시험 통과")
        self.merge_into_mix("job")
        git(self.root, "branch", "-D", "job")
        self.assertEqual(self.synced_step(), "합쳐짐", "분기를 지운 뒤에도")
        self.assertEqual(self.synced_step(), "합쳐짐", "끝남은 저절로 오르지 않음")

    def test_sync_sees_a_child_branch_inside_a_passed_bundle(self) -> None:
        for branch in ("job", "bundle"):
            git(self.root, "branch", branch, "mix")
        self.ok("add", "화면", "창", "새 창", "--branch", "job")
        self.work_on("job")
        git(self.root, "checkout", "-q", "bundle")
        git(self.root, "merge", "-q", "--no-ff", "-m", "묶음", "job")
        sha = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "main")
        batch.finish(self.root, "pool_a", batch.Submission("lead_ui", "bundle", sha), batch.Outcome("통과"))
        self.assertEqual(self.synced_step(), "시험 통과")

    def test_sync_catches_work_merged_between_two_looks(self) -> None:
        git(self.root, "branch", "job", "mix")
        self.ok("add", "화면", "창", "새 창", "--branch", "job")
        self.work_on("job")
        self.merge_into_mix("job")
        self.assertEqual(self.synced_step(), "합쳐짐")

    def test_branch_that_only_follows_the_integration_branch_is_not_merged_work(self) -> None:
        git(self.root, "branch", "job", "mix")
        self.ok("add", "화면", "창", "새 창", "--branch", "job")
        self.work_on("mix")
        git(self.root, "branch", "-f", "job", "mix")
        self.assertEqual(self.synced_step(), "할 일")

    def test_commit_naming_the_item_merges_it_without_a_branch(self) -> None:
        self.ok("add", "화면", "창", "기사 칸을 위로")
        self.ok("add", "화면", "창", "다른 일")
        git(self.root, "checkout", "-q", "mix")
        self.commit("능력치 탭 윗줄을 올림\n\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "합쳐짐", "분기 없이 다른 묶음에 섞여 들어간 일도")
        self.assertEqual(self.item(2)["step"], "할 일", "이름이 안 적힌 항목은 그대로")

    def test_commit_that_only_changes_documents_does_not_merge_the_item(self) -> None:
        self.ok("add", "화면", "창", "기사 칸을 위로")
        git(self.root, "checkout", "-q", "mix")
        (self.root / "docs" / "decisions").mkdir(parents=True, exist_ok=True)
        (self.root / "docs" / "decisions" / "USER_DECISIONS.md").write_text("기사 칸 판정\n", encoding="utf-8")
        (self.root / "NOTES.md").write_text("메모\n", encoding="utf-8")
        self.commit("결정: 기사 칸 판정 기록\n\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "할 일", "결정 문서만 바꾼 커밋은 일이 들어간 것이 아니다(#199)")
        git(self.root, "checkout", "-q", "mix")
        (self.root / "Assets").mkdir(exist_ok=True)
        (self.root / "Assets" / "Stat.cs").write_text("class Stat {}\n", encoding="utf-8")
        self.commit("능력치 탭 윗줄을 올림\n\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "합쳐짐", "코드를 바꾼 커밋은 그대로 합쳐짐")

    def test_stale_lists_old_items_with_likely_commits(self) -> None:
        self.ok("add", "화면", "능력치 탭", "기사 칸을 위로", "--detail", "능력치 탭 윗줄 기사 칸")
        git(self.root, "checkout", "-q", "mix")
        self.commit("능력치 탭 맨 윗줄을 3px 올림")
        git(self.root, "checkout", "-q", "main")
        out = self.ok("stale", "--days", "0")
        self.assertIn("#1", out)
        self.assertIn("능력치 탭 맨 윗줄", out, "비슷한 커밋을 후보로 보여야 함")

    def test_sync_never_lowers_a_step(self) -> None:
        git(self.root, "branch", "job", "mix")
        self.work_on("job")
        self.ok("add", "화면", "창", "새 창", "--branch", "job", "--step", "시험 통과")
        self.assertEqual(self.synced_step(), "시험 통과")

    def test_sync_without_a_board_is_quiet(self) -> None:
        (self.root / board.BOARD_FILE).unlink()
        self.ok("sync")
        self.assertIn("board start", self.run_shine("board", "show")[1])

    # ---------- 중간 단계 ----------
    def test_stages_come_from_the_document_and_mark_feedback(self) -> None:
        self.assertIn("▶ 첫 합치기(만드는 중) → ○ 둘째 합치기", self.ok("show"))
        self.ok("stage", "첫 합치기", "--step", "피드백 받는 중")
        self.ok("add", "화면", "창", "글자가 작음", "--feedback")
        self.assertIn("[피드백 · 첫 합치기]", self.ok("show"))
        self.assertIn("✅ 첫 합치기 → ▶ 둘째 합치기", self.ok("stage", "첫 합치기", "--step", "끝남"))
        self.ok("add", "화면", "창", "또 다른 지적", "--feedback")
        self.assertEqual(self.item(2)["feedback"], "둘째 합치기")
        self.assertIn("가운데 하나", self.refused("stage", "없는 단계", "--step", "끝남"))

    def test_stage_added_in_the_document_keeps_earlier_progress(self) -> None:
        self.ok("stage", "첫 합치기", "--step", "시험 중")
        self.write(self.m1, (self.root / self.m1).read_text(encoding="utf-8").rstrip() + "\n| 셋째 합치기 | 끝까지 |\n")
        self.commit("중간 단계 하나 더")
        git(self.root, "branch", "-f", "mix")
        self.ok("sync", "--no-fetch")
        self.assertEqual([(s["name"], s["step"]) for s in board.read(self.root)["stages"]],
                         [("첫 합치기", "시험 중"), ("둘째 합치기", "만드는 중"), ("셋째 합치기", "만드는 중")])

    # ---------- 마일스톤 끝 ----------
    def test_close_writes_the_document_and_carries_the_rest(self) -> None:
        self.ok("add", "화면", "창", "끝난 일", "--step", "끝남", "--approved", "사용자 좋아")
        self.ok("add", "전투", "적", "남은 일")
        self.ok("add", "전투", "적", "뺄 일")
        self.ok("drop", "3", "--reason", "겹침")
        self.assertIn("#2 남은 일", self.refused("close"))
        self.ok("close", "--carry")
        body = (self.root / self.m1).read_text(encoding="utf-8")
        self.assertIn("- ✅ [창] 끝난 일 — 왜: 사용자 좋아", body)
        self.assertIn("전투 › 적 › 뺄 일 — 겹침", body)
        data = board.read(self.root)
        self.assertEqual(([i["title"] for i in data["items"]], data["milestone"], data["dropped"]), (["남은 일"], "", []))
        self.assertTrue((self.root / ".shine" / "board-M1.json").is_file())

    def test_open_board_is_what_show_and_check_read(self) -> None:
        self.write(self.m1, (self.root / self.m1).read_text(encoding="utf-8").replace(" — 왜: 다른 모든 것의 바탕이라 먼저", ""))
        self.ok("add", "화면", "창", "현황판에 있는 일")
        out = self.run_shine("show")[1]
        self.assertIn("현황판에 있는 일", out)
        self.assertNotIn("첫 항목", out)
        self.assertEqual(self.run_shine("check")[0], 0, "문서에 남은 옛 항목은 읽지 않음")


    def test_show_opens_the_board_even_when_an_earlier_milestone_waits_for_the_user(self) -> None:
        roadmap = self.root / "docs" / "ROADMAP.md"
        row = next(line for line in roadmap.read_text(encoding="utf-8").splitlines() if line.startswith("| M1 "))
        waiting = row.replace("M1", "M0", 1).split("|")
        waiting[2] = " ⏳ 사용자 시험 대기 "
        self.write("docs/ROADMAP.md", roadmap.read_text(encoding="utf-8").replace(row, "|".join(waiting) + "\n" + row))
        self.ok("add", "화면", "창", "현황판에 있는 일")
        self.assertIn("현황판에 있는 일", self.run_shine("show")[1])


if __name__ == "__main__":
    unittest.main()
