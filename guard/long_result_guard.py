"""긴 결과 경고 (Claude Code PostToolUse 훅, Bash 전용). 표준 라이브러리만 쓴다.

왜: 1만 글자 넘는 명령 결과가 하루 107번 → 이후 모든 요청이 그 글을 다시 읽어 토큰이 샌다(2026-12-21 측정).
결과가 3000자를 넘으면 다음부터 줄이라고 한 줄로 알린다. 끄려면 LONG_RESULT_GUARD_OFF=1.
"""
import json
import os
import sys

LIMIT = 3000


def text_of(response) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        return "".join(text_of(v) for k, v in response.items() if k in ("stdout", "stderr", "output", "content", "text"))
    if isinstance(response, list):
        return "".join(text_of(v) for v in response)
    return ""


def warning(payload: dict) -> str | None:
    if payload.get("tool_name") not in ("Bash", "PowerShell"):
        return None
    size = len(text_of(payload.get("tool_response")))
    if size <= LIMIT:
        return None
    return f"[긴 결과] {size}자 — 다음부터 | tail·grep으로 3천 자 안"


def main() -> int:
    if os.environ.get("LONG_RESULT_GUARD_OFF"):
        return 0
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    message = warning(payload)
    if message:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
