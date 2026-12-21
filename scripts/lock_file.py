"""주인 이름과 잡은 시각이 한 줄로 적힌 잠금 파일(crew.py lock, 에디터 풀의 자리 잠금)."""

from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path

from tell import say

STALE_MINUTES = 30


def now() -> datetime:
    return datetime.now()


def read(path: Path) -> tuple[str, datetime | None]:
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


def take(path: Path, who: str) -> str:
    """잠금을 만들고 적은 시각을 돌려준다. 이미 있으면 FileExistsError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = now().isoformat(timespec="seconds")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "w", encoding="utf-8") as handle:
        handle.write(f"{who} {stamp}")
    return stamp


def age_minutes(when: datetime | None) -> float | None:
    if when is None:
        return None
    return (now() - when).total_seconds() / 60


def cmd_lock(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if args.action == "show":
        if not path.exists():
            say("[잠금] 비어 있음")
            return 0
        who, when = read(path)
        age = age_minutes(when)
        say(f"[잠금] {who} 사용 중" + (f" ({age:.0f}분째)" if age is not None else ""))
        return 0

    if not args.who:
        say("[실패] --who(세션 이름)가 필요합니다")
        return 2

    if args.action == "take":
        try:
            stamp = take(path, args.who)
        except FileExistsError:
            who, when = read(path)
            age = age_minutes(when)
            if age is not None and age >= args.stale_min:
                say(f"[오래됨] {who}가 {age:.0f}분째 잡고 있습니다. 빼앗지 말고 {who} 세션에 물어보세요.")
                return 3
            say(f"[사용 중] {who}가 쓰는 중입니다. 기다렸다가 다시 시도하세요.")
            return 1
        say(f"[잠금] {args.who}가 잡음 ({stamp})")
        return 0

    # free
    if not path.exists():
        say("[잠금] 이미 비어 있음")
        return 0
    who, _ = read(path)
    if who != args.who:
        say(f"[실패] 주인은 {who}입니다. 남의 잠금은 풀지 않습니다.")
        return 1
    path.unlink()
    say(f"[잠금] {args.who}가 풂")
    return 0
