"""현황판을 글로 보이기(board show, shine.py show). html은 board_html.py.

순서 칸(병합 → 요구 → 마일스톤)으로 먼저 묶고, 그 안을 대분류 → 중분류로 보인다. 따로 순서표를 만들지 않게.
"""

from __future__ import annotations

from board_data import (DONE, DRAFT_FAIL, DRAFT_PASS, DRAFT_WAIT, MERGED, ORDERS, STAGE_STEPS, STEPS, current_stage,
                        draft_of, order_of, pieces_left)

BAR_CELLS = 20
DRAFT_MARKS = {DRAFT_WAIT: "🟨 시안 대기", DRAFT_PASS: "🟩 시안 합격", DRAFT_FAIL: "🟥 시안 반려"}


def bar(items: list[dict]) -> str:
    total = len(items) or 1
    done = round(sum(i["step"] == DONE for i in items) / total * BAR_CELLS)
    merged = min(BAR_CELLS - done, round(sum(i["step"] == MERGED for i in items) / total * BAR_CELLS))
    return "█" * done + "▓" * merged + "░" * (BAR_CELLS - done - merged)


def counts(items: list[dict]) -> str:
    return " · ".join(f"{step} {sum(i['step'] == step for i in items)}" for step in STEPS)


def stage_line(data: dict) -> str:
    here = current_stage(data)
    marks = [f"{'✅' if s['step'] == STAGE_STEPS[-1] else '▶' if s is here else '○'} {s['name']}" + (f"({s['step']})" if s is here else "") for s in data["stages"]]
    return "중간 단계: " + " → ".join(marks)


def draft_text(item: dict) -> str:
    draft = draft_of(item)
    mark = DRAFT_MARKS.get(draft["state"])
    if not mark:
        return ""
    return f" [{mark}" + (f": {', '.join(draft['paths'])}]" if draft["paths"] else "]")


def item_line(item: dict) -> str:
    line = f"#{item['id']} {item['title']} — {item['step']}"
    line += f" [피드백 · {item['feedback']}]" if item.get("feedback") else ""
    line += draft_text(item)
    done, total = pieces_left(item)
    line += f" · 조각 {done}/{total}" if total else ""
    return line + (f" ⛔ {item['blocked']}" if item.get("blocked") else "")


def areas_in_order(data: dict) -> list[str]:
    return list(dict.fromkeys([a["area"] for a in data["areas"]] + [i["area"] for i in data["items"]]))


def ranked(items: list[dict]) -> list[dict]:
    """같은 묶음 안: 순번(--rank)을 준 것이 먼저, 그다음 번호 순."""
    return sorted(items, key=lambda i: (i.get("rank") or 10**6, i["id"]))


def show(data: dict, only: str = "", owner: str = "") -> None:
    owners = {a["area"]: a["owner"] for a in data["areas"]}
    items = data["items"]
    print(f"[{data['milestone'] or '마일스톤 없음'} 현황판] 끝남 {sum(i['step'] == DONE for i in items)}/{len(items)} · 갱신 {data['updated']}")
    print(f"  {counts(items)}")
    if data["stages"]:
        print(f"  {stage_line(data)}")
    picked = [i for i in items if (not only or only == i["area"]) and (not owner or owner == (i["owner"] or owners.get(i["area"])))]
    for area in areas_in_order(data):
        mine = [i for i in picked if i["area"] == area]
        if mine:
            print(f"  {area} {bar(mine)} {sum(i['step'] == DONE for i in mine)}/{len(mine)}  ({owners.get(area, '담당 없음')})")
    for number, order in enumerate(ORDERS, start=1):
        bucket = [i for i in picked if order_of(i) == order]
        if not bucket:
            continue
        left = sum(i["step"] not in (MERGED, DONE) for i in bucket)
        print(f"\n{number}. {order} — 남은 {left} / {len(bucket)}")
        for area in areas_in_order(data):
            mine = [i for i in bucket if i["area"] == area]
            if not mine:
                continue
            print(f"  {area} ({owners.get(area, '담당 없음')})")
            for group in dict.fromkeys(i["group"] for i in mine):
                print(f"    {group}")
                for item in ranked([i for i in mine if i["group"] == group]):
                    print(f"      {item_line(item)}")


def show_item(item: dict) -> None:
    print(f"{item['area']} › {item['group']} · 순서 {order_of(item)}" + (f" {item['rank']}번" if item.get("rank") else ""))
    print(item_line(item))
    print("\n".join(text for text in [f"분기: {item['branch']}" if item["branch"] else "", item["detail"], *item["files"],
                                       *(f"대조: {m}" for m in item.get("match", []))] if text))
