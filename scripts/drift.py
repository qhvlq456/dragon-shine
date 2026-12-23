"""통합 분기에 안 들어간 커밋이 쌓인 분기 찾기(crew.py pool show).
2026-12-23: 한 분야 분기가 통합 분기보다 109커밋(하루 넘게), 다른 분기가 82커밋 밀려 있었는데,
통합 분기만 본 쪽이 "그 일은 시작도 안 됐다"고 잘못 답했다. 분기마다 밀린 양을 늘 보이게 한다."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import settings
from gitcmd import git, worktrees

DAY_SECONDS = 86400
SHOWN = 8  # 한 줄에 이름을 보일 분기 수(많은 순)


@dataclass(frozen=True)
class Behind:
    branch: str
    commits: int
    oldest: float  # 안 들어간 커밋 중 가장 오래된 커밋 시각(유닉스 초)
    late: bool  # 설정 한도를 넘었나

    def text(self) -> str:
        return f"{self.branch} {self.commits}커밋·{time.strftime('%m-%d', time.localtime(self.oldest))}부터"


def limits(root: Path) -> tuple[int, int]:
    """(하루 수, 커밋 수) 한도. 설정 "drift": {"maxDays": 1, "maxCommits": 30}."""
    return settings.count(root, "drift", "maxDays", 1), settings.count(root, "drift", "maxCommits", 30)


def behind(root: Path, now: float | None = None) -> list[Behind]:
    """워크트리마다 꺼낸 분기 가운데 통합 분기에 안 들어간 커밋이 있는 것. 통합 분기를 쓰지 않으면 빈 목록."""
    name = settings.integrate(root)
    ref = settings.tip_ref(root, name) if name else ""
    if not ref:
        return []
    days, most = limits(root)
    now = time.time() if now is None else now
    found = []
    for _, branch in worktrees(root):
        if not branch or branch == name or branch.startswith("pool_"):
            continue
        stamps = [int(s) for s in git(root, "log", "--format=%ct", f"{ref}..refs/heads/{branch}").stdout.split() if s.isdigit()]
        if stamps:
            oldest = min(stamps)
            found.append(Behind(branch, len(stamps), oldest, len(stamps) > most or now - oldest > days * DAY_SECONDS))
    return sorted(found, key=lambda b: (-b.commits, b.branch))


def describe(root: Path, now: float | None = None) -> list[str]:
    """pool show 줄들: 밀린 분기 한 줄, 한도를 넘은 분기는 ⚠⚠ 한 줄 더."""
    found = behind(root, now)
    if not found:
        return []
    lines = ["[통합에 안 들어간 커밋] " + listed(found)]
    late = [b for b in found if b.late]
    if late:
        days, most = limits(root)
        lines.append(f"⚠⚠ [통합에서 밀림] {listed(late)} ← 한도 {days}일·{most}커밋(설정 drift). "
                     "통합 분기만 보고 '안 됐다'고 답하지 말고, 그 분기를 합치거나 먼저 묶음에 올릴 것")
    return lines


def listed(found: list[Behind]) -> str:
    rest = len(found) - SHOWN
    return ", ".join(b.text() for b in found[:SHOWN]) + (f" 외 {rest}개" if rest > 0 else "")
