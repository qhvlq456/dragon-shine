"""오래 돈 에디터가 불어난 메모리를 묶음 사이에 닫았다 다시 켜서 되돌린다(pool_submit.lead_batch가 묶음 결과를 넘긴 뒤 부름).
2026-12-23: 풀 에디터 하나가 5시간 만에 18.6GB까지 불어나 다른 일이 느려졌다. 한도는 설정 editors.restartAboveGB(기본 12, 0이면 끔)."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Callable

import memory
import settings

DEFAULT_LIMIT_GB = 12
CLOSE_WAIT_SECONDS = 180
OPEN_WAIT_SECONDS = 1200
POLL_SECONDS = 5
GB = 2 ** 30


def limit_gb(root: Path) -> int:
    """다시 켤 한도(GB). 0이면 끔."""
    data = settings.read(root, settings.source(root))[1].get("editors")
    value = data.get("restartAboveGB") if isinstance(data, dict) else None
    if value == 0:
        return 0
    return settings.count(root, "editors", "restartAboveGB", DEFAULT_LIMIT_GB)


def editor_pid(listing: str, tree: Path) -> int | None:
    """`unity status` 표에서 그 폴더 에디터의 프로세스 번호."""
    here = os.path.normcase(os.path.normpath(str(tree)))
    for line in listing.splitlines():
        cells = line.split("\t")
        if len(cells) >= 5 and os.path.normcase(os.path.normpath(cells[2])) == here and cells[4].strip().isdigit():
            return int(cells[4])
    return None


class Restarter:
    """에디터 하나를 재고, 넘었으면 닫았다 켠다. 바깥 명령·시각·메모리 재기는 바꿔 끼울 수 있다(시험)."""

    def __init__(self, unity: str, tree: Path, say: Callable[[str], None],
                 run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
                 measure: Callable[[int], float | None] = memory.process_gb, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.unity, self.tree, self.say = unity, tree, say
        self.run, self.measure, self.sleep, self.clock = run, measure, sleep, clock

    def pid(self) -> int | None:
        try:
            done = self.run([self.unity, "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return editor_pid(done.stdout or "", self.tree)

    def wait(self, want_open: bool, seconds: float) -> bool:
        end = self.clock() + seconds
        while True:
            if (self.pid() is not None) == want_open:
                return True
            if self.clock() >= end:
                return False
            self.sleep(POLL_SECONDS)

    def check(self, limit: int, slot: str) -> str:
        """넘었으면 닫았다 켜고 무엇을 했는지 한 줄로. 할 일이 없으면 빈 글."""
        pid = self.pid() if limit else None
        used = self.measure(pid) if pid is not None else None
        if used is None or used <= limit:
            return ""
        self.say(f"[에디터] {slot} 메모리 {used:.1f}GB > 한도 {limit}GB — 묶음 사이에 닫았다 다시 켬")
        self.run([self.unity, "close", str(self.tree)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        if not self.wait(False, CLOSE_WAIT_SECONDS):
            return f"⚠ {slot} 에디터가 닫히지 않음(저장 안 한 장면?) — 그대로 둠. 사람이 닫고 unity open \"{self.tree}\""
        self.run([self.unity, "open", str(self.tree)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        if not self.wait(True, OPEN_WAIT_SECONDS):
            return f"⚠ {slot} 에디터를 다시 켰지만 {OPEN_WAIT_SECONDS // 60}분 안에 연결되지 않음 — pool show에서 '에디터 꺼짐'이면 unity open \"{self.tree}\""
        return f"[에디터] {slot} 다시 켬({used:.1f}GB → 새로 시작)"
