"""개발 현황판을 html 한 장으로(사용자 2026-12-18 "html로 하니깐 더보기좋네").

현황판이 바뀔 때마다 <프로젝트>/.shine/board.html을 다시 쓴다. 오른쪽 브라우저 창에 띄우고 새로고침하면 최신이다.
"""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from pathlib import Path

STEPS = ("할 일", "만드는 중", "시험 통과", "합쳐짐", "끝남")
COLORS = {"할 일": "#666", "만드는 중": "#d9a030", "시험 통과": "#4a90d9", "합쳐짐": "#3aa86b", "끝남": "#2e7d32"}
STYLE = (
    "body{background:#1e1e1e;color:#eee;font-family:sans-serif;margin:16px}h2{margin:18px 0 4px}"
    ".bar{display:flex;height:14px;border-radius:4px;overflow:hidden;background:#333;margin:4px 0 8px}"
    ".grp{color:#aaa;font-size:12px;margin:8px 0 2px}.it{font-size:13px;padding:2px 0}"
    ".tag{display:inline-block;min-width:64px;font-size:11px;padding:1px 4px;border-radius:3px;margin-right:6px;text-align:center}"
    ".ms{display:flex;gap:8px;flex-wrap:wrap}.card{flex:1 1 200px;border-radius:6px;padding:8px;background:#2a2a2a;border-left:6px solid #666;font-size:13px}"
    ".card b{font-size:15px}.card.here{outline:2px solid #4a90d9}.later li{font-size:13px;margin:2px 0}"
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


ROW = re.compile(r"^\|\s*(M\d+)\s*\|([^|]*)\|([^|]*)\|")
MARKS = (("✅", "#2e7d32"), ("⏳", "#d9a030"), ("▶", "#4a90d9"))


def roadmap(path: Path | None) -> tuple[list[tuple[str, str, str]], list[str]]:
    if not path or not path.is_file():
        return [], []
    rows, later, in_later = [], [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_later = "나중" in line
            continue
        row = ROW.match(line)
        if row:
            rows.append((row.group(1), row.group(2).strip(), row.group(3).strip()))
        elif in_later and line.startswith("- "):
            later.append(line[2:].split(" — 왜:")[0])
    return rows, later


def roadmap_html(path: Path | None, data: dict) -> str:
    rows, later = roadmap(path)
    if not rows:
        return ""
    items = data["items"]
    landed = sum(i["step"] in STEPS[3:] for i in items)
    cards = []
    for name, status, topic in rows:
        color = next((c for mark, c in MARKS if status.startswith(mark)), "#666")
        here = name == (data.get("milestone") or "").split()[0] if data.get("milestone") else False
        progress = f"<br>현황판 들어감 {landed}/{len(items)}" if here and items else ""
        short = topic if len(topic) <= 120 else topic[:120] + "…"
        cards.append(
            f'<div class="card{" here" if here else ""}" style="border-left-color:{color}" title="{html.escape(topic)}">'
            f"<b>{name}</b> {html.escape(status)}{progress}<br>{html.escape(short)}</div>"
        )
    out = '<h2>마일스톤 전체</h2><div class="ms">' + "".join(cards) + "</div>"
    if later:
        out += "<h2>나중에 할 일</h2><ul class=\"later\">" + "".join(f"<li>{html.escape(t)}</li>" for t in later) + "</ul>"
    return out


def render(data: dict, now: str = "", roadmap_path: Path | None = None) -> str:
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
    out.append(roadmap_html(roadmap_path, data))
    out.append(f"<h2>{html.escape(data.get('milestone') or '')} 현황판</h2>")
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


def write(root: Path, data: dict, out: Path | None = None, roadmap_path: Path | None = None) -> Path:
    path = out or root / ".shine" / "board.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(data, now_text(root), roadmap_path), encoding="utf-8")
    return path
