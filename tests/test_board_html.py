import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()


class RoadmapHtmlTest(unittest.TestCase):
    def test_all_milestones_and_later_shown_current_marked(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "ROADMAP.md"
            path.write_text(
                "## 마일스톤\n| M1 | ✅ 완료 | 처음 |\n| M3 | ▶ 진행 중 | 밸런스 |\n| M4 | 후보 | 출시 |\n"
                "## 나중에 할 일\n- 드래곤 두 마리 — 왜: 사용자\n",
                encoding="utf-8",
            )
            page = board_html.render(DATA, "", path)
            for name in ("M1", "M3", "M4"):
                self.assertIn(f"<b>{name}</b>", page)
            self.assertIn('class="card here"', page)
            self.assertIn("<li>드래곤 두 마리</li>", page)
