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
