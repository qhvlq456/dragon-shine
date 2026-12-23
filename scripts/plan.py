"""계획 문서 읽기: 설정(shine.config.json)·로드맵 표·마일스톤 문서(Phase·완료 조건·항목 ⬜/🟡/✅·— 왜:).

shine.py(show·check)와 board_html.py가 함께 쓴다. 형식을 바꾸면 tests/test_shine.py와 pane/hooks/register.tsx도 같이.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import board_data
import settings
from shine_files import shared_root

DEFAULT_CONFIG = {
    "project": "My Game",
    "roadmap": "docs/ROADMAP.md",
    "milestonesDir": "docs/milestones",
    "status": ".shine/status.json",
    "handoff": "HANDOFF.md",
    "rules": "",
    "implementSkill": "dragon-shine-sdd-tdd",
    "ownSkills": ["dragon-shine-*"],
    "unityProfile": "docs/UNITY_PROFILE.md",
}
STATE_MARKS = ("✅", "🟡", "⬜")
LATER_HEADING = "나중에 할 일"
WHY_SPLIT = re.compile(r"\s+—\s*왜:\s*")
ITEM_LINE = re.compile(r"^\s*-\s+(\S+)\s+(.+)$")
ROADMAP_ROW = re.compile(r"^\|\s*(M\d+)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|")


@dataclass
class Item:
    state: str
    text: str
    why: str
    line: int


@dataclass
class Phase:
    title: str
    goal: str = ""
    items: list[Item] = field(default_factory=list)


@dataclass
class Milestone:
    id: str
    status: str
    theme: str
    doc: str
    concept: str = ""
    phases: list[Phase] = field(default_factory=list)


def find_root(start: Path) -> Path:
    for folder in (start, *start.parents):
        if settings.config_file(folder) or (folder / ".git").exists():
            return folder
    return start


def load_config(root: Path) -> dict:
    return {**DEFAULT_CONFIG, **settings.read_file(root)}


def parse_roadmap(body: str) -> tuple[list[Milestone], list[str]]:
    milestones: list[Milestone] = []
    later: list[str] = []
    in_later = False
    for raw in body.splitlines():
        if raw.startswith("## "):
            in_later = LATER_HEADING in raw
            continue
        if in_later:
            bullet = re.match(r"^\s*-\s+(.+)$", raw)
            if bullet:
                later.append(bullet.group(1).strip())
            continue
        row = ROADMAP_ROW.match(raw)
        if row:
            doc = re.search(r"`([^`]+\.md)`", row.group(4))
            milestones.append(Milestone(row.group(1), row.group(2).strip(), row.group(3).strip(), doc.group(1) if doc else ""))
    return milestones, later


def parse_milestone(milestone: Milestone, body: str) -> None:
    concept = re.search(r"\*\*한 줄 개념\*\*:\s*(.+)", body)
    milestone.concept = concept.group(1).strip() if concept else ""
    current: Phase | None = None
    for number, raw in enumerate(body.splitlines(), start=1):
        heading = re.match(r"^##\s+(Phase\s+.+)$", raw)
        if heading:
            current = Phase(heading.group(1).strip())
            milestone.phases.append(current)
            continue
        if raw.startswith("## "):
            current = None
            continue
        if current is None:
            continue
        goal = re.match(r"^완료 조건:\s*(.+)$", raw)
        if goal:
            current.goal = goal.group(1).strip()
            continue
        item = ITEM_LINE.match(raw)
        if item:
            parts = WHY_SPLIT.split(item.group(2), maxsplit=1)
            why = parts[1].strip() if len(parts) > 1 else ""
            current.items.append(Item(item.group(1), parts[0].strip(), why, number))


@dataclass
class Plan:
    root: Path
    config: dict
    milestones: list[Milestone]
    later: list[str]
    problems: list[str]

    @property
    def status_path(self) -> Path:
        return shared_root(self.root) / self.config["status"]

    def active(self) -> Milestone | None:
        # 현황판이 열려 있으면 그 마일스톤이다. 앞 마일스톤이 "⏳ 사용자 시험 대기"로 남아 있어도 가려지지 않는다.
        opened = board_data.read(shared_root(self.root))
        for m in self.milestones:
            if opened and m.id == opened["milestone"]:
                return m
        for m in self.milestones:
            if "진행" in m.status or "⏳" in m.status:
                return m
        undone = [m for m in self.milestones if "완료" not in m.status]
        return undone[0] if undone else (self.milestones[0] if self.milestones else None)


def load_plan(root: Path) -> Plan:
    config = load_config(root)
    problems: list[str] = []
    roadmap_path = root / config["roadmap"]
    if not roadmap_path.is_file():
        return Plan(root, config, [], [], [f"로드맵 없음: {config['roadmap']} (python shine.py init)"])
    milestones, later = parse_roadmap(roadmap_path.read_text(encoding="utf-8"))
    for m in milestones:
        if not m.doc:
            continue
        doc_path = root / m.doc
        if not doc_path.is_file():
            problems.append(f"{m.id} 문서 없음: {m.doc}")
            continue
        parse_milestone(m, doc_path.read_text(encoding="utf-8"))
    return Plan(root, config, milestones, later, problems)
