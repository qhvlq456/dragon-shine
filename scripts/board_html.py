"""개발 현황판을 html 한 장으로(사용자 2026-12-18 "html로 하니깐 더보기좋네").

현황판이 바뀔 때마다 <프로젝트>/.shine/board.html을 다시 쓴다. 오른쪽 브라우저 창에 띄우고 새로고침하면 최신이다.
"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path

STEPS = ("할 일", "만드는 중", "시험 통과", "합쳐짐", "끝남")
COLORS = {"할 일": "#666", "만드는 중": "#d9a030", "시험 통과": "#4a90d9", "합쳐짐": "#3aa86b", "끝남": "#2e7d32"}
STYLE = (
    "body{background:#1e1e1e;color:#eee;font-family:sans-serif;margin:16px}h2{margin:18px 0 4px}"
    ".bar{display:flex;height:14px;border-radius:4px;overflow:hidden;background:#333;margin:4px 0 8px}"
    ".grp{color:#aaa;font-size:12px;margin:8px 0 2px}.it{font-size:13px;padding:2px 0}"
    ".tag{display:inline-block;min-width:64px;font-size:11px;padding:1px 4px;border-radius:3px;margin-right:6px;text-align:center}"
    ".blk{color:#f88;font-size:12px;margin-left:76px}.legend span{margin-right:10px;font-size:12px}"
)


def bar(items: list[dict]) -> str:
    count = Counter(i["step"] for i in items)
    cells = "".join(
        f'<div style="width:{100 * count[s] / len(items):.1f}%;background:{COLORS[s]}" title="{s} {count[s]}"></div>'
        for s in STEPS if count[s]
    )
    return f'<div class="bar">{cells}</div>'


def counts(items: list[dict]) -> str:
    return " · ".join(f"{s} {sum(i['step'] == s for i in items)}" for s in STEPS)


def item_html(item: dict) -> str:
    color = COLORS.get(item["step"], "#555")
    line = f'<div class="it"><span class="tag" style="background:{color}">{item["step"]}</span>#{item["id"]} {html.escape(item["title"])}</div>'
    if item.get("blocked") and item["step"] != STEPS[-1]:
        line += f'<div class="blk">막힘: {html.escape(item["blocked"])}</div>'
    return line


def render(data: dict, now: str = "") -> str:
    items = data["items"]
    owners = {a["area"]: a["owner"] for a in data.get("areas", [])}
    areas = list(dict.fromkeys([a["area"] for a in data.get("areas", [])] + [i["area"] for i in items]))
    legend = "".join(f'<span style="color:{COLORS[s]}">■ {s}</span>' for s in STEPS)
    out = [
        f"<!doctype html><meta charset=utf-8><title>현황판 — {html.escape(data.get('milestone') or '')}</title><style>{STYLE}</style>",
        f"<h1>{html.escape(data.get('milestone') or '마일스톤 없음')}</h1>",
        f"<p>갱신 {html.escape(str(data.get('updated', '')))}</p>",
    ]
    if now:
        out.append(f"<p><b>지금 할 일:</b> {html.escape(now)}</p>")
    if items:
        out.append(f'<p>전체 {len(items)}개 · {counts(items)}</p>{bar(items)}<div class="legend">{legend}</div>')
    for area in areas:
        mine = [i for i in items if i["area"] == area]
        if not mine:
            continue
        landed = sum(i["step"] in STEPS[3:] for i in mine)
        out.append(f"<h2>{html.escape(area)} <small>({len(mine)}개, 들어감 {landed} · {html.escape(owners.get(area, ''))})</small></h2>{bar(mine)}")
        for group in dict.fromkeys(i["group"] for i in mine):
            out.append(f'<div class="grp">{html.escape(group)}</div>')
            out.extend(item_html(i) for i in sorted((i for i in mine if i["group"] == group), key=lambda i: STEPS.index(i["step"]) if i["step"] in STEPS else len(STEPS)))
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
    path.write_text(render(data, now_text(root)), encoding="utf-8")
    return path
