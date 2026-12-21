"""세션 운영 도구(지휘 모드). 표준 라이브러리만 사용.

name-check 이름          워크트리 이름 규칙(영어 한 단어, 겹치면 _기능), claude/로 시작하면 분기 이름 규칙
lock take|free|show      에디터 하나를 여러 세션이 차례로 쓰기
worktree check 폴더      세션을 닫기 전 점검(커밋 안 한 변경, 앞선 커밋)
worktree rename 폴더 역할 브랜치 이름 바꾸기 + 폴더 옮기기(커밋 유지)
pure-test                유니티 없는 순수 시험(quickTest, dotnet)을 지금 커밋으로 돌리고 기록한다. 같은 커밋의 pool submit·pool test --rest는 통과한 것을 에디터에서 뺀다
pool submit              시험은 이걸로: 분기를 올려 두면 다른 분기와 한 묶음으로 합쳐 에디터 한 번으로 시험하고 결과를 준다(batch.py)
pool take|free|show|leave 자리 직접 잡기(캡처·플레이 확인·측정만). 없으면 대기 줄, 잡고 풀 때 패널 기록. 임대가 끝나면 남이 거둘 수 있다(lease.py)
pool test                잡은 자리에서 시험하고 저절로 푼다(--keep이면 안 풂)
pool keep                도구 밖에서 오래 쓸 때 임대를 늘리고 이유를 남김
pool setup               설정(editors.pool)보다 모자란 자리의 워크트리만 만들고 에디터 켜는 명령을 안내
heavy -- 명령            무거운 시험을 컴퓨터 전체에서 설정(heavy.slots)만큼만, 스레드·우선순위를 눌러 돌림(heavy.py)
pool stats               단계별로 걸린 시간의 하루 합(pool_log.py)
tidy --root 저장소       모든 워크트리 표: 브랜치·안 올린 변경·main에 없는 커밋·유니티 에디터 열림 → 정리 판정, 끝에 [정리 신호](설정 한도와 견줌)

자세한 흐름: references/command-center.md 6장.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import io
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch  # noqa: E402
import board  # noqa: E402
import dialog_guard  # noqa: E402
import heavy  # noqa: E402
import lease  # noqa: E402
import memory  # noqa: E402
import pool_health  # noqa: E402
import pool_log  # noqa: E402
import precheck  # noqa: E402
import quick  # noqa: E402
import settings  # noqa: E402
import shine_files  # noqa: E402

NAME_RULE = re.compile(r"^[a-z]+(_[a-z]+)?$")
BRANCH_RULE = re.compile(r"^[a-z][a-z0-9]*([-_][a-z0-9]+)*$")
CODE_WORD = re.compile(r"^(?=.*\d)[0-9a-f]{6,}$|^\d{4,}$")  # 앱이 붙인 꼬리(b43ac8)나 시각(2300, 161635)
SPARE_BRANCHES = 3  # main·통합 분기·곧 합칠 것. 워크트리 수에 이만큼 더한 것을 넘으면 정리한다
STALE_MINUTES = 30
DEFAULT_PREFIX = "claude/"
MOVE_TRIES = 6
MOVE_WAIT_SECONDS = 0.5


def say(text: str) -> None:
    print(text, flush=True)  # 뒤이어 도는 명령의 글보다 먼저 나오게


PURE_TIMEOUT_SECONDS = 1200  # 유니티 없는 시험 326번 중 가장 긴 것이 8분(2026-12-21)
FETCH_TIMEOUT_SECONDS = 120


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")


# ---------- 이름 ----------
def name_ok(name: str) -> bool:
    return bool(NAME_RULE.match(name))


def branch_ok(name: str) -> bool:
    body = name.removeprefix(DEFAULT_PREFIX)
    return bool(BRANCH_RULE.match(body)) and not any(CODE_WORD.match(word) for word in re.split(r"[-_]", body))


def branch_report(root: Path, trees: int, base: str) -> list[str]:
    """이름이 알아보기 어려운 분기, 지워도 잃을 것이 없는 분기, 너무 많은 분기를 알린다(읽기만)."""
    def listed(*args: str) -> list[str]:
        return git(root, "for-each-ref", "--format=%(refname:short)", *args, "refs/heads").stdout.split()

    names = listed()
    used = set(re.findall(r"^branch refs/heads/(.+)$", git(root, "worktree", "list", "--porcelain").stdout, re.M))
    unclear = [name for name in names if not name.startswith("batch/") and not branch_ok(name)]
    merged = [name for name in listed(f"--merged={base}") if name not in used and name != base.removeprefix("origin/")]
    inside = []
    for name in names:
        if name in used or name in merged:
            continue
        owner = next((other for other in listed(f"--contains={name}") if other != name), None)
        if owner:
            inside.append(f"{name} ⊂ {owner}")
    lines = [f"[분기] 로컬 {len(names)}개" + (f" — 많음(워크트리 {trees} + {SPARE_BRANCHES}까지), 정리할 때" if len(names) > trees + SPARE_BRANCHES else "")]
    for title, rows in (("이름을 바꿀 것", unclear), ("합쳐져서 지울 것", merged), ("다른 분기에 다 들어 있어 지울 것", inside)):
        if rows:
            lines.append(f"  {title} {len(rows)}개: " + ", ".join(rows[:10]) + (" …" if len(rows) > 10 else ""))
    return lines


DATED_REPORT = re.compile(r"^\d{4}-\d{2}-\d{2}")


def shown_at(root: Path, ref: str, path: str) -> str | None:
    done = git(root, "show", f"{ref}:{path}")
    return done.stdout if done.returncode == 0 else None


def tidy_signals(root: Path, ref: str) -> list[str]:
    """다시 쌓이는 것(워크트리·합친 원격 분기·결정 문서·날짜 보고)을 기준 커밋의 설정 한도와 견준다. 설정이 없는 줄은 뺀다."""
    _, config = settings.read(root, ref)
    integrate = config.get("batch", {}).get("integrate", "")
    lines = [f"[정리 신호] 기준 {ref.removeprefix('refs/remotes/').removeprefix('refs/heads/')}"]

    def over(now: int, limit: int) -> str:
        return " — 넘음, dragon-shine-session-tidy로 정리" if now > limit else ""

    pool = config.get("editors", {}).get("pool")
    if type(pool) is int and pool >= 1:
        leads_doc = config.get("board", {}).get("leads", "")
        leads = {lead["owner"] for lead in board.parse_leads(shown_at(root, ref, leads_doc) or "")} if leads_doc else set()
        keep = leads | set(settings.slot_names(pool))
        entries: list[list] = []
        for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines():
            if line.startswith("worktree "):
                entries.append([Path(line[len("worktree "):].strip()), ""])
            elif line.startswith("branch refs/heads/") and entries:
                entries[-1][1] = line[len("branch refs/heads/"):]
        extra = [path.name for path, branch in entries[1:] if path.name not in keep and not (integrate and branch == integrate)]
        trees = len(entries)
        limit = 1 + len(leads) + (1 if integrate else 0) + pool
        lines.append(f"  워크트리 {trees}개 / {limit}개(본체 1 + 대장 {len(leads)} + 통합 {1 if integrate else 0} + 풀 {pool})"
                     + over(trees, limit) + (f": 설정 밖 {', '.join(extra[:10])}" if trees > limit and extra else ""))

    remote_base = {"origin/HEAD", "origin", "origin/main", f"origin/{integrate}"}
    merged = [name for name in git(root, "for-each-ref", "--format=%(refname:short)", f"--merged={ref}", "refs/remotes/origin").stdout.split()
              if name not in remote_base]
    if merged:
        named = [name for name in merged if git(root, "grep", "-q", "-F", name.removeprefix("origin/"), ref, "--").returncode == 0]
        free = [name for name in merged if name not in named]
        lines.append(f"  원격 분기 중 기준에 다 들어간 것 {len(free)}개" + (": " + ", ".join(free[:10]) + (" …" if len(free) > 10 else "") if free else "")
                     + (f" (저장소에 이름이 적혀 남길 것: {', '.join(named[:5])})" if named else ""))

    tidy = config.get("tidy", {})
    decisions, decisions_max = tidy.get("decisions"), tidy.get("decisionsMaxLines")
    if decisions and type(decisions_max) is int:
        count = len((shown_at(root, ref, decisions) or "").splitlines())
        lines.append(f"  결정 문서 {decisions} {count}줄 / {decisions_max}줄" + over(count, decisions_max))
    reports, reports_max = tidy.get("reports"), tidy.get("reportsMax")
    if reports and type(reports_max) is int:
        names = git(root, "ls-tree", "--name-only", f"{ref}:{reports}").stdout.split()
        count = sum(1 for name in names if DATED_REPORT.match(name))
        lines.append(f"  날짜 보고 {reports} {count}개 / {reports_max}개" + over(count, reports_max))
    return lines if len(lines) > 1 else []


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
    return (lease.now() - when).total_seconds() / 60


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
POOL_DIR = (".git", "editor-pool")
MAIN_SLOT = "main"
QUEUE_STALE_MINUTES = 10


def pool_paths(root: Path, slot: str) -> tuple[Path, Path]:
    lock = root.joinpath(*POOL_DIR) / f"{slot}.lock"
    tree = root if slot == MAIN_SLOT else root / ".claude" / "worktrees" / slot
    return lock, tree


def held_slots(root: Path, only: str | None = None) -> list[str]:
    """지금 잡혀 있는 자리(메인은 맨 뒤). 개수를 줄여 설정에서 빠진 자리도 쓰던 사람은 여기서 찾아 풀 수 있다. only = --slots."""
    found = sorted((lock.stem for lock in root.joinpath(*POOL_DIR).glob("*.lock")), key=lambda slot: (slot == MAIN_SLOT, slot))
    return [slot for slot in found if not only or slot in (*split_names(only), MAIN_SLOT)]


def split_names(text: str | None) -> list[str]:
    return [name.strip() for name in (text or "").split(",") if name.strip()]


def leftover_slots(root: Path, slots: list[str]) -> list[str]:
    """설정보다 많아 남은 자리(잡혀 있거나 워크트리가 있음)."""
    found = {*held_slots(root), *(tree.name for tree in pool_paths(root, "x")[1].parent.glob("pool_*"))}
    return sorted(name for name in found if settings.POOL_NAME.fullmatch(name) and name not in slots)


def queue_path(root: Path) -> Path:
    return root.joinpath(*POOL_DIR) / "queue.txt"


def read_queue(root: Path) -> list[tuple[str, datetime | None]]:
    """대기 줄(순서대로). 오래 다시 시도하지 않은 이름은 빠진다."""
    path = queue_path(root)
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        who, _, stamp = line.partition(" ")
        try:
            when = datetime.fromisoformat(stamp.strip())
        except ValueError:
            when = None
        age = age_minutes(when)
        if age is not None and age >= QUEUE_STALE_MINUTES:
            continue
        entries.append((who, when))
    return entries


def write_queue(root: Path, entries: list[tuple[str, datetime | None]]) -> None:
    path = queue_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{who} {(when or lease.now()).isoformat(timespec='seconds')}" for who, when in entries]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def join_queue(root: Path, who: str, first: bool = False) -> int:
    """줄에 서거나(이미 있으면 시간만 새로) 몇 번째인지 돌려준다(1부터). first = 맨 앞(사용자 확인처럼 급한 일, 메인만)."""
    entries = [(w, t) for w, t in read_queue(root) if w != who]
    old = [w for w, _ in read_queue(root)]
    now = lease.now()
    if first:
        entries.insert(0, (who, now))
    elif who in old:
        entries.insert(old.index(who), (who, now))
    else:
        entries.append((who, now))
    write_queue(root, entries)
    return [w for w, _ in entries].index(who) + 1


def leave_queue(root: Path, who: str) -> None:
    write_queue(root, [(w, t) for w, t in read_queue(root) if w != who])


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


def tracked_changes(tree: Path) -> int:
    out = git(tree, "status", "--porcelain", "--untracked-files=no").stdout
    return len([line for line in out.splitlines() if line.strip()])


def check_out(tree: Path, branch: str) -> str | None:
    """분기를 꺼내고 정말 그 커밋인지 확인한다. 아니면 이유."""
    moved = git(tree, "checkout", "-q", "--detach", branch)
    if moved.returncode != 0:
        return f"{branch}를 꺼내지 못함: {moved.stderr.strip()}"
    return head_mismatch(tree, branch)


def head_mismatch(tree: Path, branch: str) -> str | None:
    """자리에 꺼낸 커밋이 분기 끝과 다르면 이유(옛 코드로 돌린 시험은 모두 헛일)."""
    want = git(tree, "rev-parse", "-q", "--verify", f"{branch}^{{commit}}").stdout.strip()
    head = git(tree, "rev-parse", "HEAD").stdout.strip()
    if want and want == head:
        return None
    return f"자리의 커밋 {head[:8]}이 {branch}의 {want[:8] or '(없음)'}와 다름"


def take_slot(root: Path, slot: str, who: str, branch: str | None) -> str | None:
    """자리 하나를 잡아 브랜치를 꺼낸다. 잡으면 None, 못 잡으면 이유(빈 문자열 = 이미 사용 중)."""
    lock, tree = pool_paths(root, slot)
    if not tree.exists():
        return ""
    if slot == MAIN_SLOT and tracked_changes(tree):
        return ""
    length = lease.minutes(root)
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return ""
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"{who} {lease.now().isoformat(timespec='seconds')}")
    dialog_guard.start_background()
    if not has_lease(slot, who):
        return fill_slot(root, slot, branch)
    with lease.using(lock, USE_WAIT_SECONDS):  # 꺼내는 동안은 거두지 못하게
        lease.write(lock, length)
        problem = fill_slot(root, slot, branch)
        if problem is None:
            lease.write(lock, length)
    return problem


def drop_lock(lock: Path) -> None:
    """잠금과 거기 딸린 표시를 지운다. 잠금이 맨 나중이라 다음 사람의 표시를 지우지 않는다."""
    for mark in (".branch", ".warned", ".home", ".lease"):
        shine_files.remove(lock.with_suffix(mark))
    shine_files.remove(lock)


def fill_slot(root: Path, slot: str, branch: str | None) -> str | None:
    """방금 잡은 자리에 브랜치를 꺼낸다. 못 꺼내면 자리를 놓고 이유."""
    lock, tree = pool_paths(root, slot)
    if not branch:
        return None
    if slot == MAIN_SLOT:
        home = git(tree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        lock.with_suffix(".home").write_text(home, encoding="utf-8")
    else:
        if pool_health.clear_left_index_lock(tree):
            say(f"[풀] {slot}: 끊긴 git이 남긴 index.lock을 치움")
        git(tree, "reset", "-q", "--hard")
        git(tree, "clean", "-qfd", "-e", "Library", "-e", "Temp", "-e", "Logs", "-e", "UserSettings")
    blocked = blank_editor_scene(tree)
    if blocked:
        drop_lock(lock)
        return f"{branch}를 꺼내지 않음: {blocked}"
    wrong = check_out(tree, branch)
    if wrong:
        drop_lock(lock)
        return wrong
    lock.with_suffix(".branch").write_text(branch, encoding="utf-8")
    return None


USE_WAIT_SECONDS = 10  # 다른 명령이 자리를 잠깐 보는 동안 기다릴 시간

TEST_TIMEOUT_SECONDS = 1800  # 시험 862번 중 가장 긴 것이 22분(2026-12-21)

BLANK_SCENE = ("UnityEditor.SceneManagement.EditorSceneManager.NewScene("
               "UnityEditor.SceneManagement.NewSceneSetup.EmptyScene); return 0;")


def warn_long_holds(root: Path) -> None:
    """임대가 없는 자리(메인, 옛 도구로 잡은 자리)를 오래 잡고 있으면 패널 기록에 한 번만 알린다(줄에서 기다리는 쪽이 대신 본다)."""
    limit = lease.minutes(root)
    for lock in root.joinpath(*POOL_DIR).glob("*.lock"):
        who, when = read_lock(lock)
        age, told = age_minutes(when), lock.with_suffix(".warned")
        if who == BATCH_WHO or lease.read(lock) or age is None or age < limit or (told.exists() and told.read_text(encoding="utf-8") == str(when)):
            continue
        told.write_text(str(when), encoding="utf-8")
        announce(root, f"⚠ 풀 {lock.stem}: {who}가 {age:.0f}분째 잡고 있음(제한 {limit}분). 바로 free하고, 시험은 pool submit으로")


def open_blank_scene(unity: str, tree: Path) -> str | None:
    """켜져 있는 에디터에 빈 씬을 저장 없이 연다. 못 열면 이유."""
    try:
        done = subprocess.run([unity, "command", "script", "eval", BLANK_SCENE, "--project-path", str(tree),
                               "--timeout", "120"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=150)
    except (subprocess.TimeoutExpired, OSError):
        return "에디터가 빈 씬 열기에 답하지 않음(확인 창이 떠 있는지 메인에 알림)"
    if done.returncode != 0:
        return f"에디터가 빈 씬을 열지 못함: {(done.stderr or done.stdout).strip()[-200:]}"
    return None


def blank_editor_scene(tree: Path) -> str | None:
    """브랜치를 바꾸기 전에 그 폴더의 에디터에 빈 씬을 연다. 못 열면 이유(그때는 브랜치를 바꾸지 않는다).
    열린 씬 파일이 밖에서 바뀌면 에디터가 확인 창을 띄워 멈추기 때문이다(2026-12-12 pool_a).
    2026-12-13: 에디터가 바빠 30초 안에 답하지 않으면 그냥 넘어가 브랜치를 바꿨고, main·pool_a가 확인 창에 멈췄다.
    그 폴더에 켜진 에디터가 없으면 넘어간다.
    2026-12-13: 에디터 셋이 켜져 있으면 unity status가 30초 가까이 걸려 자리 잡기가 실패했다. 90초까지 기다린다.
    2026-12-15: 굽기가 도는 동안 92초 걸려 빈 자리 잡기가 세 번 실패했다. 180초까지 기다린다."""
    unity = shutil.which("unity")
    if not unity:
        return None
    opened = editor_open(unity, tree)
    if opened is None:
        return "unity status가 답하지 않음"
    return open_blank_scene(unity, tree) if opened else None


def editor_open(unity: str, tree: Path) -> bool | None:
    """그 폴더의 에디터가 켜져 있는가. 답이 없으면 None."""
    try:
        listing = subprocess.run([unity, "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    here = os.path.normcase(os.path.normpath(str(tree)))
    return any(os.path.normcase(os.path.normpath(line.split("\t")[2])) == here
               for line in listing.splitlines() if line.count("\t") >= 3)


def editor_busy(tree: Path) -> str:
    """그 폴더의 에디터가 플레이·컴파일·시험 중이면 이유, 쉬고 있거나 꺼져 있으면 빈 글. 모르면 바쁜 것으로 본다."""
    unity = shutil.which("unity")
    if not unity:
        return ""
    opened = editor_open(unity, tree)
    if not opened:
        return "unity status가 답하지 않음" if opened is None else ""

    def ask(*args: str) -> str:
        try:
            return subprocess.run([unity, "command", *args, "--project-path", str(tree)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=120).stdout
        except (subprocess.TimeoutExpired, OSError):
            return ""

    state = ask("editor", "status", "--format", "json")
    play = re.search(r'"playMode"\s*:\s*"(\w+)"', state)
    if not play:
        return "에디터가 상태를 답하지 않음(확인 창이 떠 있는지 볼 것)"
    if play.group(1) != "stopped":
        return "에디터가 플레이 중"
    if re.search(r'"(compiling|domainReloadInProgress)"\s*:\s*true', state):
        return "에디터가 컴파일·가져오기 중"
    return "에디터가 시험 중" if test_running(ask("test", "status")) else ""


def free_slot(root: Path, slot: str) -> str | None:
    """자리를 푼다. 메인 자리는 원래 브랜치로 돌린다. 못 풀면 이유."""
    lock, tree = pool_paths(root, slot)
    home_file = lock.with_suffix(".home")
    if slot == MAIN_SLOT and home_file.exists():
        changed = tracked_changes(tree)
        if changed:
            return f"메인에 바뀐 파일 {changed}개 — 결과를 내 워크트리로 옮긴 뒤 `git -C {tree} checkout -- .` 하고 다시 free"
        home = home_file.read_text(encoding="utf-8").strip()
        blocked = blank_editor_scene(tree)
        if blocked:
            return f"메인을 {home}로 돌리지 않음: {blocked}"
        back = git(tree, "checkout", "-q", home)
        if back.returncode != 0:
            return f"메인을 {home}로 돌리지 못함: {back.stderr.strip()}"
        home_file.unlink()
    who, when = read_lock(lock)
    if when:
        pool_log.record(root, slot, who, pool_log.HOLD, (lease.now() - when).total_seconds())
    drop_lock(lock)
    return None


# ---------- 임대 ----------
def has_lease(slot: str, who: str) -> bool:
    """임대가 끝나면 거둘 수 있는 자리인가. 메인 자리와 묶음은 거두지 않는다."""
    return slot != MAIN_SLOT and who != BATCH_WHO


def unsaved(root: Path, tree: Path) -> list[str]:
    """자리에 남은, 버리면 안 되는 커밋 안 한 파일."""
    config = settings.read(root, settings.source(root))[1].get("batch", {})
    return lease.changes(tree, config.get("generatedIgnore", []))


def reclaim(root: Path, slot: str, by: str) -> bool:
    """임대가 끝나 놀고 있는 자리를 거둔다. 커밋 안 한 것은 먼저 보관한다. 거뒀는지 돌려준다."""
    lock, tree = pool_paths(root, slot)
    if not lock.exists() or not tree.exists():
        return False
    with lease.using(lock) as mine:
        if not mine or not lock.exists():  # 도구가 일하는 중이거나 다른 쪽이 먼저 거뒀다
            return False
        who = read_lock(lock)[0]
        if not who or not has_lease(slot, who):
            return False
        now = lease.read(lock)
        if now is None:
            lease.write(lock, lease.minutes(root), note="옛 도구로 잡아 이제부터 잼")
            return False
        if now.left > 0:
            return False
        problem, kept = editor_busy(tree), []
        if not problem:
            try:
                if files := unsaved(root, tree):
                    kept.append(f"커밋 안 한 변경 {len(files)}개는 {lease.save(root, tree, slot, who, files)}")
                if commit := lease.keep_commit(root, tree, slot):
                    kept.append(f"자리에서 만든 커밋은 분기 {commit}")
            except (OSError, RuntimeError) as error:
                problem = f"변경을 보관하지 못함: {error}"
        if problem:
            # 기다리는 쪽이 볼 때마다 에디터에 다시 묻지 않도록 조금 늘린다
            lease.write(lock, lease.after_test_minutes(root), note=f"만료됐지만 거두지 않음: {problem}")
            if not now.note.startswith("만료됐지만"):
                announce(root, f"⚠ 풀 {slot}: {who}의 임대가 끝났지만 거두지 않음({problem})")
            return False
        notice = f"{slot}: {who}의 임대가 끝나 {lease.now():%m-%d %H:%M}에 {by}가 거둠. " + (", ".join(kept) or "남긴 변경 없음")
        lease.remember_reclaimed(root, who, notice)
        free_slot(root, slot)
    say(f"[풀] {notice}")
    announce(root, f"풀 {notice}")
    return True


def tell_reclaimed(root: Path, who: str) -> None:
    for notice in lease.reclaimed(root, who):
        say(f"[거둬짐] {notice}")


@contextlib.contextmanager
def use_slot(root: Path, slot: str, who: str) -> Iterator[str]:
    """내 자리에서 도구로 일하는 동안 쥔다. 쓸 수 없으면 이유, 쓸 수 있으면 빈 글을 준다."""
    lock = pool_paths(root, slot)[0]
    with lease.using(lock, USE_WAIT_SECONDS) as mine:
        if not mine:
            yield f"{slot}에서 다른 명령이 일하는 중(시험 중이거나, 임대가 끝나 거두는 중). 끝난 뒤 다시"
        elif not lock.exists() or read_lock(lock)[0] != who:
            yield f"{slot}은 이제 {who}의 자리가 아님"
        else:
            yield ""


def my_slots(root: Path, who: str, only: str | None) -> list[str]:
    return [slot for slot in held_slots(root, only) if holder(root, slot) == who]


def holder(root: Path, slot: str) -> str:
    """지금 잡은 이름. 읽는 사이 풀렸으면 빈 글."""
    try:
        return read_lock(pool_paths(root, slot)[0])[0]
    except FileNotFoundError:
        return ""


def release(root: Path, slot: str, who: str) -> str | None:
    """자리를 풀고 알린다. 못 풀면 이유."""
    reason = free_slot(root, slot)
    if reason:
        return reason
    say(f"[풀] {slot}을 풂({who})")
    waiting = [w for w, _ in read_queue(root)]
    announce(root, f"풀 {slot} 빔({who} 끝)" + (f", 다음 차례 {waiting[0]}" if waiting else ""))
    return None


def free_mine(root: Path, who: str, only: str | None) -> int:
    for slot in my_slots(root, who, only)[:1]:
        with use_slot(root, slot, who) as problem:
            reason = problem or release(root, slot, who)
        if reason:
            say(f"[실패] {reason}")
            return 1
        return 0
    say(f"[풀] {who}가 잡은 자리가 없습니다")
    tell_reclaimed(root, who)
    return 0


def keep_mine(root: Path, who: str, only: str | None, minutes: int | None, why: str | None) -> int:
    if not why or not why.strip() or minutes is None or not 1 <= minutes <= lease.MAX_KEEP_MINUTES:
        say(f'[실패] pool keep --minutes <1~{lease.MAX_KEEP_MINUTES}> --why "<무엇을 하는지>"가 필요합니다')
        return 2
    for slot in my_slots(root, who, only)[:1]:
        with use_slot(root, slot, who) as problem:
            if not problem:
                lease.write(pool_paths(root, slot)[0], minutes, " ".join(why.split()))
        if problem:
            say(f"[실패] {problem}")
            return 1
        say(f"[풀] {slot}: {who}의 임대를 지금부터 {minutes}분으로({why}). 먼저 끝나면 바로 pool free")
        return 0
    say(f"[실패] {who}가 잡은 자리가 없습니다(먼저 pool take)")
    tell_reclaimed(root, who)
    return 1


REFRESH = "UnityEditor.AssetDatabase.Refresh(); return 0;"
RESOLVE_AND_REFRESH = "UnityEditor.PackageManager.Client.Resolve(); UnityEditor.AssetDatabase.Refresh(); return 0;"
COMPILE_WAIT_SECONDS = 900
COMPILE_POLL_SECONDS = 3
COMPILE_START_SECONDS = 5  # 새로 고침 뒤 컴파일이 시작될 틈
RESOLVE_START_SECONDS = 10  # 패키지 목록을 다시 읽을 때
TEST_STATUS_POLL_SECONDS = 15
PLAYMODE_NAMES = {"play": "playmode", "playmode": "playmode", "all": "all"}


def refresh_code(resolve: bool) -> str:
    """새로 고침 코드. resolve면 패키지 목록부터 다시 읽는다."""
    return RESOLVE_AND_REFRESH if resolve else REFRESH


def package_fingerprint(tree: Path) -> str:
    """manifest·lock과 임베디드 패키지(Packages/*/package.json) 내용으로 만든 지문."""
    digest = hashlib.sha256()
    packages = tree / "Packages"
    files = [packages / "manifest.json", packages / "packages-lock.json", *sorted(packages.glob("*/package.json"))]
    for file in files:
        if file.exists():
            digest.update(file.relative_to(tree).as_posix().encode("utf-8"))
            digest.update(file.read_bytes())
    return digest.hexdigest()


def packages_changed(tree: Path, stamp: Path) -> bool:
    """지난번 새로 고침 뒤 패키지 구성이 바뀌었는지 보고 지문을 갱신한다.
    2026-12-14: 새 임베디드 패키지가 든 브랜치를 꺼내면 Refresh만으로는 패키지가 등록되지 않아 CS0246이 났다."""
    now = package_fingerprint(tree)
    before = stamp.read_text(encoding="utf-8").strip() if stamp.exists() else ""
    if now == before:
        return False
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(now, encoding="utf-8")
    return True


def no_timer(step: str) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


def refresh_and_compile(unity: str, tree: Path, resolve: bool = False, timer=no_timer) -> str | None:
    """브랜치를 꺼낸 뒤 에디터가 새 파일을 읽고 컴파일을 끝낼 때까지 기다린다. 실패면 이유.
    2026-12-13: 새로 고침 없이 테스트를 보내 옛 코드로 돌아 1,508개 중 393개가 '실패'로 나왔다(메인 자리).
    2026-12-14: 코드를 --code 없이 넘겨 eval이 도움말만 찍고 새로 고침이 안 됐다."""
    with timer("새로 고침"):
        try:
            subprocess.run([unity, "command", "script", "eval", "--code", refresh_code(resolve), "--project-path", str(tree),
                            "--timeout", "600"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=660)
        except (subprocess.TimeoutExpired, OSError):
            return "에디터가 새로 고침에 답하지 않음"
    with timer("컴파일"):
        time.sleep(RESOLVE_START_SECONDS if resolve else COMPILE_START_SECONDS)
        return wait_compiled(unity, tree)


def wait_compiled(unity: str, tree: Path) -> str | None:
    """컴파일이 끝날 때까지 기다린다. 실패면 이유."""
    deadline = time.monotonic() + COMPILE_WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            out = subprocess.run([unity, "command", "console", "status", "--project-path", str(tree)], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=120).stdout
        except (subprocess.TimeoutExpired, OSError):
            out = ""
        if '"compilationFailed":true' in out and '"compiling":false' in out:
            return "컴파일 실패(console get --level error로 오류 확인)"
        if '"compiling":false' in out:
            return None
        time.sleep(COMPILE_POLL_SECONDS)
    return f"{COMPILE_WAIT_SECONDS // 60}분 안에 컴파일이 끝나지 않음"


def playmode_args(test_args: str) -> tuple[list[str], bool]:
    """PlayMode(play·playmode·all)면 이름을 맞추고 --async-tests true를 붙인다. (인자, 비동기인지).
    2026-12-14: PlayMode는 도메인 다시 읽기로 HTTP 요청이 끊겨 동기 실행이 거부됐다."""
    args = shlex.split(test_args)
    playmode = False
    for i, arg in enumerate(args[:-1]):
        if arg == "--mode" and args[i + 1] in PLAYMODE_NAMES:
            args[i + 1] = PLAYMODE_NAMES[args[i + 1]]
            playmode = True
    if playmode and "--async-tests" not in args:
        args += ["--async-tests", "true"]
    return args, playmode


def split_filters(args: list[str]) -> list[list[str]]:
    """`--filter A,B,C`를 필터 하나씩의 인자 묶음으로 나눈다. 에디터 명령은 필터를 하나만 받는다."""
    for i, arg in enumerate(args[:-1]):
        if arg == "--filter":
            names = [name.strip() for name in args[i + 1].split(",") if name.strip()]
            return [[*args[:i + 1], name, *args[i + 2:]] for name in names] or [args]
    return [args]


def test_running(out: str) -> bool:
    state = re.search(r"^status:\s*(\S+)", out, re.MULTILINE)
    return bool(state) and state.group(1).lower() in ("running", "pending", "starting", "queued")


def parse_test_status(out: str) -> dict | None:
    """`unity command test status` 출력에서 끝난 실행의 요약. 아직 돌면 None."""
    if test_running(out):
        return None
    summary = re.search(r"^summary:\s*(\{.*\})\s*$", out, re.MULTILINE)
    if not summary:
        return None
    try:
        return json.loads(summary.group(1))
    except ValueError:
        return None


def wait_test_status(unity: str, tree: Path) -> int:
    """비동기 테스트가 끝날 때까지 받아 통과·실패 수와 실패 이름만 출력한다."""
    deadline = time.monotonic() + TEST_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(TEST_STATUS_POLL_SECONDS)
        try:
            out = subprocess.run([unity, "command", "test", "status", "--project-path", str(tree)], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=120).stdout
        except (subprocess.TimeoutExpired, OSError):
            continue  # 플레이 모드 들어갈 때 에디터가 잠깐 답하지 않는다
        summary = parse_test_status(out)
        if summary is None:
            continue
        failed = summary.get("failed", 0)
        say(f"[테스트] 전체 {summary.get('total', 0)} · 통과 {summary.get('passed', 0)} · 실패 {failed} · 건너뜀 {summary.get('skipped', 0)}")
        for name in re.findall(r'"fullName":"([^"]+)","status":"Failed"', out):
            say(f"  실패: {name}")
        return 1 if failed else 0
    say(f"[실패] {TEST_TIMEOUT_SECONDS // 60}분 안에 테스트가 끝나지 않음(unity command test status로 확인)")
    return 1


def run_pool_test(root: Path, who: str, only: str | None, test_args: str, branch: str | None, keep: bool, rest: bool = False) -> int:
    """잡은 자리에서 시험하고 끝나면 푼다. 시험하는 동안은 임대가 끝나지 않는다."""
    for slot in my_slots(root, who, only)[:1]:
        lock = pool_paths(root, slot)[0]
        with use_slot(root, slot, who) as problem:
            if problem:
                say(f"[실패] {problem}")
                return 1
            if has_lease(slot, who):
                lease.renew(lock, lease.minutes(root))
            code = test_slot(root, slot, who, test_args, branch, rest)
            after_test(root, slot, who, code, keep)
        return code
    say(f"[실패] {who}가 잡은 자리가 없습니다(먼저 pool take. 시험이 끝나면 저절로 풀리니 이어서 쓰려면 pool test --keep)")
    tell_reclaimed(root, who)
    return 1


def after_test(root: Path, slot: str, who: str, code: int, keep: bool) -> None:
    """시험을 마친 자리를 푼다. 옮길 생성물이 있으면 풀지 않고 임대를 짧게 줄인다."""
    lock, tree = pool_paths(root, slot)
    held = lease.read(lock)
    if keep or (held and held.kept):
        if has_lease(slot, who):
            held = lease.renew(lock, lease.minutes(root))
            say(f"[풀] {slot}을 계속 잡음(남은 임대 {held.left:.0f}분). 끝나면 바로 pool free")
        else:
            say(f"[풀] {slot}을 계속 잡음. 끝나면 바로 pool free")
        return
    reason = editor_busy(tree) if code else ""  # 시간이 넘어 돌아온 시험은 에디터에서 아직 돌 수 있다
    if not reason and slot != MAIN_SLOT:
        try:
            files = unsaved(root, tree)
        except RuntimeError as error:
            files, reason = [], f"남은 변경을 확인하지 못함: {error}"
        if files:
            reason = f"커밋 안 한 생성물 {len(files)}개({', '.join(files[:3])}{' …' if len(files) > 3 else ''})"
    reason = reason or release(root, slot, who)
    if not reason:
        return
    short = ""
    if has_lease(slot, who):
        short = f" {lease.write(lock, lease.after_test_minutes(root), note=reason).left:.0f}분 뒤부터 다른 쪽이 거둘 수 있음."
    say(f"[풀] {slot}을 풀지 않음: {reason}.{short} 내 워크트리로 옮기고 바로 pool free --who {who}")


def test_slot(root: Path, slot: str, who: str, test_args: str, branch: str | None = None, rest: bool = False) -> int:
    """빈 씬을 저장 없이 연 뒤 unity test를 돌린다.
    2026-12-13: 빌드가 중간에 실패해 저장 안 된 Untitled 씬이 남으면, 테스트 시작 때 에디터가
    "Scene(s) Have Been Modified" 창을 띄워 멈췄다(사용자가 매번 눌러야 했음). 테스트 직전에 항상 버린다."""
    lock, tree = pool_paths(root, slot)
    taken = lock.with_suffix(".branch")
    branch = branch or (taken.read_text(encoding="utf-8") if taken.exists() else None)
    wrong = head_mismatch(tree, branch) if branch else None
    if wrong:
        say(f"[실패] {wrong}. `pool take --branch {branch}`로 다시 꺼낸 뒤 시험할 것")
        return 1
    if not rest:
        return run_slot(root, slot, who, test_args, None)
    config = read_config(tree, "HEAD")
    # 순수 시험(dotnet)은 에디터 밖에서 돈다: 에디터가 새로 고침·컴파일하는 동안 같이 돌리고 EditMode 직전에 기다린다(2026-12-18)
    with ThreadPoolExecutor(max_workers=1) as side:
        return run_slot(root, slot, who, test_args, (config, side.submit(quick_first, root, tree, who, config)))


def run_slot(root: Path, slot: str, who: str, test_args: str, rest: tuple[dict, Future] | None) -> int:
    lock, tree = pool_paths(root, slot)
    timer = pool_log.Timer(root, slot, who)
    unity = shutil.which("unity")
    if not unity:
        say("[실패] unity 명령을 찾지 못함")
        return 1
    resolve = packages_changed(tree, lock.with_suffix(".packages"))
    if resolve:
        say("[풀] 패키지 구성이 바뀜 — 패키지부터 다시 읽음")
    stale = refresh_and_compile(unity, tree, resolve, timer)
    if stale:
        say(f"[실패] 테스트 전 새로 고침·컴파일: {stale}")
        if "컴파일 실패" in stale:  # 곧 자리를 풀므로 오류를 지금 보여 준다
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run([unity, "command", "console", "get", "--level", "error", "--tail", "20", "--project-path", str(tree)], timeout=120)
        return 1
    # 빈 씬은 새로 고침 뒤에 연다. 새로 고침·씬 빌드가 씬을 다시 더럽히면 테스트 시작 때
    # "Scene(s) Have Been Modified" 창이 떠 에디터가 멈췄다(2026-12-13 메인 자리).
    blocked = blank_editor_scene(tree)
    if blocked:
        say(f"[실패] 테스트 전 빈 씬 열기: {blocked}")
        return 1
    if rest:
        config, pending = rest
        reason = pending.result()
        with timer("시험"):
            return run_rest(root, tree, UnityEditor(unity, root, slot), config, reason)
    # 열린 에디터에 보낸다. `unity test`는 새 에디터를 띄우려다 "이미 열려 있음"으로 실패한다(2026-12-13).
    # 전체 EditMode는 10분을 넘는다: 기본 600초 제한에 걸려 결과를 못 받았다(2026-12-13).
    args, playmode = playmode_args(test_args)
    extra = [] if "--timeout" in args or playmode else ["--timeout", str(TEST_TIMEOUT_SECONDS)]
    if not playmode:
        # 새로 고침은 위에서 한 번만. 묶음마다 이 명령을 다시 부르면 매번 40초쯤 버린다(2026-12-15: 28묶음에 20분 넘음).
        codes = []
        for one in split_filters(args):
            say(f"[테스트] {' '.join(one)}")
            sys.stdout.flush()
            with timer("시험"):
                codes.append(subprocess.run([unity, "command", "test", "run", *one, *extra, "--project-path", str(tree)]).returncode)
        return 1 if any(codes) else 0
    cmd = [unity, "command", "test", "run", *args, *extra, "--project-path", str(tree)]
    with heavy.playing(who):
        started = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if started.returncode != 0:
            say(f"[실패] PlayMode 시작: {(started.stdout + started.stderr).strip()[:300]}")
            return 1
        with timer("시험"):
            return wait_test_status(unity, tree)


def wait_for_slot(args: argparse.Namespace) -> int:
    """자리가 날 때까지 조용히 기다렸다가 잡는다(백그라운드 실행용).

    세션이 몇 분마다 take를 다시 부르면 그때마다 대화 전체를 다시 읽어 토큰이 샌다(2026-12-13).
    이 명령을 백그라운드로 한 번 걸어 두면, 잡히거나 시간이 다 됐을 때만 세션이 깨어난다.
    """
    deadline = time.monotonic() + args.wait_minutes * 60
    take = argparse.Namespace(**{**vars(args), "action": "take"})
    started = time.monotonic()
    told = ""
    while True:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cmd_pool(take)
        text = buffer.getvalue()
        if code == 0 or "[실패]" in text:
            sys.stdout.write(text)
            if code == 0:
                pool_log.record(Path(args.root).resolve(), "", args.who, "기다림", time.monotonic() - started)
            return code
        root = Path(args.root).resolve()
        slots = wanted_slots(root, args)
        warn_long_holds(root)
        reason = why_waiting(root, slots, args.who)
        if time.monotonic() >= deadline:
            kept = "" if slots == [MAIN_SLOT] else " 대기 줄에는 남아 있음."
            say(f"[대기] {args.wait_minutes}분 안에 자리가 나지 않음: {reason}.{kept} 다시 pool wait를 걸 것")
            return 2
        if reason != told:
            say(f"[대기] {reason}")
            told = reason
        time.sleep(args.poll_seconds)


# ---------- 묶음 검증 ----------
BATCH_WHO = "batch"
LOCK_GAP_SECONDS = 60
BAKE_TIMEOUT_SECONDS = 900
BATCH_TESTS = Path(__file__).resolve().parent / "unity" / "BatchTests.cs"
SYNC_TESTS = True


class UnityEditor:
    """켜진 에디터 하나에 묶음 일을 시킨다."""

    def __init__(self, unity: str, root: Path, slot: str) -> None:
        self.unity = unity
        self.lock, self.tree = pool_paths(root, slot)
        self.timer = pool_log.Timer(root, slot, BATCH_WHO)
        self.result = root.joinpath(*POOL_DIR) / f"{slot}.tests.tsv"

    def call(self, *args: str, timeout: float) -> subprocess.CompletedProcess[str]:
        cmd = [self.unity, "command", *args, "--project-path", str(self.tree), "--timeout", str(int(timeout))]
        try:
            return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout + 60)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 1, "", "에디터가 답하지 않음")

    def prepare(self) -> str | None:
        resolve = packages_changed(self.tree, self.lock.with_suffix(".packages"))
        problem = refresh_and_compile(self.unity, self.tree, resolve, self.timer)
        if problem and "컴파일 실패" not in problem:
            raise RuntimeError(problem)  # 에디터 문제는 분기 탓이 아니다
        if problem:
            return problem + "\n" + self.call("console", "get", "--level", "error", "--tail", "20", timeout=60).stdout[-3000:]
        self.blank()
        return None

    def blank(self) -> None:
        stuck = open_blank_scene(self.unity, self.tree)
        if stuck:
            raise RuntimeError(stuck)

    def bake(self, codes: list[str]) -> str | None:
        with self.timer("굽기"):
            for code in codes:
                done = self.call("script", "eval", "--code", code, timeout=BAKE_TIMEOUT_SECONDS)
                if done.returncode != 0:
                    return f"굽기 실패({code}): {(done.stderr or done.stdout).strip()[-1500:]}"
            problem = wait_compiled(self.unity, self.tree)
            if not problem:
                self.blank()
            return problem

    def run_tests(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[batch.TestRow] | None:
        self.result.unlink(missing_ok=True)
        skipped = self.result.with_suffix(".skip.txt")  # 명령 한 줄에 넣기에는 길다
        skipped.write_text("\n".join(skip or {}), encoding="utf-8")
        args = json.dumps([str(self.result), "\n".join(groups or []), SYNC_TESTS, str(skipped)])
        done = self.call("script", "run", "--file", str(BATCH_TESTS), "--entry", "BatchTests.Run", "--args", args, timeout=TEST_TIMEOUT_SECONDS)
        deadline = time.monotonic() + (TEST_TIMEOUT_SECONDS if done.returncode == 0 and not SYNC_TESTS else 5)
        while not self.result.exists() and time.monotonic() < deadline:
            time.sleep(COMPILE_POLL_SECONDS)
        if not self.result.exists():
            say(f"[실패] 시험이 돌지 않음: {(done.stderr or done.stdout).strip()[-500:]}")
            return None
        return parse_rows(self.result.read_text(encoding="utf-8"))

    def run_playmode(self, name: str) -> list[batch.TestRow] | None:
        started = self.call("test", "run", "--mode", "playmode", "--filter", name, "--async-tests", "true", timeout=120)
        if started.returncode != 0:
            return None
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = wait_test_status(self.unity, self.tree)
        text = buffer.getvalue()
        if code == 0 and not re.search(r"통과 [1-9]", text):
            return None
        failed = re.findall(r"^  실패: (.+)$", text, re.MULTILINE)
        return [batch.TestRow(n, "Failed", 0, text.strip()[:500]) for n in failed] or ([batch.TestRow(name, "Passed", 0)] if code == 0 else None)


def parse_rows(text: str) -> list[batch.TestRow]:
    rows = []
    for line in text.splitlines():
        cells = line.split("\t")
        if not line.startswith("#") and len(cells) >= 3:
            rows.append(batch.TestRow(cells[2], cells[0], float(cells[1]), " ".join(cells[3:5]).strip()))
    return rows


def read_config(cwd: Path, commit: str) -> dict:
    """그 커밋의 shine 설정에서 묶음 검증 값."""
    return settings.read(cwd, commit)[1].get("batch", {})


def tree_of(cwd: Path, branch: str) -> Path:
    """그 분기를 꺼내 둔 워크트리(다른 세션의 분기를 대신 올릴 때). 없으면 지금 폴더."""
    path = cwd
    for line in git(cwd, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("worktree "):
            path = Path(line[9:])
        elif line == f"branch refs/heads/{branch}":
            return path
    return cwd


def heavy_limit(root: Path) -> heavy.Limit:
    limit = heavy.Limit(settings.count(root, "heavy", "slots"), settings.count(root, "heavy", "threads"))
    available = heavy.my_threads().bit_count()
    if limit.slots * limit.threads > available:
        raise settings.SettingError(f"무거운 시험 {limit.slots}개 × 스레드 {limit.threads}개가 이 컴퓨터의 스레드 {available}개보다 많음. "
                                    'shine.config.json의 "heavy" 칸에서 slots나 threads를 줄일 것')
    return limit


def cmd_heavy(args: argparse.Namespace) -> int:
    if not args.run:
        say("[실패] 돌릴 명령이 없음: crew.py heavy -- <명령>")
        return 2
    cwd = Path.cwd()
    who = args.who or git(cwd, "branch", "--show-current").stdout.strip() or cwd.name
    root = Path(args.root).resolve() if args.root else shine_files.shared_root(cwd)
    with heavy.seat(who, shlex.join(args.run), lambda: heavy_limit(root), say) as seat:
        return seat.run(args.run, cwd)


def quick_test(root: Path, cwd: Path, sha: str, config: dict, who: str, baked: bool = False) -> str | None:
    """유니티 없이 되는 시험을 먼저 통과해야 올릴 수 있다. 같은 내용이 통과했으면 건너뛴다. 실패면 이유.
    baked = 그 시험이 보지 않는 파일(구운 씬 등)은 바뀌어 있어도 된다."""
    command = config.get("quickTest")
    if not command:
        return None
    content = quick.key(cwd, sha, config)
    key = "quick:" + content
    results = cwd / config["quickResults"] if config.get("quickResults") else None

    def done() -> bool:
        return key in batch.read_passed(root) and (results is None or quick.has(root, content))

    def changed() -> str | None:
        if baked:  # 구운 파일만 커밋됐을 수 있어 HEAD는 보지 않고, 순수 시험이 읽는 파일만 견준다
            return "순수 시험이 읽는 파일이 올릴 커밋과 다름" if quick.changed(cwd, sha, config) else None
        if git(cwd, "rev-parse", "HEAD").stdout.strip() != sha or tracked_changes(cwd):
            return f"{cwd}의 커밋이 올릴 커밋과 다르거나 커밋 안 한 변경이 있음. 그 분기의 워크트리에서 부를 것"
        return None

    if done():
        return None
    if reason := changed():
        return reason
    with heavy.seat(who, command, lambda: heavy_limit(root), say) as seat, tempfile.TemporaryFile() as out:
        if seat.waited:
            pool_log.record(root, "", who, pool_log.HEAVY_WAIT, seat.waited)
            # 기다리는 사이 같은 내용이 통과했거나 폴더가 바뀌었을 수 있다
            if done():
                return None
            if reason := changed():
                return reason
        say(f"[묶음] 유니티 없는 시험 먼저: {command}")
        if results:
            results.unlink(missing_ok=True)  # 이번 실행이 쓴 것만 믿는다
        with pool_log.Timer(root, "", who)("유니티 없는 시험"):
            code = seat.run(shlex.split(command), cwd, out, PURE_TIMEOUT_SECONDS)
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace")
    if code != 0:
        return "유니티 없는 시험 실패:\n" + text.strip()[-3000:]
    methods = quick.read(results) if results else None
    if methods:
        quick.keep(root, content, methods)
    batch.remember_passed(root, key, 0)
    return None


def cmd_pure_test(args: argparse.Namespace) -> int:
    """지금 커밋으로 순수 시험을 돌리고 기록한다. 에디터·풀 자리를 쓰지 않는다."""
    cwd = Path.cwd()
    root = Path(args.root).resolve() if args.root else shine_files.shared_root(cwd)
    sha = git(cwd, "rev-parse", "HEAD").stdout.strip()
    config = read_config(cwd, sha)
    if not config.get("quickTest"):
        say('[실패] shine.config.json의 "batch"에 "quickTest"(유니티 없는 시험 명령)가 없음')
        return 2
    who = args.who or git(cwd, "branch", "--show-current").stdout.strip() or cwd.name
    reason = quick_test(root, cwd, sha, config, who)
    if reason:
        say(f"[실패] {reason}")
        return 1
    listed = quick.covered(root, cwd, sha, config) or {}
    say(f"[순수] {sha[:8]} 통과 · 에디터에서 뺄 시험 {sum(listed.values())}개(메서드 {len(listed)}). "
        "같은 내용의 pool submit·pool test --rest는 이것을 다시 돌리지 않고 에디터에서 뺀다")
    return 0


def quick_first(root: Path, tree: Path, who: str, config: dict) -> str | None:
    """자리에 꺼낸 내용으로 유니티 없는 시험을 먼저 돌린다. 실패면 이유."""
    reason = quick_test(root, tree, git(tree, "rev-parse", "HEAD").stdout.strip(), config, who, baked=True)
    if reason:
        say(f"[테스트] {reason}\n[테스트] 에디터가 전부 돌림")
    return reason


def run_rest(root: Path, tree: Path, editor: UnityEditor, config: dict, reason: str | None) -> int:
    """유니티 없는 시험이 통과한 것만 빼고 EditMode를 돌린다. 목록을 믿을 수 없으면 전부."""
    skip = None if reason else quick.covered(root, tree, "HEAD", config)
    rows = editor.run_tests(None, skip)
    if not rows:
        say("[실패] 시험이 돌지 않음")
        return 1
    left = sum((skip or {}).values())
    failed = [row for row in rows if row.status == "Failed"]
    say(f"[테스트] 에디터 {len(rows)} + 뺀 것 {left} = {len(rows) + left} · 실패 {len(failed)}" + ("" if skip else " (뺄 목록이 없어 전부 돌림)"))
    for row in failed:
        say(f"  실패: {row.name} — {row.message[:400]}")
    if failed or reason:
        return 1
    remember_full(root, tree, config, len(rows) + left)
    return 0


def remember_full(root: Path, tree: Path, config: dict, total: int) -> None:
    """에디터가 본 파일이 커밋과 같을 때만 그 커밋의 전체 통과로 남긴다(main push 훅이 이 기록을 본다)."""
    dirty = quick.changed(tree, "HEAD", {**config, "quickPaths": config.get("testedPaths", [])})
    if dirty:
        say(f"[테스트] 커밋 안 한 변경 {len(dirty)}개({', '.join(dirty[:3])})가 있어 전체 통과로 남기지 않음")
        return
    batch.remember_full(root, tree, "HEAD", config, total)


def why_not_together(root: Path) -> str:
    """묶음이 이미 돌 때 하나 더 시작하지 않을 이유. 도는 묶음이 없거나 메모리가 넉넉하면 빈 글."""
    if not batch.running(root):
        return ""
    try:
        need = settings.count(root, "editors", "minFreeMemoryGb")
    except settings.SettingError as error:
        return str(error)
    free = memory.free_gb()
    if free is None:
        return "이 운영체제에서는 남은 메모리를 알 수 없음"
    return f"남은 메모리 {free:.1f}GB < 설정 {need}GB" if free < need else ""


def open_batch(root: Path, args: argparse.Namespace, base: str) -> str:
    """올라온 것(내 것이든 남의 것이든)을 돌릴 자리를 잡는다. 못 잡으면 빈 글. 진행자 잠금을 쥐고 부른다.
    올린 쪽의 기다림이 꺼져도 살아 있는 아무 기다림이 대신 돌려, 빈 자리가 놀지 않게 한다."""
    batch.recover(root)
    for slot in held_slots(root):
        if read_lock(pool_paths(root, slot)[0])[0] == BATCH_WHO and not batch.alive(root, slot):
            say(f"[묶음] {slot}: 돌리던 프로그램이 죽어 자리를 돌려받음")
            free_slot(root, slot)
    if not batch.ready(root):
        return ""
    if why_not_together(root):
        leave_queue(root, BATCH_WHO)  # 줄 앞에 선 채 쉬면 빈 자리를 아무도 못 잡는다
        return ""
    pool_health.fetch(root, FETCH_TIMEOUT_SECONDS)  # 진행자 잠금을 쥔 채 끝없이 기다리지 않게
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        slot = take_pool(root, argparse.Namespace(**{**vars(args), "who": BATCH_WHO, "branch": base, "first": False}))[1]
    if "[실패]" in buffer.getvalue():
        say(buffer.getvalue().strip())
    return slot


def lead_batch(root: Path, args: argparse.Namespace, base: str, config: dict) -> bool:
    """빈 자리가 있으면 그때까지 올라온 것을 한 묶음으로 돌린다. 돌렸는지 돌려준다(못 돌렸으면 부른 쪽이 다시 부름)."""
    with contextlib.ExitStack() as held:
        with batch.hold(batch.leader_lock(root)) as leading:
            slot = open_batch(root, args, base) if leading else ""
            if not slot:
                return False
            # 앞 묶음은 자리를 푼 뒤에 이 잠금을 놓는다. 그 틈만 기다린다.
            if not held.enter_context(batch.hold(batch.run_lock(root, slot), wait=LOCK_GAP_SECONDS)):
                raise RuntimeError(f"{slot}을 잡았는데 앞 묶음이 아직 돌고 있음")
            subs, results = batch.collect(root, slot), {}
        try:
            say(f"[묶음] {slot}에서 {len(subs)}개 시작: {', '.join(s.who for s in subs)}")
            sys.stdout.flush()
            editor = UnityEditor(shutil.which("unity") or "unity", root, slot)
            pure = functools.partial(quick_test, root, editor.tree, config=config, who=BATCH_WHO, baked=True)
            results = batch.run_batch(root, editor.tree, base, subs, editor, config, editor.timer, say, pure)
        except Exception as error:  # 한 묶음이 깨져도 자리와 올린 세션을 붙잡아 두지 않는다
            say(f"[실패] 묶음이 멈춤: {error}")
            results = {s.who: batch.Outcome("오류", f"묶음이 멈춤: {error}") for s in subs}
        finally:
            for sub in subs:
                batch.finish(root, slot, sub, results.get(sub.who) or batch.Outcome("오류", "결과가 없음"))
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_pool(argparse.Namespace(**{**vars(args), "action": "free", "who": BATCH_WHO, "slots": slot}))
    announce(root, "묶음 검증 끝: " + ", ".join(f"{who} {outcome.status}" for who, outcome in results.items()))
    return True


def submit_precheck(root: Path, args: argparse.Namespace, cwd: Path, branch: str, sha: str, config: dict) -> str | None:
    """시험을 올리기 전 점검(precheck.py). 걸리면 한 줄 이유, 경고만이면 출력하고 None."""
    base = f"origin/{settings.integrate(root, config['integrate'])}"
    if not git(cwd, "rev-parse", "-q", "--verify", f"{base}^{{commit}}").stdout.strip():
        return None
    reason = precheck.bake_reason(cwd, base, sha, args.bake) or precheck.xlsx_reason(cwd, base, sha)
    if reason:
        return reason
    with heavy.locked(heavy.folder() / "state"):
        tickets = [info for _, info in heavy.live(heavy.QUEUE)]
    warning = precheck.busy_warning([branch, args.who], tickets)
    if warning:
        say(warning)
    return None


def cmd_submit(root: Path, args: argparse.Namespace) -> int:
    """분기를 묶음에 올리고 결과를 기다린다(백그라운드로 한 번만 부른다)."""
    cwd = Path.cwd()
    branch = args.branch or git(cwd, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    sha = git(cwd, "rev-parse", "-q", "--verify", f"{branch}^{{commit}}").stdout.strip()
    if not sha:
        say(f"[실패] 분기를 찾지 못함: {branch}")
        return 1
    config = read_config(cwd, sha) or read_config(cwd, "HEAD")
    cwd = tree_of(cwd, branch)
    if not config.get("integrate"):
        say('[실패] shine.config.json에 "batch": {"integrate": "<통합 분기>"}가 없음(이 분기에 최신 통합 분기를 합칠 것)')
        return 1
    done = batch.take_result(root, args.who, sha)
    if done is None:
        wanted_slots(root, args)  # 설정이 잘못됐으면 시험을 돌리기 전에 멈춘다
        problem = submit_precheck(root, args, cwd, branch, sha, config)
        if problem:
            say(f"[막음] {problem}")
            return 1
        reason = quick_test(root, cwd, sha, config, args.who)
        if reason:
            say(f"[실패] {reason}")
            return 1
        batch.put(root, batch.Submission(args.who, branch, sha, split_names(args.filter), split_names(args.playmode), args.bake))
        say(f"[묶음] {args.who} 올림: {branch} {sha[:8]}")
        sys.stdout.flush()
        if args.no_wait:
            return 0
        # 올린 분기의 설정은 옛 통합 분기 이름일 수 있다: 지금 있는 통합 분기로 고른다(settings.integrate)
        base = f"origin/{settings.integrate(root, config['integrate'])}"
        # 묶음은 통합 분기 위에서 돈다: 시험 직전 코드(beforeTests)·생성물 규칙은 올린 분기가 아니라 통합 분기의 설정을 쓴다.
        # (올린 분기가 옛 설정이면 beforeTests가 안 돌아 낡은 UiTheme 자산으로 시험이 깨졌다 2026-12-19)
        try:
            done = wait_result(root, args, sha, base, read_config(cwd, base) or config)
        except pool_health.Stalled as stalled:
            say(f"[멈춤] {stalled} 올려 둔 것은 그대로이니 메인에 바로 알리고, 풀리면 같은 명령을 다시 부를 것")
            return 3
    if done is None:
        say(f"[대기] {args.wait_minutes:.0f}분 안에 끝나지 않음. 올려 둔 것은 그대로이니 같은 명령을 다시 부를 것")
        return 2
    say(batch.describe(done))
    say(run_shine(root, "board", "sync"))
    return 0 if done.status == "통과" else 1


def busy_minutes(root: Path) -> dict[str, float]:
    """묶음이 도는 자리마다 몇 분째인지."""
    return {slot: age_minutes(read_lock(pool_paths(root, slot)[0])[1]) or 0 for slot in batch.running(root)}


def wait_result(root: Path, args: argparse.Namespace, sha: str, base: str, config: dict) -> batch.Outcome | None:
    """결과를 기다린다. 내 것이 아직 안 돌고 빈 자리가 있으면 내가 묶음을 돌린다."""
    deadline = time.monotonic() + args.wait_minutes * 60
    watch = pool_health.StallWatch()
    while time.monotonic() < deadline:
        done = batch.take_result(root, args.who, sha)
        if done:
            return done
        if lead_batch(root, args, base, config):
            watch.reset()
        else:
            idle = [] if batch.running(root) else [s for s in settings.pool_slots(root) if not pool_paths(root, s)[0].exists()]
            stalled = watch.check(idle, time.monotonic()) or pool_health.too_long(busy_minutes(root))
            if stalled:
                announce(root, f"⚠⚠ {args.who}: {stalled}")
                raise pool_health.Stalled(stalled)
            warn_long_holds(root)
            time.sleep(args.poll_seconds)
    return None


def wanted_slots(root: Path, args: argparse.Namespace) -> list[str]:
    """새로 잡을 수 있는 자리(앞에서부터). --slots로 직접 줘도 설정에서 빠진 자리는 잡지 않는다."""
    given = split_names(args.slots)
    if given == [MAIN_SLOT]:
        return given
    configured = settings.pool_slots(root)
    outside = [s for s in given if s != MAIN_SLOT and s not in configured]
    if outside:
        raise settings.SettingError(f"{', '.join(outside)}은 설정 밖의 자리라 새로 잡지 않음. 지금 자리: {', '.join(configured)}(설정 editors.pool)")
    return given or configured


def why_waiting(root: Path, slots: list[str], who: str) -> str:
    """지금 못 잡는 이유(자리마다 하나). 자리는 비었는데 앞사람이 있으면 앞사람."""
    reasons = []
    for slot in slots:
        lock, tree = pool_paths(root, slot)
        if not tree.exists():
            reasons.append(f"{slot} 아직 안 만듦")
        elif lock.exists():
            reasons.append(f"{slot} 사용 중({read_lock(lock)[0]})")
        elif slot == MAIN_SLOT and (changed := tracked_changes(tree)):
            reasons.append(f"main에 커밋 안 한 파일 {changed}개가 있음(커밋하거나 되돌리면 잡음)")
    waiting = [w for w, _ in read_queue(root)]
    if slots != [MAIN_SLOT] and waiting and waiting[0] != who:
        reasons.append(f"앞 차례 {waiting[0]}")
    return ", ".join(reasons)


def slot_used(root: Path, slot: str) -> bool:
    """지금 도구가 그 자리에서 일하는 중인가."""
    with lease.using(pool_paths(root, slot)[0]) as free:
        return not free


def lease_state(root: Path, slot: str, who: str, age: float | None) -> str:
    """잡힌 자리의 임대 설명."""
    if who == BATCH_WHO:
        return ""
    now = lease.read(pool_paths(root, slot)[0])
    why = f" · 이유: {now.why}" if now and now.why else ""
    if slot_used(root, slot):
        return f" · 도구가 일하는 중(만료 안 됨){why}"
    if slot == MAIN_SLOT or now is None:
        late = age is not None and age >= lease.minutes(root) and not (now and now.kept)
        return (why + ("" if slot == MAIN_SLOT else " · 옛 도구로 잡음(누가 자리를 찾으면 그때부터 임대를 잼)")
                + (f" ⚠ {lease.minutes(root)}분 넘음 — {who}에게 확인, 안 쓰면 free" if late else ""))
    note = f" · {now.note}" if now.note else ""
    if now.left > 0:
        return f" · 남은 임대 {now.left:.0f}분{why}{note}"
    return f" ⚠ 임대 만료 {-now.left:.0f}분 지남(놀고 있음) — 자리가 필요하면 take·wait·submit이 거둠{why}{note}"


def idle_slots(root: Path, slots: list[str]) -> list[str]:
    """비었거나 임대가 끝나 놀고 있는 풀 자리."""
    idle = []
    for slot in slots:
        lock, tree = pool_paths(root, slot)
        if not tree.exists():
            continue
        who = holder(root, slot)
        now = lease.read(lock)
        if not who:
            idle.append(f"{slot}(비어 있음)")
        elif has_lease(slot, who) and now and now.left <= 0 and not slot_used(root, slot):
            idle.append(f"{slot}({who}의 임대 만료)")
    return idle


def slot_state(root: Path, slot: str) -> str:
    lock, tree = pool_paths(root, slot)
    waiting = [w for w, _ in read_queue(root)]
    if lock.exists():
        who, when = read_lock(lock)
        age = age_minutes(when)
        state = f"{who} 사용 중" + (f" ({age:.0f}분째)" if age is not None else "")
        state += lease_state(root, slot, who, age)
        if who in waiting:
            state += " ⚠ 자리를 잡은 채 줄에도 서 있음(잊은 자리)"
        return state
    if not tree.exists():
        return "아직 안 만듦(잡을 수 없음)"
    if slot != MAIN_SLOT:
        return "비어 있음"
    if tracked_changes(tree):
        return "메인 작업 중(바뀐 파일 있음)"
    return ("비어 있음 ⚠ 놀고 있음 — 메인 세션이 통합 분기 검증에 쓸 것(--who main --slots main)"
            + (", 대기 줄이 있으니 지금" if waiting else ""))


def show_pool(root: Path, args: argparse.Namespace) -> int:
    slots = [s for s in wanted_slots(root, args) if s != MAIN_SLOT]
    leftovers = [] if args.slots else leftover_slots(root, slots)
    for slot in (*slots, *leftovers, MAIN_SLOT):
        tree = pool_paths(root, slot)[1]
        head = git(tree, "log", "-1", "--format=%h %s").stdout.strip() if tree.exists() else "pool setup으로 만들 것"
        outside = "설정 밖, 남은 자리 — " if slot in leftovers else ""
        say(f"[풀] {slot}: {outside}{slot_state(root, slot)} | {head}")
    say("[대기 줄] " + (" → ".join(w for w, _ in read_queue(root)) or "없음"))
    if now := batch.running(root):
        say("[묶음 도는 중] " + ", ".join(f"{slot}({', '.join(names)})" for slot, names in now.items()))
    names = [path.stem for path in batch.batch_dir(root, "inbox").glob("*.json")]
    idle = idle_slots(root, slots)
    if idle and (names or read_queue(root)):
        wanting = list(dict.fromkeys([w for w, _ in read_queue(root) if w != BATCH_WHO] + names))
        say(f"⚠⚠ [자리가 놀고 있음] {', '.join(idle)} ← 기다림: {', '.join(wanting) or BATCH_WHO}. 기다리는 쪽의 pool wait·submit이 살아 있는지 볼 것")
    if names:
        reason = why_not_together(root)
        say(f"[다음 묶음] {', '.join(names)}" + (f" | 동시에 시작하지 않음: {reason}" if reason else ""))
    say(heavy.describe())
    return 0


def setup_pool(root: Path) -> int:
    """모자란 자리의 워크트리만 만든다. 있는 자리는 건드리지 않고, 에디터 켜기와 남은 자리 지우기는 안내만 한다."""
    slots = settings.pool_slots(root)
    code = 0
    for slot in slots:
        tree = pool_paths(root, slot)[1]
        if tree.exists():
            say(f"[풀] {slot}: 이미 있음({tree})")
            continue
        made = git(root, "worktree", "add", "-q", "--detach", str(tree), settings.source(root))
        if made.returncode != 0:
            say(f"[실패] {slot}: {made.stderr.strip()}")
            code = 1
            continue
        say(f"[풀] {slot}: 만듦({tree})")
        say(f"  첫 가져오기를 줄이려면 닫혀 있는 워크트리의 Library를 복사한 뒤 켠다: unity open \"{tree}\"")
    for slot in leftover_slots(root, slots):
        tree = pool_paths(root, slot)[1]
        say(f"[풀] {slot}: 설정 밖, 남은 자리. 쓰는 사람이 풀면 에디터를 닫고(unity close) 지운다: git worktree remove \"{tree}\"")
    return code


def cmd_pool(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if getattr(args, "wait_minutes", 0) is None:
        args.wait_minutes = 240 if args.action == "submit" else 60
    if args.action == "show":
        return show_pool(root, args)
    if args.action == "setup":
        return setup_pool(root)
    if args.action == "stats":
        say(pool_log.stats(root, args.day or f"{datetime.now():%Y-%m-%d}"))
        return 0
    if not args.who:
        say("[실패] --who(세션 이름)가 필요합니다")
        return 2
    if args.action == "leave":
        leave_queue(root, args.who)
        say(f"[대기 줄] {args.who} 빠짐")
        return 0
    if args.action == "test":
        if args.rest and args.test_args:
            say("[실패] --rest는 전체 EditMode용이라 --test-args와 같이 쓰지 않음")
            return 2
        return run_pool_test(root, args.who, args.slots, args.test_args or "", args.branch, args.keep, args.rest)
    if args.action == "keep":
        return keep_mine(root, args.who, args.slots, args.minutes, args.why)
    if args.action == "submit":
        return cmd_submit(root, args)
    if args.action == "wait":
        return wait_for_slot(args)
    if args.action == "free":
        return free_mine(root, args.who, args.slots)
    return take_pool(root, args)[0]


def take_pool(root: Path, args: argparse.Namespace) -> tuple[int, str]:
    """자리를 잡는다. (종료 코드, 잡은 자리)"""
    # 이미 잡은 자리가 있으면 줄에 서지 않고 그 자리를 쓴다(잊고 줄 서면 자리가 논다, 2026-12-12 main).
    # 묶음은 여럿이 같은 이름으로 동시에 돌므로 늘 새 자리를 잡는다.
    given = split_names(args.slots)
    for slot in my_slots(root, args.who, None) if args.who != BATCH_WHO else []:
        lock, tree = pool_paths(root, slot)
        if slot not in given if given else slot == MAIN_SLOT:
            continue
        with use_slot(root, slot, args.who) as problem:
            if problem:
                say(f"[대기] {problem}")
                return 1, ""
            leave_queue(root, args.who)
            if args.branch:
                blocked = blank_editor_scene(tree)
                if blocked:
                    say(f"[실패] {args.branch}를 꺼내지 않음: {blocked}")
                    return 1, ""
                wrong = check_out(tree, args.branch)
                if wrong:
                    say(f"[실패] {wrong}")
                    return 1, ""
                lock.with_suffix(".branch").write_text(args.branch, encoding="utf-8")
            if has_lease(slot, args.who):
                lease.renew(lock, lease.minutes(root))
            say(f"[풀] {args.who}는 이미 {slot}을 잡고 있습니다. 거기서 테스트: {tree} (끝나면 crew.py pool free --who {args.who})")
            return 0, slot
    slots = wanted_slots(root, args)
    # take: 줄 앞사람이 먼저
    # 대기 줄은 공용 자리를 기다리는 줄. 메인 자리만 기다리는 이름이 줄에 있으면 빈 풀 자리를 아무도 못 잡는다.
    main_only = slots == [MAIN_SLOT]
    if main_only:
        leave_queue(root, args.who)
    elif args.first:
        join_queue(root, args.who, first=True)
    waiting = [w for w, _ in read_queue(root)]
    if waiting and waiting[0] != args.who and not main_only:
        place = join_queue(root, args.who)
        say(f"[대기] 앞에 {waiting[0]}가 있습니다. {args.who}는 {place}번째. 코드·문서를 쓰다가 몇 분 뒤 다시 take")
        return 1, ""
    # 빈 자리부터. 하나도 없을 때만 임대가 끝난 자리를 거둬 잡는다.
    # 한 자리에서 분기를 못 꺼내도 다음 자리를 써 본다(깨진 자리 하나가 모두를 세우지 않게, 2026-12-21).
    broken: dict[str, str] = {}
    for slot, idle in itertools.chain(((s, False) for s in slots), ((s, True) for s in slots)):
        if slot in broken or (idle and not reclaim(root, slot, args.who)):
            continue
        reason = take_slot(root, slot, args.who, args.branch)
        if reason == "":
            continue
        if reason:
            say(f"[실패] {slot}: {reason}")
            broken[slot] = reason
            continue
        leave_queue(root, args.who)
        _, tree = pool_paths(root, slot)
        tell_reclaimed(root, args.who)
        lease.forget_reclaimed(root, args.who)
        say(f"[풀] {args.who}가 {slot}을 잡음")
        if has_lease(slot, args.who):
            say(f"임대 {lease.minutes(root)}분. 도구로 쓰면 다시 늘고, pool test가 끝나면 저절로 풀림. 도구 밖에서 더 쓰려면 pool keep --minutes N --why \"이유\"")
        say("시험만 할 거면 자리를 풀고 pool submit(묶음 검증). 직접 잡는 것은 캡처·플레이 확인·측정만")
        say(f"테스트는 열린 에디터에 보낸다(unity test 일괄 실행은 열린 에디터와 충돌): {tree} (끝나면 crew.py pool free --who {args.who})")
        announce(root, f"풀 {slot}: {args.who} 사용 시작" + (f"({args.branch})" if args.branch else ""))
        return 0, slot
    if broken:
        return 1, ""
    reason = why_waiting(root, slots, args.who)
    if main_only:
        say(f"[대기] {reason}. 메인 자리는 줄이 없으니 pool wait로 기다릴 것")
        return 1, ""
    place = join_queue(root, args.who)
    say(f"[대기] 빈 자리가 없습니다({reason}). {args.who}는 대기 줄 {place}번째. 에디터를 새로 켜지 말고 코드·문서를 쓰다가 몇 분 뒤 다시 take")
    return 1, ""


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
    for line in branch_report(root, len(list_worktrees(root)), args.base):
        say(line)
    for line in tidy_signals(root, args.ref or settings.source(root)):
        say(line)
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
    pool.add_argument("action", choices=["submit", "setup", "stats", "take", "free", "show", "leave", "test", "keep", "wait"])
    pool.add_argument("--wait-minutes", type=float, help="wait·submit: 이 시간 안에 안 되면 끝냄(기본 wait 60분, submit 240분)")
    pool.add_argument("--poll-seconds", type=float, default=30, help="wait: 다시 볼 간격(사람·AI 턴이 아니라 이 스크립트가 봄)")
    pool.add_argument("--test-args", help='test에서 unity test에 넘길 인자, 예: "--mode editor --filter UiFinish,ShopRules"(쉼표로 여러 개, 새로 고침은 한 번)')
    pool.add_argument("--keep", action="store_true", help="test: 끝나도 자리를 풀지 않음(생성물을 옮기거나 이어서 시험할 때)")
    pool.add_argument("--rest", action="store_true", help="test: 유니티 없는 시험(quickTest)을 먼저 돌리고, 통과한 것을 뺀 나머지 EditMode만 에디터에서 돌림. 실패했거나 목록이 없으면 전부")
    pool.add_argument("--minutes", type=int, help="keep: 지금부터 몇 분 더 쓸지")
    pool.add_argument("--why", help="keep: 무엇을 하는지(pool show에 보임)")
    pool.add_argument("--root", required=True)
    pool.add_argument("--slots", help="앞에서부터 잡음(기본 설정 editors.pool만큼). 저장소 폴더(main)는 패널 원본이라 기본에서 뺌(2026-12-13), 메인 세션만 --slots main으로 씀")
    pool.add_argument("--who")
    pool.add_argument("--first", action="store_true", help="대기 줄 맨 앞에 선다(사용자 확인 같은 급한 일, 메인 세션만)")
    pool.add_argument("--filter", default="", help="submit: 내 분기가 책임지는 시험 이름(쉼표로 여러 개). 실패가 누구 것인지 가리는 데 쓴다. 전체 EditMode는 늘 돈다")
    pool.add_argument("--playmode", default="", help="submit: 같이 돌릴 PlayMode 시험 이름(쉼표로 여러 개)")
    pool.add_argument("--bake", action="store_true", help="submit: 씬·프리팹을 다시 구워야 하는 변경")
    pool.add_argument("--no-wait", action="store_true", help="submit: 올려만 두고 끝냄(결과는 같은 명령을 다시 부르면 받음)")
    pool.add_argument("--day", help="stats: 날짜(기본 오늘)")
    pool.add_argument("--branch", help="submit·take·test: 분기(submit은 기본 현재 분기). 그 자리 워크트리에 꺼낼 브랜치·커밋(커밋된 것만 테스트됨)")
    pool.set_defaults(func=cmd_pool)

    heavy_run = sub.add_parser("heavy", usage="crew.py heavy [--who 이름] [--root 저장소] -- <명령>")
    heavy_run.add_argument("--root", help="개수를 읽을 프로젝트(기본 지금 폴더의 저장소). 설정이 없는 저장소에서 부를 때 준다")
    heavy_run.add_argument("--who", help="줄에 보일 이름(기본 현재 분기)")
    heavy_run.set_defaults(func=cmd_heavy)

    pure = sub.add_parser("pure-test", help="유니티 없는 순수 시험을 지금 커밋으로 돌리고 기록(에디터 자리 안 씀)")
    pure.add_argument("--root", help="기록을 둘 저장소(기본 지금 폴더의 저장소 본체)")
    pure.add_argument("--who", help="무거운 시험 줄에 보일 이름(기본 현재 분기)")
    pure.set_defaults(func=cmd_pure_test)

    tidy = sub.add_parser("tidy")
    tidy.add_argument("--root", required=True)
    tidy.add_argument("--base", default="origin/main")
    tidy.add_argument("--editor", action="append", help="열린 에디터 경로(테스트용, 주면 프로세스를 읽지 않음)")
    tidy.add_argument("--ref", help="정리 신호의 설정·문서를 읽을 커밋(기본 통합 분기, 없으면 HEAD)")
    tidy.set_defaults(func=cmd_tidy)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    command: list[str] = []
    if argv[:1] == ["heavy"] and "--" in argv:  # -- 뒤는 남의 명령이라 해석하지 않고 그대로 둔다
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1:]
    args = build_parser().parse_args(argv)
    args.run = command
    if args.command == "worktree" and args.action == "rename" and not args.role:
        say("[실패] rename에는 역할 이름이 필요합니다")
        return 2
    try:
        return args.func(args)
    except settings.SettingError as problem:
        say(f"[실패] {problem}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
