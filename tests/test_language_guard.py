"""language_guard.py 동작 테스트: python -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "guard"))
import language_guard as guard  # noqa: E402

SCRIPT = ROOT / "guard" / "language_guard.py"


def assistant(text: str) -> str:
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def run(mode: str, hook: dict, home: Path) -> dict:
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home))
    env.pop("LANGUAGE_GUARD_OFF", None)
    result = subprocess.run([sys.executable, str(SCRIPT), mode], input=json.dumps(hook).encode("utf-8"),
                            capture_output=True, env=env)
    out = result.stdout.decode("utf-8")
    return json.loads(out) if out.strip() else {}


class EnglishDetectionTests(unittest.TestCase):
    def test_english_progress_line_is_caught(self):
        self.assertEqual(len(guard.english_sentences("Now updating the setup script and the docs.", "ko")), 1)

    def test_korean_line_passes(self):
        self.assertEqual(guard.english_sentences("설치 스크립트를 고칩니다. `Setup.ps1` 확인", "ko"), [])

    def test_code_paths_and_names_are_ignored(self):
        text = "```\nfor the in range of it\n```\n`git push origin main`\nSpec Kit, Kiro, OpenSpec, BMAD\nD:/dragon-shine/guard/language_guard.py"
        self.assertEqual(guard.english_sentences(text, "ko"), [])

    def test_short_english_fragment_passes(self):
        # 낱말 4개 미만(표 머리·라벨)은 문장으로 보지 않는다.
        self.assertEqual(guard.english_sentences("Tests: OK", "ko"), [])


class HookFlowTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.transcript = self.home / "t.jsonl"
        self.transcript.write_text(assistant("이전 턴의 영어 아닌 글") + "\n", encoding="utf-8")
        self.hook = {"session_id": "s1", "transcript_path": str(self.transcript)}

    def append(self, text: str) -> None:
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(assistant(text) + "\n")

    def test_prompt_injects_rule(self):
        out = run("prompt", dict(self.hook, hook_event_name="UserPromptSubmit"), self.home)
        self.assertIn("한국어로만", out["hookSpecificOutput"]["additionalContext"])

    def test_post_tool_use_warns_once_then_stop_blocks(self):
        run("prompt", dict(self.hook, hook_event_name="UserPromptSubmit"), self.home)
        self.append("Now writing the new skill for the project.")
        warn = run("check", dict(self.hook, hook_event_name="PostToolUse"), self.home)
        self.assertIn("언어 경고", warn["hookSpecificOutput"]["additionalContext"])
        again = run("check", dict(self.hook, hook_event_name="PostToolUse"), self.home)
        self.assertEqual(again, {}, "같은 글을 두 번 경고하지 않는다")
        stop = run("check", dict(self.hook, hook_event_name="Stop"), self.home)
        self.assertEqual(stop["decision"], "block")

    def test_stop_does_not_loop(self):
        run("prompt", dict(self.hook, hook_event_name="UserPromptSubmit"), self.home)
        self.append("I will now commit the changes to the repo.")
        out = run("check", dict(self.hook, hook_event_name="Stop", stop_hook_active=True), self.home)
        self.assertEqual(out, {})

    def test_first_contact_skips_history(self):
        # 설치 직후 처음 보는 세션은 지난 영어 기록으로 경고하지 않는다.
        self.append("Now updating the old docs from the past session.")
        self.assertEqual(run("check", dict(self.hook, hook_event_name="PostToolUse"), self.home), {})
        self.append("Now writing a brand new English line for the user.")
        out = run("check", dict(self.hook, hook_event_name="PostToolUse"), self.home)
        self.assertIn("brand new", out["hookSpecificOutput"]["additionalContext"])

    def test_stop_ignores_turns_before_last_user_prompt(self):
        # 턴 시작 기록이 0으로 남아 있어도(요청 훅이 안 돈 턴) 지난 턴 영어는 세지 않는다.
        self.append("Now updating the setup script from an old turn.")
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "user", "message": {"content": "새 요청입니다"}}) + chr(10))
            handle.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}) + chr(10))
        self.append("이번 턴은 한국어로만 썼습니다.")
        guard.STATE_DIR = self.home / ".claude" / ".language-guard"
        texts, _ = guard.assistant_texts(self.transcript, 0)
        self.assertEqual(texts, ["이번 턴은 한국어로만 썼습니다."])

    def test_korean_turn_passes_stop(self):
        run("prompt", dict(self.hook, hook_event_name="UserPromptSubmit"), self.home)
        self.append("커밋하고 push했습니다.")
        self.assertEqual(run("check", dict(self.hook, hook_event_name="Stop"), self.home), {})


if __name__ == "__main__":
    unittest.main()
