"""워크트리·분기의 이름 규칙, 닫기 전 점검, 이름 바꾸기(crew.py name-check, worktree)."""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

from gitcmd import git
from tell import say

NAME_RULE = re.compile(r"^[a-z]+(_[a-z]+)?$")
BRANCH_RULE = re.compile(r"^[a-z][a-z0-9]*([-_][a-z0-9]+)*$")
CODE_WORD = re.compile(r"^(?=.*\d)[0-9a-f]{6,}$|^\d{4,}$")  # 앱이 붙인 꼬리(b43ac8)나 시각(2300, 161635)
DEFAULT_PREFIX = "claude/"
MOVE_TRIES = 6
MOVE_WAIT_SECONDS = 0.5


def name_ok(name: str) -> bool:
    return bool(NAME_RULE.match(name))


def branch_ok(name: str) -> bool:
    body = name.removeprefix(DEFAULT_PREFIX)
    return bool(BRANCH_RULE.match(body)) and not any(CODE_WORD.match(word) for word in re.split(r"[-_]", body))


def cmd_name_check(args: argparse.Namespace) -> int:
    if args.name.startswith(DEFAULT_PREFIX):
        if branch_ok(args.name):
            say(f"[통과] {args.name}")
            return 0
        say(f"[실패] {args.name}: claude/<분야>-<하는 일>을 영어 낱말로(예: claude/art-archer-pose). 무작위 꼬리(b43ac8)·시각·날짜 금지")
        return 1
    if name_ok(args.name):
        say(f"[통과] {args.name}")
        return 0
    say(f"[실패] {args.name}: 역할을 드러내는 영어 소문자 한 단어(예: growth), 겹치면 _기능 하나(예: growth_inventory)")
    return 1


def worktree_state(folder: Path, base: str) -> tuple[str, int, int | None]:
    branch = git(folder, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    dirty = [line for line in git(folder, "status", "--porcelain").stdout.splitlines() if line.strip()]
    ahead_run = git(folder, "rev-list", "--count", f"{base}..HEAD")
    ahead = int(ahead_run.stdout.strip()) if ahead_run.returncode == 0 else None
    return branch, len(dirty), ahead


def cmd_worktree(args: argparse.Namespace) -> int:
    folder = Path(args.folder).resolve()
    if not (folder / ".git").exists():
        say(f"[실패] 워크트리가 아닙니다: {folder}")
        return 1

    if args.action == "check":
        branch, dirty, ahead = worktree_state(folder, args.base)
        ahead_text = "알 수 없음" if ahead is None else str(ahead)
        say(f"[워크트리] {folder.name} 브랜치 {branch}, 커밋 안 한 변경 {dirty}, {args.base}보다 앞선 커밋 {ahead_text}")
        if dirty:
            say("[실패] 커밋 안 한 변경이 있습니다. 그 세션이 커밋한 뒤 닫으세요.")
            return 1
        return 0

    # rename
    role = args.role
    if not name_ok(role):
        say(f"[실패] 이름 규칙 위반: {role}")
        return 1
    target = folder.parent / role
    if target.exists():
        say(f"[실패] 이미 있는 폴더입니다: {target}")
        return 1
    branch, dirty, _ = worktree_state(folder, args.base)
    if dirty:
        say("[실패] 커밋 안 한 변경이 있어 옮기지 않습니다.")
        return 1
    new_branch = f"{args.prefix}{role}"
    if branch != new_branch:
        renamed = git(folder, "branch", "-m", branch, new_branch)
        if renamed.returncode != 0:
            say(f"[실패] 브랜치 이름 바꾸기: {renamed.stderr.strip()}")
            return 1
    # 옮기는 폴더 안에서 실행하면 Windows가 이동을 막는다 → 저장소 본체 폴더에서 실행
    common = Path(git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    # Windows는 백신·색인 서비스가 방금 쓴 파일을 잠깐 잡아 이동이 실패할 수 있다 → 짧게 기다렸다 다시 시도
    moved = git(common.parent, "worktree", "move", str(folder), str(target))
    tries = 1
    while moved.returncode != 0 and "Permission denied" in moved.stderr and tries < MOVE_TRIES:
        time.sleep(MOVE_WAIT_SECONDS)
        moved = git(common.parent, "worktree", "move", str(folder), str(target))
        tries += 1
    if moved.returncode != 0:
        say(f"[실패] 폴더 옮기기(쓰는 프로그램이 있으면 실패): {moved.stderr.strip()}")
        return 1
    say(f"[완료] {folder.name} → {role}, 브랜치 {new_branch}")
    say(f"새 세션 cwd(실제 경로): {target}")
    return 0
