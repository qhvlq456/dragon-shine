#!/usr/bin/env python3
"""세션별 토큰 사용량을 이 컴퓨터의 대화 기록에서 잰다. 읽기만 한다.

사용: python token_report.py --match <프로젝트 폴더 이름 일부> [--hours 24] [--top 10]
무게 = 새로 씀 x2 + 다시 읽음 x0.1 + 출력 x5 (입력 1 기준의 어림값, 청구액이 아님).
"""
import argparse
import datetime
import glob
import json
import os
import time


def read(path, since):
    seen, title, prev, floors = {}, "", 0, []
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"usage"' not in line and "title" not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            title = e.get("customTitle") or e.get("aiTitle") or title
            m = e.get("message") or {}
            if e.get("type") != "assistant" or not m.get("usage"):
                continue
            try:
                at = datetime.datetime.fromisoformat(e.get("timestamp", "").replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if at >= since:
                seen[m.get("id")] = m["usage"]
    total = {"cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "input_tokens": 0, "output_tokens": 0}
    for u in seen.values():
        for k in total:
            total[k] += u.get(k) or 0
        size = sum(u.get(k) or 0 for k in total if k != "output_tokens")
        if prev and size < prev * 0.8:
            floors.append(size)
        prev = size
    return title, len(seen), total, floors


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--match", required=True)
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--top", type=int, default=10)
    a = p.parse_args()
    since, rows = time.time() - a.hours * 3600, []
    root = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    for path in glob.glob(os.path.join(root, f"*{a.match}*", "**", "*.jsonl"), recursive=True):
        if os.path.getmtime(path) < since:
            continue
        title, n, t, floors = read(path, since)
        if n:
            w = t["cache_creation_input_tokens"] * 2 + t["cache_read_input_tokens"] * .1 + t["input_tokens"] + t["output_tokens"] * 5
            rows.append((w, title or ("하위 에이전트" if "subagents" in path else os.path.basename(path)[:8]), n, t, floors))
    rows.sort(key=lambda r: -r[0])
    whole = sum(r[0] for r in rows) or 1
    print(f"최근 {a.hours:g}시간, 대화 {len(rows)}개")
    for w, title, n, t, floors in rows[:a.top]:
        size = (sum(t.values()) - t["output_tokens"]) / n / 1000
        floor = f"{sum(floors) / len(floors) / 1000:.0f}천({len(floors)}번)" if floors else "-"
        print(f"{w / whole:4.0%} {title[:28]} | 요청 {n} | 요청 하나에 {size:.0f}천 | 압축 뒤 바탕 {floor}")


if __name__ == "__main__":
    main()
