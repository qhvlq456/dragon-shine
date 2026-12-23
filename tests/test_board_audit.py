"""현황판 순서·시안 칸, board audit·where, sync가 로컬 분기의 꼬리로 올리기. 스킬 폴더에서: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_board import BoardCase, git  # noqa: E402


class OrderAndDraftTests(BoardCase):
    def test_show_groups_by_order_merge_then_request_then_milestone(self) -> None:
        self.ok("add", "화면", "창", "마일스톤 일")
        self.ok("add", "화면", "창", "요구 둘째", "--order", "요구", "--rank", "2")
        self.ok("add", "화면", "창", "요구 첫째", "--order", "요구", "--rank", "1")
        self.ok("add", "공통", "분기", "밀린 분기 합치기", "--order", "병합")
        out = self.ok("show")
        places = [out.index(text) for text in ("1. 병합", "밀린 분기 합치기", "2. 요구", "요구 첫째", "요구 둘째", "3. 마일스톤", "마일스톤 일")]
        self.assertEqual(places, sorted(places), out)
        self.assertIn("순서 요구 1번", self.ok("show", "3"))

    def test_draft_pass_needs_exactly_one_confirmed_path(self) -> None:
        self.ok("add", "화면", "창", "새 창", "--draft", "대기", "--draft-path", "QA/a.png", "--draft-path", "QA/b.png")
        self.assertIn("🟨 시안 대기: QA/a.png, QA/b.png", self.ok("show"))
        self.assertIn("확정본 경로 하나", self.refused("set", "1", "--draft", "합격"))
        out = self.ok("set", "1", "--draft", "합격", "--draft-path", "QA/confirmed/a.png")
        self.assertIn("dragon-shine-approved-assets", out)
        self.assertEqual(self.item()["draft"], {"state": "합격", "paths": ["QA/confirmed/a.png"]})
        self.assertIn("🟩 시안 합격", self.ok("show"))
        self.assertIn("합격 확정본이 없음: QA/confirmed/a.png", self.ok("audit"), "확정본 파일이 없으면 점검이 알림")
        self.write("QA/confirmed/a.png", "png")
        self.assertIn("⑥ 시안 칸 — 없음", self.ok("audit"))
        self.ok("set", "1", "--draft", "반려")
        self.assertIn("🟥 시안 반려", self.ok("show"))

    def test_html_shows_order_sections_and_draft_badges(self) -> None:
        self.ok("add", "화면", "창", "새 창", "--order", "요구", "--draft", "대기", "--draft-path", "QA/a.png")
        self.ok("html")
        page = (self.root / ".shine" / "board.html").read_text(encoding="utf-8")
        self.assertIn("2. 요구", page)
        self.assertIn("시안 대기</span>", page)


class AuditTests(BoardCase):
    def on_branch(self, branch: str, message: str, path: str = "") -> str:
        if git(self.root, "branch", "--list", branch) == "":
            git(self.root, "branch", branch, "mix")
        git(self.root, "checkout", "-q", branch)
        if path:
            self.write(path, message)
        sha = self.commit(message)
        git(self.root, "checkout", "-q", "main")
        return sha

    def test_sync_lifts_todo_when_a_local_branch_names_the_item(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        self.ok("add", "화면", "창", "다른 일")
        self.on_branch("job", "창 만들기\n\n현황판: #1", "Assets/Window.cs")
        self.assertIn("① 구현 커밋이 있는데 '할 일' — 1건", self.ok("audit"))
        self.ok("sync", "--no-fetch")
        self.assertEqual((self.item(1)["step"], self.item(2)["step"]), ("만드는 중", "할 일"), "분기를 적지 않아도 꼬리로")

    def test_merged_without_evidence_is_reported_but_never_lowered(self) -> None:
        self.ok("add", "화면", "창", "옮겨 적은 옛 일", "--step", "합쳐짐")
        self.ok("add", "화면", "창", "손으로 올린 일")
        self.ok("set", "2", "--step", "합쳐짐")
        out = self.ok("audit")
        self.assertIn("— 1건", out.split("②")[1].split("\n")[0])
        self.assertIn("#2 손으로 올린 일", out)
        self.assertIn("넣을 때부터 '합쳐짐'인 옛 항목 1개", out)
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(2)["step"], "합쳐짐", "sync는 내리지 않음")

    def test_waiting_item_with_an_answer_in_the_decision_document(self) -> None:
        config = json.loads((self.root / "shine.config.json").read_text(encoding="utf-8"))
        config["board"]["decisions"] = "docs/decisions.md"
        self.write("shine.config.json", json.dumps(config, ensure_ascii=False))
        self.write("docs/decisions.md", "- 창 모양은 A안(#1, 사용자 2026-01-02 \"a안\")\n")
        self.commit("결정 문서")
        git(self.root, "branch", "-f", "mix")
        self.ok("add", "화면", "창", "창 모양", "--blocked", "사용자 결정 기다림: A안·B안")
        self.ok("add", "화면", "창", "다른 창", "--blocked", "사용자 결정 기다림: 색")
        out = self.ok("audit")
        self.assertIn("③ ⛔ 결정 기다림인데 결정 문서에 그 번호가 있음 — 1건", out)
        self.assertIn("A안(#1", out)

    def test_tails_missing_none_with_numbers_and_too_many_numbers(self) -> None:
        self.ok("add", "화면", "능력치 탭", "기사 칸을 위로")
        for n in range(4):
            self.ok("add", "화면", "창", f"일 {n}")
        git(self.root, "checkout", "-q", "mix")
        self.write("Assets/a.cs", "1")
        self.commit("#1 능력치 탭 기사 칸 올림")
        self.write("Assets/b.cs", "2")
        self.commit("결정 메모 #2\n\n현황판: 없음")
        self.write("Assets/c.cs", "3")
        self.commit("한꺼번에\n\n현황판: #2 #3 #4 #5")
        git(self.root, "checkout", "-q", "main")
        out = self.ok("audit")
        self.assertIn("후보 #1", out.split("⑤-2")[1])
        self.assertIn("꼬리 '없음'인데 #2", out)
        self.assertIn("#2 #3 #4 #5", out.split("⑤-3")[1])

    def test_supplement_line_fills_a_missing_tail(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        git(self.root, "checkout", "-q", "mix")
        self.write("Assets/a.cs", "1")
        sha = self.commit("꼬리를 빠뜨림")
        self.write("Assets/b.cs", "2")
        self.commit(f"보충\n\n현황판 보충: {sha[:8]} #1\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        section = self.ok("audit").split("⑤-2")[1].split("⑤-3")[0]
        self.assertNotIn(sha[:8], section, "보충 줄이 채운 커밋은 꼬리 없는 커밋이 아님")

    def test_same_work_under_two_numbers(self) -> None:
        self.ok("add", "화면", "창", "부활 스킬 쿨타임 다음 스테이지 유지")
        self.ok("add", "전투", "스킬", "다음 스테이지 넘어가도 부활 스킬 쿨타임 유지")
        self.ok("add", "전투", "적", "전혀 다른 일")
        self.assertIn("⑦ 같은 일을 두 번호로 적은 후보 — 1건", self.ok("audit"))

    def test_where_answers_branch_then_integration(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        self.assertIn("관련 커밋 없음", self.ok("where", "1"))
        self.on_branch("job", "창 만들기\n\n현황판: #1", "Assets/Window.cs")
        out = self.ok("where", "1")
        self.assertIn("분기: job · 통합 없음 · main 없음", out)
        self.assertIn("판정: 분기에만 있음(job)", out)
        self.merge_into_mix("job")
        self.assertIn("판정: 통합 분기에 들어감(main은 아직)", self.ok("where", "1"))
        git(self.root, "merge", "-q", "mix")
        self.assertIn("판정: main까지 들어감", self.ok("where", "1"))

    def test_where_sees_content_that_landed_under_another_commit(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        sha = self.on_branch("job", "창 만들기\n\n현황판: #1", "Assets/Window.cs")
        git(self.root, "checkout", "-q", "mix")
        git(self.root, "cherry-pick", "-x", sha)  # 꼬리째 옮겨 와 커밋 번호만 다름
        git(self.root, "checkout", "-q", "main")
        out = self.ok("where", "1")
        self.assertIn("통합 내용 들어 있음(커밋 번호 다름)", out)
        self.assertIn("판정: 통합 분기에 들어감", out)

    def test_where_does_not_say_done_while_part_is_still_on_a_branch(self) -> None:
        self.ok("add", "화면", "창", "새 창", "--branch", "job")
        git(self.root, "checkout", "-q", "mix")
        self.write("Assets/Icon.png", "그림")
        self.commit("아이콘\n\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        self.on_branch("job", "#1 창 본체", "Assets/Window.cs")
        out = self.ok("where", "1")
        self.assertIn("(꼬리 아닌 본문에만 번호)", out)
        self.assertIn("판정: 일부만 통합에 들어감", out)

    def test_sync_does_not_call_it_merged_while_a_tail_commit_waits_on_another_branch(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        git(self.root, "checkout", "-q", "mix")
        self.write("Assets/Icon.png", "그림")
        self.commit("아이콘\n\n현황판: #1")  # 그림 한 커밋만 통합에 들어옴
        git(self.root, "checkout", "-q", "main")
        self.on_branch("job", "창 본체\n\n현황판: #1", "Assets/Window.cs")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "만드는 중", "남은 커밋이 분기에 있으면 합쳐짐이 아님")
        self.ok("set", "1", "--step", "합쳐짐")  # 예전 sync가 올려 둔 모양
        self.assertIn("일부만 합쳐짐: #1 새 창 — 남은 분기 job(커밋 1개)", self.ok("audit"))

    def test_sync_counts_a_cherry_picked_tail_commit_as_landed(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        sha = self.on_branch("job", "창 본체\n\n현황판: #1", "Assets/Window.cs")
        git(self.root, "checkout", "-q", "mix")
        git(self.root, "cherry-pick", sha)
        git(self.root, "checkout", "-q", "main")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "합쳐짐", "내용이 들어간 같은 커밋은 남은 것이 아님")
        self.assertNotIn("일부만 합쳐짐:", self.ok("audit"))

    def test_cherry_picked_commit_still_counts_after_the_file_changed_again(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        sha = self.on_branch("job", "창 본체\n\n현황판: #1", "Assets/Window.cs")
        git(self.root, "checkout", "-q", "mix")
        git(self.root, "cherry-pick", sha)
        self.write("Assets/Other.cs", "다른 일")
        (self.root / "Assets" / "Window.cs").write_text("창 본체\n더 고침\n", encoding="utf-8")
        self.commit("창 더 고침\n\n현황판: 없음")
        git(self.root, "checkout", "-q", "main")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "합쳐짐", "같은 패치가 들어갔으면 뒤에 파일이 더 바뀌어도 들어간 것")

    def test_pieces_keep_an_item_below_merged_until_all_are_done(self) -> None:
        self.ok("add", "화면", "버프", "버프 표시", "--piece", "머리 위 버프 줄", "--piece", "상태창 버프 칸")
        self.assertIn("조각 0/2", self.ok("show"))
        git(self.root, "checkout", "-q", "mix")
        self.write("Assets/HeadBuff.cs", "머리 위")
        self.commit("머리 위 버프 줄\n\n현황판: #1")
        git(self.root, "checkout", "-q", "main")
        self.ok("set", "1", "--piece-done", "1")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "만드는 중", "조각 하나가 남으면 합쳐짐이 아님")
        self.ok("set", "1", "--step", "합쳐짐")  # 손이나 예전 sync가 올려 둔 모양
        self.assertIn("조각 남음: #1 버프 표시 — 1/2", self.ok("audit"))
        self.ok("set", "1", "--piece-done", "2", "--step", "만드는 중")
        self.ok("sync", "--no-fetch")
        self.assertEqual(self.item(1)["step"], "합쳐짐")
        self.assertIn("- [x] 상태창 버프 칸", self.item(1)["detail"])
        self.refused("set", "1", "--piece-done", "3")

    def test_passed_draft_merged_without_a_screen_match_is_warned(self) -> None:
        self.write("Art/ok.png", "확정")
        self.commit("확정본")
        self.ok("add", "화면", "창", "새 창", "--draft", "합격", "--draft-path", "Art/ok.png", "--step", "합쳐짐")
        self.assertIn("합격했는데 대조 없음", self.ok("audit"))
        self.ok("set", "1", "--match", "QA/side-by-side.png")
        self.assertNotIn("합격했는데 대조 없음", self.ok("audit"))
        self.assertIn("대조: QA/side-by-side.png", self.ok("show", "1"))

    def test_audit_and_where_change_nothing(self) -> None:
        self.ok("add", "화면", "창", "새 창")
        before = (self.root / ".shine" / "board.json").read_text(encoding="utf-8")
        self.ok("audit")
        self.ok("where", "1")
        self.assertEqual((self.root / ".shine" / "board.json").read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
