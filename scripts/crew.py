"""세션 운영 도구(지휘 모드). 표준 라이브러리만 사용.

name-check 이름          세션·워크트리 이름 규칙(영어 한 단어, 겹치면 _기능)
lock take|free|show      에디터 하나를 여러 세션이 차례로 쓰기
worktree check 폴더      세션을 닫기 전 점검(커밋 안 한 변경, 앞선 커밋)
worktree rename 폴더 역할 브랜치 이름 바꾸기 + 폴더 옮기기(커밋 유지)
pool take|free|show       테스트 에디터 풀: 빈 자리를 잡아 그 워크트리에 내 브랜치를 꺼낸다(에디터는 계속 켜 둠)
tidy --root 저장소       모든 워크트리 표: 브랜치·안 올린 변경·main에 없는 커밋·유니티 에디터 열림 → 정리 판정

자세한 흐름: references/command-center.md 6장.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

NAME_RULE = re.compile(r"^[a-z]+(_[a-z]+)?$")
STALE_MINUTES = 30
DEFAULT_PREFIX = "claude/"
MOVE_TRIES = 6
MOVE_WAIT_SECONDS = 0.5


def say(text: str) -> None:
    print(text)


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")


# ---------- 이름 ----------
def name_ok(name: str) -> bool:
    return bool(NAME_RULE.match(name))


def cmd_name_check(args: argparse.Namespace) -> int:
    if name_ok(args.name):
        say(f"[통과] {args.name}")
        return 0
    say(f"[실패] {args.name}: 역할을 드러내는 영어 소문자 한 단어(예: growth), 겹치면 _기능 하나(예: growth_inventory)")
    return 1


# ---------- 잠금 ----------
def read_lock(path: Path) -> tuple[str, datetime | None]:
    text = path.read_text(encoding="utf-8").strip()
    parts = text.split(" ", 1)
    who = parts[0] if parts else ""
    when = None
    if len(parts) == 2:
        try:
            when = datetime.fromisoformat(parts[1].strip())
        except ValueError:
            when = None
    return who, when


def age_minutes(when: datetime | None) -> float | None:
    if when is None:
        return None
    return (datetime.now() - when).total_seconds() / 60


def cmd_lock(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if args.action == "show":
        if not path.exists():
            say("[잠금] 비어 있음")
            return 0
        who, when = read_lock(path)
        age = age_minutes(when)
        say(f"[잠금] {who} 사용 중" + (f" ({age:.0f}분째)" if age is not None else ""))
        return 0

    if not args.who:
        say("[실패] --who(세션 이름)가 필요합니다")
        return 2

    if args.action == "take":
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().isoformat(timespec="seconds")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            who, when = read_lock(path)
            age = age_minutes(when)
            if age is not None and age >= args.stale_min:
                say(f"[오래됨] {who}가 {age:.0f}분째 잡고 있습니다. 빼앗지 말고 {who} 세션에 물어보세요.")
                return 3
            say(f"[사용 중] {who}가 쓰는 중입니다. 기다렸다가 다시 시도하세요.")
            return 1
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{args.who} {stamp}")
        say(f"[잠금] {args.who}가 잡음 ({stamp})")
        return 0

    # free
    if not path.exists():
        say("[잠금] 이미 비어 있음")
        return 0
    who, _ = read_lock(path)
    if who != args.who:
        say(f"[실패] 주인은 {who}입니다. 남의 잠금은 풀지 않습니다.")
        return 1
    path.unlink()
    say(f"[잠금] {args.who}가 풂")
    return 0


# ---------- 워크트리 ----------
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


# ---------- 테스트 에디터 풀 ----------
def pool_paths(root: Path, slot: str) -> tuple[Path, Path]:
    return root / ".git" / "editor-pool" / f"{slot}.lock", root / ".claude" / "worktrees" / slot


def cmd_pool(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    slots = [s.strip() for s in args.slots.split(",") if s.strip()]
    if args.action == "show":
        for slot in slots:
            lock, tree = pool_paths(root, slot)
            state = "비어 있음"
            if lock.exists():
                who, when = read_lock(lock)
                age = age_minutes(when)
                state = f"{who} 사용 중" + (f" ({age:.0f}분째)" if age is not None else "")
            head = git(tree, "log", "-1", "--format=%h %s").stdout.strip() if tree.exists() else "워크트리 없음"
            say(f"[풀] {slot}: {state} | {head}")
        return 0
    if not args.who:
        say("[실패] --who(세션 이름)가 필요합니다")
        return 2
    if args.action == "free":
        for slot in slots:
            lock, _ = pool_paths(root, slot)
            if lock.exists() and read_lock(lock)[0] == args.who:
                lock.unlink()
                say(f"[풀] {slot}을 풂({args.who})")
                return 0
        say(f"[풀] {args.who}가 잡은 자리가 없습니다")
        return 0
    # take
    for slot in slots:
        lock, tree = pool_paths(root, slot)
        if not tree.exists():
            continue
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{args.who} {datetime.now().isoformat(timespec='seconds')}")
        if args.branch:
            git(tree, "reset", "-q", "--hard")
            git(tree, "clean", "-qfd", "-e", "Library", "-e", "Temp", "-e", "Logs", "-e", "UserSettings")
            moved = git(tree, "checkout", "-q", "--detach", args.branch)
            if moved.returncode != 0:
                lock.unlink()
                say(f"[실패] {args.branch}를 꺼내지 못함: {moved.stderr.strip()}")
                return 1
        say(f"[풀] {args.who}가 {slot}을 잡음")
        say("먼저 에디터 새로 고침: unity command script eval \"UnityEditor.AssetDatabase.Refresh(); return 0;\" → 컴파일 끝날 때까지 기다린 뒤 테스트")
        say(f"테스트: unity test \"{tree}\" (끝나면 crew.py pool free --who {args.who})")
        return 0
    say("[풀] 빈 자리가 없습니다. 에디터를 새로 켜지 말고 코드·문서를 쓰다가 다시 시도하세요.")
    return 1


def classify(dirty: int, ahead: int | None, editor_open: bool) -> str:
    """정리 판정(순수 함수). 보관해도 되는지는 남은 작업이 0일 때만."""
    if dirty:
        return "커밋 안 한 변경 있음 — 그 세션이 커밋"
    if ahead is None:
        return "비교 불가 — 직접 확인"
    if ahead:
        return "main에 없는 커밋 있음 — 병합 대기"
    if editor_open:
        return "남은 작업 없음 — 에디터 닫고 보관 가능"
    return "남은 작업 없음 — 보관 가능"


def list_worktrees(root: Path) -> list[Path]:
    out = git(root, "worktree", "list", "--porcelain").stdout
    return [Path(line[len("worktree "):].strip()) for line in out.splitlines() if line.startswith("worktree ")]


def open_editor_projects() -> list[str]:
    """열린 유니티 에디터의 -projectPath 목록(Windows만, 다른 OS는 빈 목록)."""
    if os.name != "nt":
        return []
    script = ("Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | "
              "ForEach-Object { $_.CommandLine }")
    run = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    paths = []
    for line in run.stdout.splitlines():
        found = re.search(r'-projectpath\s+"?([^"]+?)"?(\s+-|$)', line, re.IGNORECASE)
        if found:
            paths.append(found.group(1).strip())
    return paths


def same_path(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(str(b)))


def cmd_tidy(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if not (root / ".git").exists():
        say(f"[실패] 저장소가 아닙니다: {root}")
        return 1
    editors = args.editor if args.editor is not None else open_editor_projects()
    say("| 워크트리 | 브랜치 | 안 올린 변경 | main에 없는 커밋 | 에디터 | 판정 |")
    say("|---|---|---|---|---|---|")
    for folder in list_worktrees(root):
        if not folder.exists():
            say(f"| {folder.name} | - | - | - | - | 폴더 없음 — `git worktree prune` 대상(사용자 승인) |")
            continue
        branch, dirty, ahead = worktree_state(folder, args.base)
        opened = any(same_path(e, folder) for e in editors)
        ahead_text = "?" if ahead is None else str(ahead)
        say(f"| {folder.name} | {branch} | {dirty} | {ahead_text} | {'열림' if opened else '-'} | {classify(dirty, ahead, opened)} |")
    say(f"[에디터] 열린 유니티 {len(editors)}개")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="dragon-shine 세션 운영 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    name = sub.add_parser("name-check")
    name.add_argument("name")
    name.set_defaults(func=cmd_name_check)

    lock = sub.add_parser("lock")
    lock.add_argument("action", choices=["take", "free", "show"])
    lock.add_argument("--file", required=True)
    lock.add_argument("--who")
    lock.add_argument("--stale-min", type=float, default=STALE_MINUTES)
    lock.set_defaults(func=cmd_lock)

    tree = sub.add_parser("worktree")
    tree.add_argument("action", choices=["check", "rename"])
    tree.add_argument("folder")
    tree.add_argument("role", nargs="?")
    tree.add_argument("--base", default="origin/main")
    tree.add_argument("--prefix", default=DEFAULT_PREFIX)
    tree.set_defaults(func=cmd_worktree)

    pool = sub.add_parser("pool")
    pool.add_argument("action", choices=["take", "free", "show"])
    pool.add_argument("--root", required=True)
    pool.add_argument("--slots", default="pool_a,pool_b")
    pool.add_argument("--who")
    pool.add_argument("--branch", help="그 자리 워크트리에 꺼낼 브랜치·커밋(커밋된 것만 테스트됨)")
    pool.set_defaults(func=cmd_pool)

    tidy = sub.add_parser("tidy")
    tidy.add_argument("--root", required=True)
    tidy.add_argument("--base", default="origin/main")
    tidy.add_argument("--editor", action="append", help="열린 에디터 경로(테스트용, 주면 프로세스를 읽지 않음)")
    tidy.set_defaults(func=cmd_tidy)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.command == "worktree" and args.action == "rename" and not args.role:
        say("[실패] rename에는 역할 이름이 필요합니다")
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
