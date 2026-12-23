"""통합 분기에 안 들어간 커밋이 쌓인 분기 찾기(crew.py pool show).
2026-12-23: 한 분야 분기가 통합 분기보다 109커밋(하루 넘게), 다른 분기가 82커밋 밀려 있었는데,
통합 분기만 본 쪽이 "그 일은 시작도 안 됐다"고 잘못 답했다. 분기마다 밀린 양을 늘 보이게 한다.
내용은 이미 통합 분기에 들어갔는데 커밋 번호만 다른 옛 분기(다시 쓴 커밋·손으로 옮긴 병합)는 밀림으로 세지 않고
"내용 들어 있음·정리 후보"로 따로 보인다(board audit ④도 이 파일을 쓴다)."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import settings
from gitcmd import git, worktrees

DAY_SECONDS = 86400
SHOWN = 8  # 한 줄에 이름을 보일 분기 수(많은 순)
CHERRY_MAX = 20  # 커밋이 이보다 많은 분기는 패치 대조(git cherry)를 건너뜀: 느리고, 그만큼 커밋이 모두 같은 패치일 일이 드물다
PATHSPEC_MAX = 200  # 바뀐 파일이 이보다 적으면 두 끝 비교를 그 파일들로만(빠름)
WORKERS = 8  # 분기마다 git을 나눠 부름(로컬 분기가 수십 개면 몇 분 걸리던 것)


@dataclass(frozen=True)
class Behind:
    branch: str
    commits: int
    oldest: float  # 안 들어간 커밋 중 가장 오래된 커밋 시각(유닉스 초)
    late: bool  # 설정 한도를 넘었나(내용이 들어 있으면 넘지 않은 것으로 본다)
    landed: bool = False  # 커밋 번호는 다르지만 바꾼 내용이 이미 통합 분기에 있음

    def text(self) -> str:
        return f"{self.branch} {self.commits}커밋·{time.strftime('%m-%d', time.localtime(self.oldest))}부터"


def limits(root: Path) -> tuple[int, int]:
    """(하루 수, 커밋 수) 한도. 설정 "drift": {"maxDays": 1, "maxCommits": 30}."""
    return settings.count(root, "drift", "maxDays", 1), settings.count(root, "drift", "maxCommits", 30)


def content_in(root: Path, ref: str, branch: str, commits: int) -> bool:
    """분기가 바꾼 파일이 통합 분기 끝에서 모두 같은 내용인가, 아니면 커밋마다 같은 패치가 통합 분기에 있나(git cherry)."""
    head = f"refs/heads/{branch}"
    own = git(root, "-c", "core.quotepath=false", "diff", "--name-only", f"{ref}...{head}")
    if own.returncode != 0:  # 공통 조상이 없는 분기 등
        return False
    changed = own.stdout.splitlines()
    if not changed:
        return True
    only = ["--", *changed] if len(changed) <= PATHSPEC_MAX else []
    if not set(changed) & set(git(root, "-c", "core.quotepath=false", "diff", "--name-only", ref, head, *only).stdout.splitlines()):
        return True
    if commits > CHERRY_MAX:
        return False
    marks = [line[:1] for line in git(root, "cherry", ref, head).stdout.splitlines() if line.strip()]
    return bool(marks) and all(mark == "-" for mark in marks)


def local_branches(root: Path) -> list[str]:
    return git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout.split()


def behind(root: Path, now: float | None = None, every: bool = False) -> list[Behind]:
    """통합 분기에 안 들어간 커밋이 있는 분기. 기본은 워크트리마다 꺼낸 분기, every면 모든 로컬 분기.
    통합 분기를 쓰지 않으면 빈 목록."""
    name = settings.integrate(root)
    ref = settings.tip_ref(root, name) if name else ""
    if not ref:
        return []
    days, most = limits(root)
    now = time.time() if now is None else now
    branches = local_branches(root) if every else [branch for _, branch in worktrees(root)]
    wanted = [b for b in dict.fromkeys(branches) if b and b != name and not b.startswith("pool_")]

    def look(branch: str) -> Behind | None:
        stamps = [int(s) for s in git(root, "log", "--format=%ct", f"{ref}..refs/heads/{branch}").stdout.split() if s.isdigit()]
        if not stamps:
            return None
        oldest = min(stamps)
        landed = content_in(root, ref, branch, len(stamps))
        late = not landed and (len(stamps) > most or now - oldest > days * DAY_SECONDS)
        return Behind(branch, len(stamps), oldest, late, landed)

    with ThreadPoolExecutor(WORKERS) as pool:
        found = [b for b in pool.map(look, wanted) if b]
    return sorted(found, key=lambda b: (-b.commits, b.branch))


def describe(root: Path, now: float | None = None) -> list[str]:
    """pool show 줄들: 밀린 분기 한 줄, 한도를 넘은 분기는 ⚠⚠ 한 줄 더."""
    found = behind(root, now)
    waiting = [b for b in found if not b.landed]
    landed = [b for b in found if b.landed]
    lines = ["[통합에 안 들어간 커밋] " + listed(waiting)] if waiting else []
    if landed:
        lines.append("[내용 들어 있음·정리 후보] " + listed(landed) + " ← 커밋 번호만 다르고 내용은 통합 분기에 있음")
    late = [b for b in found if b.late]
    if late:
        days, most = limits(root)
        lines.append(f"⚠⚠ [통합에서 밀림] {listed(late)} ← 한도 {days}일·{most}커밋(설정 drift). "
                     "통합 분기만 보고 '안 됐다'고 답하지 말고, 그 분기를 합치거나 먼저 묶음에 올릴 것")
    return lines


def listed(found: list[Behind]) -> str:
    rest = len(found) - SHOWN
    return ", ".join(b.text() for b in found[:SHOWN]) + (f" 외 {rest}개" if rest > 0 else "")
