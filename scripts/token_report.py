#!/usr/bin/env python3
"""세션별 토큰 사용량과 새는 원인을 이 컴퓨터의 대화 기록에서 잰다. 읽기만 한다.

사용: python token_report.py --match <프로젝트 폴더 이름 일부> [--hours 24 | --since 2026-01-31T13:00] [--top 10] [--row]
무게 = 새로 씀 x2 + 다시 읽음 x0.1 + 출력 x5 (입력 1 기준의 어림값, 청구액이 아님).
"""
import argparse
import collections
import datetime
import glob
import json
import os
import time

LONG = 10000  # 글자. 이보다 긴 도구 결과를 "긴 결과"로 센다.
RULE = 3000  # 글자. dragon-shine-lean 5장의 한도. 이보다 긴 결과는 규칙을 넘긴 것이다.
KEYS = ("cache_creation_input_tokens", "cache_read_input_tokens", "input_tokens", "output_tokens")


def stamp(text):
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def result_size(content):
    """도구 결과의 글자 수와 그림 수."""
    if isinstance(content, str):
        return len(content), 0
    parts = [p for p in content or [] if isinstance(p, dict)]
    return sum(len(p.get("text", "")) for p in parts), sum(p.get("type") == "image" for p in parts)


def read(path, since):
    usage, counts, title = {}, collections.Counter(), ""
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            title = e.get("customTitle") or e.get("aiTitle") or title
            at = stamp(e.get("timestamp"))
            if at is None or at < since:
                continue
            m = e.get("message") or {}
            if e.get("type") == "assistant" and m.get("usage"):
                usage[m.get("id")] = m["usage"]
                counts["도구"] += sum(isinstance(x, dict) and x.get("type") == "tool_use" for x in m.get("content") or [])
            if e.get("type") != "user":
                continue
            content = m.get("content")
            results = [x for x in content if isinstance(x, dict) and x.get("type") == "tool_result"] if isinstance(content, list) else []
            for x in results:
                size, images = result_size(x.get("content"))
                counts["글자"] += size
                counts["긴 글자"] += size if size > LONG else 0
                counts["긴 결과"] += size > LONG
                counts["결과"] += 1
                counts["규칙 넘김"] += size > RULE
                counts["그림"] += images
            if not results and "cross-session-message" in json.dumps(content, ensure_ascii=False):
                counts["세션 메시지"] += 1
    return title, list(usage.values()), counts


def weigh(usages):
    """요청 순서대로 원인별 무게와 압축 뒤 바탕 크기들을 낸다."""
    why, floors, sizes, prev = collections.Counter(), [], [], 0
    for u in usages:
        new, again, plain, out = (u.get(k) or 0 for k in KEYS)
        size = new + again + plain
        why["다시 읽기"] += again * .1
        why["출력"] += out * 5
        if not prev:
            cause = "세션 시작"
        elif size < prev * .8:
            cause = "압축 직후 다시 쓰기"
            floors.append(size)
        elif again < size * .5:
            cause = "캐시 깨짐"
        else:
            cause = "도구 결과·그림·메시지"
        why[cause] += new * 2 + plain
        sizes.append(size)
        prev = size
    return why, floors, sizes


def day_row(since, now, requests, whole, counts):
    """하루 기록 표(token_days.csv) 한 줄. 주간 %·시험한 방법·일한 양은 사람이 채우게 비워 둔다."""
    total = sum(whole.values()) or 1
    share = [f"{whole[k] / total:.0%}" for k in ("다시 읽기", "도구 결과·그림·메시지", "압축 직후 다시 쓰기", "출력")]
    return ",".join([f"{since:%Y-%m-%d}", f"{since:%H:%M}~{now:%H:%M}", "", str(requests), f"{total / 1e6:.0f}", *share,
                     f"{counts['긴 글자'] / (counts['글자'] or 1):.0%}", str(counts["그림"]), str(counts["세션 메시지"]),
                     f"{counts['도구'] / (requests or 1):.1f}", f"{counts['규칙 넘김'] / (counts['결과'] or 1):.0%}", "", ""])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--match", required=True)
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--since", help="이 컴퓨터 시각. 주면 --hours 대신 쓴다")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--row", action="store_true", help="하루 기록 표에 붙일 한 줄만 낸다")
    a = p.parse_args()
    since = datetime.datetime.fromisoformat(a.since).timestamp() if a.since else time.time() - a.hours * 3600
    rows, whole, counts = [], collections.Counter(), collections.Counter()
    root = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    for path in glob.glob(os.path.join(root, f"*{a.match}*", "**", "*.jsonl"), recursive=True):
        if os.path.getmtime(path) < since:
            continue
        title, usages, seen = read(path, since)
        if usages:
            why, floors, sizes = weigh(usages)
            whole += why
            counts += seen
            rows.append((sum(why.values()), title or ("하위 에이전트" if "subagents" in path else os.path.basename(path)[:8]), sizes, floors, seen))
    rows.sort(key=lambda r: -r[0])
    total = sum(whole.values()) or 1
    requests = sum(len(r[2]) for r in rows)
    if a.row:
        print(day_row(datetime.datetime.fromtimestamp(since), datetime.datetime.now(), requests, whole, counts))
        return
    print(f"대화 {len(rows)}개, 요청 {requests}번, 무게 {total / 1e6:.0f}백만")
    print("원인: " + " | ".join(f"{k} {v / total:.0%}" for k, v in whole.most_common()))
    share = counts["긴 글자"] / (counts["글자"] or 1)
    print(f"긴 결과({LONG}자 넘음) {counts['긴 결과']}번이 글자의 {share:.0%} | 그림 {counts['그림']}장 | 세션 메시지 {counts['세션 메시지']}번")
    print(f"규칙 {RULE}자를 넘긴 결과 {counts['규칙 넘김'] / (counts['결과'] or 1):.0%} | 요청 하나에 도구 {counts['도구'] / (requests or 1):.1f}개")
    for w, title, sizes, floors, seen in rows[:a.top]:
        floor = f"{sum(floors) / len(floors) / 1000:.0f}천({len(floors)}번)" if floors else "-"
        print(f"{w / total:4.0%} {title[:28]} | 요청 {len(sizes)} | 요청 하나에 {sum(sizes) / len(sizes) / 1000:.0f}천 | 압축 뒤 바탕 {floor}"
              f" | 긴 결과 {seen['긴 결과']} | 그림 {seen['그림']} | 세션 메시지 {seen['세션 메시지']}")


if __name__ == "__main__":
    main()
