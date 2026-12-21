"""사람과 다른 세션에 알리기: 화면 출력과 패널 기록."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def say(text: str) -> None:
    print(text, flush=True)  # 뒤이어 도는 명령의 글보다 먼저 나오게


def run_shine(root: Path, *args: str) -> str:
    """shine 설정이 있는 프로젝트에서만 shine.py를 부르고 나온 글을 돌려준다."""
    if not any((root / where / "shine.config.json").exists() for where in (".", "docs", "Docs")):
        return ""
    shine = Path(__file__).resolve().parent / "shine.py"
    done = subprocess.run([sys.executable, str(shine), "--root", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (done.stdout + done.stderr).strip()


def announce(root: Path, text: str) -> None:
    """다른 세션이 보도록 패널 기록에 남긴다."""
    run_shine(root, "log", text)
