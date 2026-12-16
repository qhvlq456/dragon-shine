"""일하는 방식을 바꾼 효과를 잰다: 에디터 자리 시간 + 토큰 + 통합된 커밋을 한 줄로 남기고 첫 줄(기준)과 비교한다.

python scripts/effect.py --root <프로젝트> --from 2026-01-01T00:00 --to 2026-01-01T12:00 --label 기준 --csv docs/usage/effect.csv [--ref origin/<통합 분기> --path Assets]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pool_log

FIELDS = ["이름", "시작", "끝", "자리 횟수", "자리 분", "시험 분", "기다림 분", "AI 응답", "쓴 토큰", "새로 읽은 토큰", "다시 읽은 토큰", "통합 커밋"]
# 비교는 길이가 다른 구간끼리도 되게 비율로만 한다. (이름, 분자, 분모, 배율, 클수록 좋은가)
RATES = [
    ("자리 시간 중 시험(%)", "시험 분", "자리 분", 100, True),
    ("한 번 잡을 때(분)", "자리 분", "자리 횟수", 1, False),
    ("통합 커밋당 자리(분)", "자리 분", "통합 커밋", 1, False),
    ("통합 커밋당 기다림(분)", "기다림 분", "통합 커밋", 1, False),
    ("통합 커밋당 쓴 토큰", "쓴 토큰", "통합 커밋", 1, False),
    ("통합 커밋당 새로 읽은 토큰", "새로 읽은 토큰", "통합 커밋", 1, False),
    ("통합 커밋당 다시 읽은 토큰", "다시 읽은 토큰", "통합 커밋", 1, False),
]


def pool_numbers(root: Path, start: datetime, end: datetime) -> dict[str, float]:
    """끝난 시각이 구간 안인 기록만 센다."""
    rows = [r for r in pool_log.read(root, "") if start <= datetime.fromisoformat(r["at"]) < end]
    minutes = lambda step: round(sum(r["seconds"] for r in rows if r["step"] == step) / 60, 1)
    holds = sum(1 for r in rows if r["step"] == pool_log.HOLD)
    return {"자리 횟수": holds, "자리 분": minutes(pool_log.HOLD), "시험 분": minutes("시험"), "기다림 분": minutes("기다림")}


def usage_of(message: dict) -> tuple[int, int, int]:
    """(쓴, 새로 읽은, 다시 읽은). 위쪽 합이 0이면 iterations를 더한다."""
    usage = message.get("usage") or {}
    parts = [usage]
    if not usage.get("output_tokens") and usage.get("iterations"):
        parts = usage["iterations"]
    total = lambda key: sum(p.get(key) or 0 for p in parts)
    return total("output_tokens"), total("input_tokens") + total("cache_creation_input_tokens"), total("cache_read_input_tokens")


def token_numbers(home: Path, root: Path, start: datetime, end: datetime) -> dict[str, int]:
    """프로젝트 폴더와 그 워크트리의 대화 기록에서 숫자만 읽는다(내용은 보지도 남기지도 않음)."""
    prefix = re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))
    seen: dict[str, tuple[int, int, int]] = {}
    folders = [f for f in home.iterdir() if f.name == prefix or f.name.startswith(prefix + "--")] if home.is_dir() else []
    for path in (p for f in folders for p in f.rglob("*.jsonl")):
        if path.stat().st_mtime < start.timestamp():
            continue
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"usage"' not in line or '"assistant"' not in line:
                    continue
                try:
                    row = json.loads(line)
                    at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
                    message = row["message"]
                    key = message["id"]
                except (ValueError, KeyError, TypeError):
                    continue
                if row.get("type") != "assistant" or not start <= at < end:
                    continue
                # 같은 응답이 여러 줄로, 갈라진 대화에는 다른 파일로도 적힌다. 한 번만 센다.
                seen[key] = tuple(map(max, seen.get(key, (0, 0, 0)), usage_of(message)))
    sums = [sum(v[i] for v in seen.values()) for i in range(3)]
    return {"AI 응답": len(seen), "쓴 토큰": sums[0], "새로 읽은 토큰": sums[1], "다시 읽은 토큰": sums[2]}


def commits(root: Path, ref: str, start: datetime, end: datetime, paths: list[str]) -> int:
    """구간 안에 그 분기로 새로 들어온 커밋 수(언제 만들었는지가 아니라 언제 합쳐졌는지). 합치기 커밋은 뺀다."""
    def git(*args: str) -> str:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
        if out.returncode != 0:
            raise SystemExit(f"[효과] 분기를 읽지 못함: {ref}")
        return out.stdout.strip()

    tip = lambda when: git("rev-list", "-1", "--first-parent", f"--before={int(when.timestamp())}", ref)
    before, after = tip(start), tip(end)
    if not after:
        return 0
    return int(git("rev-list", "--count", "--no-merges", after, *([f"^{before}"] if before else []), "--", *paths))


def rate(row: dict, top: str, bottom: str, scale: float) -> float | None:
    low = float(row[bottom])
    return float(row[top]) * scale / low if low else None


def compare(base: dict, now: dict) -> str:
    lines = [f"| 항목 | {base['이름']} | {now['이름']} | 변화 |", "|---|---|---|---|"]
    for name, top, bottom, scale, bigger in RATES:
        a, b = rate(base, top, bottom, scale), rate(now, top, bottom, scale)
        if a is None or b is None:
            change = "잴 수 없음"
        elif a == 0:
            change = "기준이 0"
        else:
            diff = (b - a) / a * 100
            change = f"{diff:+.0f}% " + ("같음" if abs(diff) < 5 else "좋아짐" if (diff > 0) == bigger else "나빠짐")
        show = lambda v: "-" if v is None else f"{v:,.1f}"
        lines.append(f"| {name} | {show(a)} | {show(b)} | {change} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--from", dest="start", type=datetime.fromisoformat, required=True)
    parser.add_argument("--to", dest="end", type=datetime.fromisoformat, default=datetime.now())
    parser.add_argument("--label", required=True)
    parser.add_argument("--csv", type=Path, help="있으면 한 줄 더하고 첫 줄과 비교. 같은 이름의 줄은 새 값으로 바꾼다")
    parser.add_argument("--ref", default="HEAD", help="통합된 커밋을 셀 분기")
    parser.add_argument("--path", action="append", default=[], help="이 폴더를 고친 커밋만 셈(문서만 고친 커밋을 빼려면 코드·에셋 폴더를 준다)")
    parser.add_argument("--home", type=Path, default=Path.home() / ".claude" / "projects", help="대화 기록 폴더")
    args = parser.parse_args(argv)
    row = {"이름": args.label, "시작": args.start.isoformat(timespec="minutes"), "끝": args.end.isoformat(timespec="minutes")}
    row |= pool_numbers(args.root, args.start, args.end)
    row |= token_numbers(args.home, args.root, args.start, args.end)
    row["통합 커밋"] = commits(args.root, args.ref, args.start, args.end, args.path)
    print("\n".join(f"- {k}: {row[k]:,}" if isinstance(row[k], (int, float)) else f"- {k}: {row[k]}" for k in FIELDS))
    if args.csv:
        rows = []
        if args.csv.exists():
            with args.csv.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        old = next((i for i, r in enumerate(rows) if r["이름"] == args.label), None)
        if old is None:
            rows.append(row)
        else:
            rows[old] = row
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        if rows[0]["이름"] != args.label:
            print("\n" + compare(rows[0], row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
