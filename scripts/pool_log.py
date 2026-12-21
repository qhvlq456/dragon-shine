"""에디터 풀에서 걸린 시간을 단계별로 남기고 하루 합을 보여 준다(crew.py pool stats)."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

import pool_files

HOLD = "자리"  # 잡은 때부터 풀 때까지. 나머지 단계는 이 안에서 일어난다.
HEAVY_WAIT = "무거운 시험 차례 기다림"
OUTSIDE = ("기다림", HEAVY_WAIT, "유니티 없는 시험")  # 자리를 잡지 않은 채 쓴 시간


def log_path(root: Path) -> Path:
    return pool_files.folder(root, "timing.jsonl")


def record(root: Path, slot: str, who: str, step: str, seconds: float, at: datetime | None = None) -> None:
    """한 줄 남긴다. 기록을 못 써도 하던 일은 막지 않는다."""
    path = log_path(root)
    row = {"at": (at or datetime.now()).isoformat(timespec="seconds"), "slot": slot, "who": who, "step": step, "seconds": round(seconds, 1)}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as error:
        print(f"[통계] 기록하지 못함: {error}")


class Timer:
    """`with timer("굽기"):` 안에서 걸린 시간을 남긴다."""

    def __init__(self, root: Path, slot: str, who: str) -> None:
        self.root, self.slot, self.who = root, slot, who

    @contextmanager
    def __call__(self, step: str) -> Iterator[None]:
        start = time.monotonic()
        try:
            yield
        finally:
            record(self.root, self.slot, self.who, step, time.monotonic() - start)


def read(root: Path, day: str) -> list[dict]:
    path = log_path(root)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue  # 동시에 쓰다 깨진 줄
        if row.get("at", "").startswith(day):
            rows.append(row)
    return rows


def stats(root: Path, day: str) -> str:
    rows = read(root, day)
    if not rows:
        return f"[통계] {day}: 기록 없음"
    steps: dict[str, list[float]] = defaultdict(list)
    people: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in rows:
        steps[row["step"]].append(row["seconds"])
        people[row["who"]][row["step"]] += row["seconds"]
    held = sum(steps.get(HOLD, []))
    inside = sum(sum(v) for k, v in steps.items() if k != HOLD and k not in OUTSIDE)
    lines = [f"[통계] {day}"]
    for step, values in sorted(steps.items(), key=lambda item: -sum(item[1])):
        lines.append(f"- {step}: {len(values)}번 {sum(values) / 60:.1f}분(가장 긴 것 {max(values) / 60:.1f}분)")
    lines.append(f"- 도구 밖(빈 시간·직접 한 일): {max(0.0, held - inside) / 60:.1f}분")
    lines += ["", "| 누구 | 자리(분) | 시험 | 새로 고침·컴파일 | 굽기 |", "|---|---|---|---|---|"]
    for who, spent in sorted(people.items(), key=lambda item: -item[1][HOLD]):
        cells = (spent[HOLD], spent["시험"], spent["새로 고침"] + spent["컴파일"], spent["굽기"])
        lines.append(f"| {who} | " + " | ".join(f"{c / 60:.1f}" for c in cells) + " |")
    return "\n".join(lines)
