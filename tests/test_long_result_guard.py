import json
import subprocess
import sys
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parent.parent / "guard" / "long_result_guard.py"


def run(payload: dict) -> str:
    return subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8").stdout


class LongResultGuardTests(unittest.TestCase):
    def test_long_bash_result_warns(self) -> None:
        out = json.loads(run({"tool_name": "Bash", "tool_response": {"stdout": "x" * 4000, "stderr": ""}}))
        self.assertIn("[긴 결과] 4000자", out["hookSpecificOutput"]["additionalContext"])

    def test_short_or_other_tool_is_silent(self) -> None:
        self.assertEqual(run({"tool_name": "Bash", "tool_response": {"stdout": "x" * 3000}}), "")
        self.assertEqual(run({"tool_name": "Read", "tool_response": "x" * 9000}), "")

    def test_bad_input_is_silent(self) -> None:
        self.assertEqual(subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True, text=True).stdout, "")


if __name__ == "__main__":
    unittest.main()
