"""풀이 조용히 멈추는 것을 막는다: 끊긴 git이 남긴 잠금 치우기, 빈 자리가 있는데 시험이 시작되지 않으면 알리기."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import shine_files

LEFT_LOCK_SECONDS = 3 * 60  # 자리를 혼자 쥔 뒤에도 이만큼 그대로면 도는 git의 것이 아니다
STALL_SECONDS = 10 * 60
LONG_BATCH_MINUTES = 60


class Stalled(Exception):
    """빈 자리가 있는데도 올린 시험이 시작되지 않음."""


def clear_left_index_lock(tree: Path) -> bool:
    """도중에 끊긴 git이 남긴 index.lock을 치운다. 자리를 혼자 쥔 뒤에만 부른다. 치웠는지 돌려준다."""
    found = subprocess.run(["git", "-C", str(tree), "rev-parse", "--absolute-git-dir"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if found.returncode != 0:
        return False
    lock = Path(found.stdout.strip()) / "index.lock"
    try:
        if time.time() - lock.stat().st_mtime < LEFT_LOCK_SECONDS:
            return False
        shine_files.remove(lock)
    except OSError:  # 그사이 사라졌거나 다른 프로그램이 쥐고 있음
        return False
    return not lock.exists()


def fetch(root: Path, seconds: float) -> None:
    """원격을 받는다. 네트워크가 답하지 않으면 있는 것으로 이어 간다."""
    try:
        subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin"], capture_output=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        pass


def too_long(minutes: dict[str, float]) -> str:
    """시작한 뒤 너무 오래 도는 묶음이 있으면 알릴 글, 아니면 빈 글."""
    late = [f"{slot} {age:.0f}분째" for slot, age in minutes.items() if age >= LONG_BATCH_MINUTES]
    return f"묶음 시험이 너무 오래 돎({', '.join(late)}). 에디터가 멈췄는지 볼 것." if late else ""


class StallWatch:
    """빈 자리가 있는데 아무 묶음도 돌지 않은 시간을 잰다. 이유를 가리지 않으므로 처음 보는 고장도 잡는다."""

    def __init__(self) -> None:
        self.since: float | None = None

    def reset(self) -> None:
        self.since = None

    def check(self, idle_slots: list[str], now: float) -> str:
        """멈춘 것으로 보이면 알릴 글, 아니면 빈 글."""
        if not idle_slots:
            self.reset()
            return ""
        if self.since is None:
            self.since = now
        if now - self.since < STALL_SECONDS:
            return ""
        return f"묶음 시험이 멈춤: {', '.join(idle_slots)}이 비었는데 {STALL_SECONDS // 60}분 넘게 시작되지 않음."
