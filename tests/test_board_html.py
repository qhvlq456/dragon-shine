import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import board_html  # noqa: E402

DATA = {
    "milestone": "M3",
    "updated": "2026-12-18",
    "areas": [{"area": "UI", "owner": "lead_ui"}],
    "items": [
        {"id": 1, "area": "UI", "group": "창", "title": "<틀>", "step": "합쳐짐", "blocked": ""},
        {"id": 2, "area": "UI", "group": "창", "title": "토스트", "step": "할 일", "blocked": "시안 기다림"},
    ],
}


class BoardHtmlTest(unittest.TestCase):
    def test_render_shows_items_escaped_and_blocked(self):
        page = board_html.render(DATA, "해골왕 시안")
        self.assertIn("&lt;틀&gt;", page)
        self.assertIn("막힘: 시안 기다림", page)
        self.assertIn("지금 할 일:</b> 해골왕 시안", page)
        self.assertIn("들어감 1", page)

    def test_done_item_hides_blocked(self):
        data = {**DATA, "items": [{**DATA["items"][1], "step": "끝남"}]}
        self.assertNotIn("막힘", board_html.render(data))

    def test_write_goes_to_shine_folder(self):
        with tempfile.TemporaryDirectory() as root:
            path = board_html.write(Path(root), DATA)
            self.assertEqual(Path(root) / ".shine" / "board.html", path)
            self.assertTrue(path.read_text(encoding="utf-8").startswith("<!doctype html>"))
            self.assertNotIn("계획 읽기 실패", path.read_text(encoding="utf-8"))

    def test_unreadable_plan_still_draws_the_board_and_says_why(self):
        """2026-12-22: 계획을 못 읽은 이유를 삼켜, 로드맵이 왜 안 보이는지 알 수 없었다."""
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "shine.config.json").write_text("{ <깨진 설정>", encoding="utf-8")
            page = board_html.write(Path(root), DATA).read_text(encoding="utf-8")
        self.assertIn("계획 읽기 실패: JSONDecodeError", page)
        self.assertNotIn("<깨진", page, "이유는 html로 풀리지 않게 적는다")
        self.assertIn(DATA["items"][1]["title"], page)


if __name__ == "__main__":
    unittest.main()



def fake_plan():
    item = SimpleNamespace(state="✅", text="왕국 3", why="")
    todo = SimpleNamespace(state="⬜", text="상점", why="M4로")
    phase = SimpleNamespace(title="Phase 1", goal="끝까지 깸", items=[item, todo])
    ms = [
        SimpleNamespace(id="M1", status="✅ 완료", theme="처음", doc="M1.md", concept="한 판", phases=[phase]),
        SimpleNamespace(id="M3", status="▶ 진행 중", theme="밸런스", doc="", concept="", phases=[]),
        SimpleNamespace(id="M4", status="후보", theme="출시", doc="", concept="", phases=[]),
    ]
    return SimpleNamespace(milestones=ms, later=["드래곤 두 마리 — 왜: 사용자"], config={"name": "Sample Game"})


class RoadmapHtmlTest(unittest.TestCase):
    def test_every_milestone_is_a_clickable_card_with_its_own_section(self):
        page = board_html.render(DATA, "", fake_plan())
        for name in ("M1", "M3", "M4"):
            self.assertIn(f"onclick=\"pick('{name}')\"", page)
            self.assertIn(f'id="ms-{name}"', page)

    def test_open_milestone_shown_first_with_board(self):
        page = board_html.render(DATA, "", fake_plan())
        self.assertIn('id="ms-M3" style="display:block"', page)
        self.assertIn('id="ms-M1" style="display:none"', page)
        self.assertIn("현황판", page.split('id="ms-M3"')[1])

    def test_past_milestone_shows_phase_items_and_why(self):
        part = board_html.render(DATA, "", fake_plan()).split('id="ms-M1"')[1].split('id="ms-M3"')[0]
        self.assertIn("Phase 1", part)
        self.assertIn("왕국 3", part)
        self.assertIn("왜: M4로", part)

    def test_later_list(self):
        self.assertIn("<li>드래곤 두 마리</li>", board_html.render(DATA, "", fake_plan()))
