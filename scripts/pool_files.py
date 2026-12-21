"""에디터 풀이 저장소 본체의 .git/editor-pool 아래에 두는 파일: 자리 잠금의 자리와 대기 줄."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import lock_file

MAIN_SLOT = "main"
BATCH_WHO = "batch"
QUEUE_STALE_MINUTES = 10


def folder(root: Path, *parts: str) -> Path:
    return root.joinpath(".git", "editor-pool", *parts)


def file_of(who: str) -> str:
    """세션 이름으로 만든 파일 이름."""
    return re.sub(r"[^\w.-]", "_", who) + ".json"


def pool_paths(root: Path, slot: str) -> tuple[Path, Path]:
    """자리의 잠금 파일과 워크트리."""
    lock = folder(root, f"{slot}.lock")
    tree = root if slot == MAIN_SLOT else root / ".claude" / "worktrees" / slot
    return lock, tree


def held_slots(root: Path, only: str | None = None) -> list[str]:
    """지금 잡혀 있는 자리(메인은 맨 뒤). 개수를 줄여 설정에서 빠진 자리도 쓰던 사람은 여기서 찾아 풀 수 있다. only = --slots."""
    found = sorted((lock.stem for lock in folder(root).glob("*.lock")), key=lambda slot: (slot == MAIN_SLOT, slot))
    return [slot for slot in found if not only or slot in (*split_names(only), MAIN_SLOT)]


def split_names(text: str | None) -> list[str]:
    return [name.strip() for name in (text or "").split(",") if name.strip()]


def queue_path(root: Path) -> Path:
    return folder(root, "queue.txt")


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
        age = lock_file.age_minutes(when)
        if age is not None and age >= QUEUE_STALE_MINUTES:
            continue
        entries.append((who, when))
    return entries


def write_queue(root: Path, entries: list[tuple[str, datetime | None]]) -> None:
    path = queue_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{who} {(when or lock_file.now()).isoformat(timespec='seconds')}" for who, when in entries]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def join_queue(root: Path, who: str, first: bool = False) -> int:
    """줄에 서거나(이미 있으면 시간만 새로) 몇 번째인지 돌려준다(1부터). first = 맨 앞(사용자 확인처럼 급한 일, 메인만)."""
    entries = [(w, t) for w, t in read_queue(root) if w != who]
    old = [w for w, _ in read_queue(root)]
    now = lock_file.now()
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
