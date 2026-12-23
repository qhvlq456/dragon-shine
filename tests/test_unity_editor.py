import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import unity_editor  # noqa: E402


def answers(*replies):
    """보낸 코드를 적어 두고 차례로 답하는 가짜 unity command."""
    sent, left = [], list(replies)

    def asking(unity, tree, *args, timeout):
        sent.append(args[2])
        code, out = left.pop(0)
        return subprocess.CompletedProcess(args, code, out, "Telemetry.EvalAnalyticsDetails 예외" if code else "")
    return sent, asking


class BlankSceneTests(unittest.TestCase):
    def test_failed_command_but_blank_scene_is_open_counts_as_opened(self):
        sent, asking = answers((1, ""), (0, unity_editor.BLANK_MARK))
        self.assertIsNone(unity_editor.open_blank_scene("unity", Path("."), asking))
        self.assertEqual(sent, [unity_editor.BLANK_SCENE, unity_editor.BLANK_CHECK])

    def test_tries_once_more_then_tells_why(self):
        sent, asking = answers((1, ""), (0, "other"), (1, ""), (0, "other"))
        told = unity_editor.open_blank_scene("unity", Path("."), asking)
        self.assertIn("두 번 시도", told)
        self.assertIn("Telemetry", told)
        self.assertEqual(sent.count(unity_editor.BLANK_SCENE), 2)

    def test_second_try_can_succeed(self):
        _, asking = answers((1, ""), (0, "other"), (0, ""))
        self.assertIsNone(unity_editor.open_blank_scene("unity", Path("."), asking))


if __name__ == "__main__":
    unittest.main()
