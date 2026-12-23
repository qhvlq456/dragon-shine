"""개발 현황판을 html 한 장으로(사용자 2026-12-18 "html로 하니깐 더보기좋네").

현황판이 바뀔 때마다 <프로젝트>/.shine/board.html을 다시 쓴다. 오른쪽 브라우저 창에 띄우고 새로고침하면 최신이다.
"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path

import plan as plan_doc
from board_data import DRAFT_FAIL, DRAFT_PASS, DRAFT_WAIT, ORDERS, STEPS, draft_of, order_of, pieces_left

COLORS = {"할 일": "#666", "만드는 중": "#d9a030", "시험 통과": "#4a90d9", "합쳐짐": "#3aa86b", "끝남": "#2e7d32"}
STYLE = (
    "body{background:#1e1e1e;color:#eee;font-family:sans-serif;margin:16px}h2{margin:18px 0 4px}"
    ".bar{display:flex;height:14px;border-radius:4px;overflow:hidden;background:#333;margin:4px 0 8px}"
    ".grp{color:#aaa;font-size:12px;margin:8px 0 2px}.it{font-size:13px;padding:2px 0}"
    ".tag{display:inline-block;min-width:64px;font-size:11px;padding:1px 4px;border-radius:3px;margin-right:6px;text-align:center}"
    ".ms{display:flex;gap:8px;flex-wrap:wrap}.card{flex:1 1 200px;border-radius:6px;padding:8px;background:#2a2a2a;border-left:6px solid #666;font-size:13px}"
    ".card b{font-size:15px}.card.here{outline:2px solid #4a90d9}.later li{font-size:13px;margin:2px 0}"
    ".blk{color:#f88;font-size:12px;margin-left:76px}.legend span{margin-right:10px;font-size:12px}"
    ".dr{display:inline-block;font-size:11px;padding:1px 5px;border-radius:3px;margin-left:6px;color:#111}"
    ".pc{font-size:11px;color:#aaa;margin-left:6px}"
    ".ord{border-top:1px solid #444;margin-top:14px}"
)
DRAFT_STYLE = {DRAFT_WAIT: ("#e0c040", "시안 대기"), DRAFT_PASS: ("#5cc46f", "시안 합격"), DRAFT_FAIL: ("#e06060", "시안 반려")}


def bar(items: list[dict]) -> str:
    count = Counter(i["step"] for i in items)
    cells = "".join(
        f'<div style="width:{100 * count[s] / len(items):.1f}%;background:{COLORS[s]}" title="{s} {count[s]}"></div>'
        for s in STEPS if count[s]
    )
    return f'<div class="bar">{cells}</div>'


def counts(items: list[dict]) -> str:
    return " · ".join(f"{s} {sum(i['step'] == s for i in items)}" for s in STEPS)


def draft_html(item: dict) -> str:
    draft = draft_of(item)
    if draft["state"] not in DRAFT_STYLE:
        return ""
    color, name = DRAFT_STYLE[draft["state"]]
    where = html.escape(", ".join(draft["paths"]))
    return f'<span class="dr" style="background:{color}" title="{where}">{name}</span>'


def pieces_html(item: dict) -> str:
    done, total = pieces_left(item)
    return f' <span class="pc">조각 {done}/{total}</span>' if total else ""


def item_html(item: dict) -> str:
    color = COLORS.get(item["step"], "#555")
    line = f'<div class="it"><span class="tag" style="background:{color}">{item["step"]}</span>#{item["id"]} {html.escape(item["title"])}{draft_html(item)}{pieces_html(item)}</div>'
    if item.get("blocked") and item["step"] != STEPS[-1]:
        line += f'<div class="blk">막힘: {html.escape(item["blocked"])}</div>'
    return line


MARKS = (("✅", "#2e7d32"), ("⏳", "#d9a030"), ("▶", "#4a90d9"))
ITEM_COLORS = {"✅": "#2e7d32", "🟡": "#d9a030", "⬜": "#666"}
SCRIPT = (
    "<script>function pick(id){document.querySelectorAll('.sec').forEach(e=>e.style.display=e.id==='ms-'+id?'block':'none');"
    "document.querySelectorAll('.card').forEach(e=>e.classList.toggle('here',e.dataset.id===id))}</script>"
)


def plan_of(root: Path) -> tuple[object | None, str]:
    """계획과, 못 읽었으면 그 이유. 계획을 못 읽어도 현황판은 보이되 이유는 숨기지 않는다."""
    try:
        return plan_doc.load_plan(root), ""
    except Exception as error:  # 로드맵·설정이 어떻게 깨졌든 현황판은 그린다
        return None, f"{type(error).__name__}: {error}"


def phase_html(phase) -> str:
    done = sum(i.state == "✅" for i in phase.items)
    head = f'<div class="grp"><b>{html.escape(phase.title)}</b> — ✅ {done}/{len(phase.items)}'
    head += f" · 완료 조건: {html.escape(phase.goal)}</div>" if phase.goal else "</div>"
    rows = []
    for item in phase.items:
        color = ITEM_COLORS.get(item.state, "#555")
        why = f'<div class="blk" style="color:#aaa">왜: {html.escape(item.why)}</div>' if item.why else ""
        rows.append(f'<div class="it"><span class="tag" style="background:{color}">{item.state}</span>{html.escape(item.text)}</div>{why}')
    return head + "".join(rows)


def milestone_html(m, board_part: str) -> str:
    out = [f"<h2>{m.id} — {html.escape(m.theme)}</h2><p>{html.escape(m.status)}</p>"]
    if m.concept:
        out.append(f"<p><b>한 줄 개념:</b> {html.escape(m.concept)}</p>")
    if m.doc:
        out.append(f'<p style="color:#888;font-size:12px">문서: {html.escape(m.doc)}</p>')
    out.append(board_part)
    out.extend(phase_html(ph) for ph in m.phases)
    if not m.phases and not board_part:
        out.append("<p>아직 세부 계획이 없습니다.</p>")
    return "".join(out)


def roadmap_html(plan, data: dict, board_part: str) -> str:
    if plan is None or not plan.milestones:
        return board_part
    opened = (data.get("milestone") or "").split()[0] if data.get("milestone") else ""
    active = opened or next((m.id for m in plan.milestones if "진행" in m.status), plan.milestones[0].id)
    cards, secs = [], []
    for m in plan.milestones:
        color = next((c for mark, c in MARKS if m.status.startswith(mark)), "#666")
        cls = "card here" if m.id == active else "card"
        short = m.theme if len(m.theme) <= 90 else m.theme[:90] + "…"
        cards.append(
            f'<div class="{cls}" data-id="{m.id}" onclick="pick(\'{m.id}\')" style="cursor:pointer;border-left-color:{color}">'
            f"<b>{m.id}</b> {html.escape(m.status)}<br>{html.escape(short)}</div>"
        )
        part = board_part if m.id == opened else ""
        shown = "block" if m.id == active else "none"
        secs.append(f'<div class="sec" id="ms-{m.id}" style="display:{shown}">{milestone_html(m, part)}</div>')
    out = '<h2>마일스톤 (눌러서 보기)</h2><div class="ms">' + "".join(cards) + "</div>" + "".join(secs)
    if plan.later:
        later = "".join(f"<li>{html.escape(t.split(' — 왜:')[0])}</li>" for t in plan.later)
        out += f'<h2>나중에 할 일</h2><ul class="later">{later}</ul>'
    return out + SCRIPT


def board_html(data: dict) -> str:
    """순서 묶음(병합 → 요구 → 마일스톤)마다 대분류 → 중분류. 따로 순서표를 만들지 않게."""
    items = data["items"]
    if not items:
        return ""
    owners = {a["area"]: a["owner"] for a in data.get("areas", [])}
    areas = list(dict.fromkeys([a["area"] for a in data.get("areas", [])] + [i["area"] for i in items]))
    legend = "".join(f'<span style="color:{COLORS[s]}">■ {s}</span>' for s in STEPS)
    legend += "".join(f'<span style="color:{color}">■ {name}</span>' for color, name in DRAFT_STYLE.values())
    out = [f"<h3>현황판</h3><p>전체 {len(items)}개 · {counts(items)}</p>{bar(items)}<div class=\"legend\">{legend}</div>"]
    for number, order in enumerate(ORDERS, start=1):
        bucket = [i for i in items if order_of(i) == order]
        if not bucket:
            continue
        left = sum(i["step"] in STEPS[:3] for i in bucket)
        out.append(f'<h2 class="ord">{number}. {order} <small>(남은 {left} / {len(bucket)})</small></h2>')
        for area in areas:
            mine = [i for i in bucket if i["area"] == area]
            if not mine:
                continue
            landed = sum(i["step"] in STEPS[3:] for i in mine)
            out.append(f"<h3>{html.escape(area)} <small>({len(mine)}개, 들어감 {landed} · {html.escape(owners.get(area, ''))})</small></h3>{bar(mine)}")
            for group in dict.fromkeys(i["group"] for i in mine):
                out.append(f'<div class="grp">{html.escape(group)}</div>')
                rows = sorted((i for i in mine if i["group"] == group), key=lambda i: (i.get("rank") or 10**6, STEPS.index(i["step"]) if i["step"] in STEPS else len(STEPS), i["id"]))
                out.extend(item_html(i) for i in rows)
    return "".join(out)


def render(data: dict, now: str = "", plan=None, plan_error: str = "") -> str:
    out = [
        f"<!doctype html><meta charset=utf-8><title>현황판 — {html.escape(data.get('milestone') or '')}</title><style>{STYLE}</style>",
        f"<h1>{html.escape(getattr(plan, 'config', {}).get('name', '') if plan else '')} 진행 현황</h1>",
        f"<p>갱신 {html.escape(str(data.get('updated', '')))}</p>",
    ]
    if now:
        out.append(f"<p><b>지금 할 일:</b> {html.escape(now)}</p>")
    out.append(roadmap_html(plan, data, board_html(data)))
    if plan_error:
        out.append(f'<div class="blk">계획 읽기 실패: {html.escape(plan_error)}</div>')
    return "\n".join(out)


def now_text(root: Path) -> str:
    status = root / ".shine" / "status.json"
    if not status.exists():
        return ""
    now = json.loads(status.read_text(encoding="utf-8")).get("now") or ""
    return now.get("text", "") if isinstance(now, dict) else str(now)


def write(root: Path, data: dict, out: Path | None = None) -> Path:
    path = out or root / ".shine" / "board.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    plan, plan_error = plan_of(root)
    path.write_text(render(data, now_text(root), plan, plan_error), encoding="utf-8")
    return path
