#!/usr/bin/env python3
"""dragon-shine-planning 계획 도구 — 어느 AI(Claude·Codex·Cursor·Gemini)든 같은 방식으로 계획을 보고 고친다.

Claude Code는 패널(pane/)이 같은 문서를 그리지만, 패널이 없는 AI는 이 스크립트로 같은 화면을 본다.
문서 경로·이름은 프로젝트 설정 파일(shine.config.json)에서 읽으므로 다른 프로젝트에도 그대로 쓴다.

사용법(저장소 어디서든):
  python shine.py show [M2|later]        로드맵·진행률·Phase·이유·최근 변화·세션 보기
  python shine.py check                  문서 규칙 검사(위반 시 종료 코드 1)
  python shine.py now "할 일" --why "이유"   지금 할 일 갱신
  python shine.py log "변화 한 줄"          최근 변화 맨 위에 추가(최대 10개)
  python shine.py need add "한 줄 요약" --how "확인 방법" [--detail "긴 설명" | --detail-file 설명.md] [--file 그림.png ...]
  python shine.py need check N | uncheck N | remove N | clear [--checked]
  python shine.py session NAME --title T --state S --summary U | session NAME --remove
  python shine.py init                   설정·로드맵·M1 문서 뼈대 만들기(새 프로젝트)
표준 라이브러리만 쓴다. 출력은 UTF-8.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_CANDIDATES = ("shine.config.json", "docs/shine.config.json", "Docs/shine.config.json")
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
SHOW_CHANGES = 10  # show 명령이 글로 보여 주는 최근 변화 수
MAX_CHANGES = 200  # 패널은 처음 5개만 보이고 '지난 기록 전체 보기'로 펼친다
BAR_CELLS = 26
NEED_TITLE_MAX = 50  # 확인 항목 요약 길이 상한. 긴 설명은 --detail(패널에서 접힘)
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
        if any((folder / c).is_file() for c in CONFIG_CANDIDATES) or (folder / ".git").exists():
            return folder
    return start


def load_config(root: Path) -> dict:
    config = dict(DEFAULT_CONFIG)
    for candidate in CONFIG_CANDIDATES:
        path = root / candidate
        if path.is_file():
            config.update(json.loads(path.read_text(encoding="utf-8")))
            break
    return config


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

    def path(self, key: str) -> Path:
        return self.root / self.config[key]

    def active(self) -> Milestone | None:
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


def load_status(plan: Plan) -> dict:
    path = plan.path("status")
    if not path.is_file():
        return {"updated": "", "now": "", "nowWhy": "", "changes": [], "needsYou": [], "sessions": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_status(plan: Plan, status: dict) -> None:
    status["updated"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    path = plan.path("status")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------- 검사 ----------

def check(plan: Plan) -> list[str]:
    errors = list(plan.problems)
    if not plan.milestones:
        errors.append("로드맵 표에 마일스톤(| M1 | 상태 | 주제 | `문서` |)이 없습니다.")
    active_count = sum(1 for m in plan.milestones if "진행" in m.status)
    if active_count > 1:
        errors.append(f"진행 중인 마일스톤이 {active_count}개입니다. 하나만 둡니다.")
    for m in plan.milestones:
        if not m.doc:
            continue
        if not m.concept:
            errors.append(f"{m.doc}: '**한 줄 개념**:' 줄이 없습니다.")
        if not m.phases:
            errors.append(f"{m.doc}: '## Phase k — 제목' 단계가 없습니다.")
        for phase in m.phases:
            if not phase.goal:
                errors.append(f"{m.doc}: {phase.title}에 '완료 조건:' 줄이 없습니다.")
            for item in phase.items:
                if item.state not in STATE_MARKS:
                    errors.append(f"{m.doc}:{item.line}: 상태 표기는 ✅·🟡·⬜만 씁니다('{item.state}').")
                elif item.state != "✅" and not item.why:
                    errors.append(f"{m.doc}:{item.line}: {item.state} 항목에 '— 왜:' 이유가 없습니다.")
    status_path = plan.path("status")
    if status_path.is_file():
        try:
            errors += [f"{plan.config['status']}: {p}" for p in need_problems(json.loads(status_path.read_text(encoding="utf-8")))]
        except json.JSONDecodeError as error:
            errors.append(f"{plan.config['status']} 형식 오류: {error}")
    return errors


# ---------- 보기 ----------

def bar(done: int, built: int, total: int) -> str:
    if total == 0:
        return "░" * BAR_CELLS
    done_cells = round(done / total * BAR_CELLS)
    built_cells = min(BAR_CELLS - done_cells, round(built / total * BAR_CELLS))
    return "█" * done_cells + "▓" * built_cells + "░" * (BAR_CELLS - done_cells - built_cells)


def mark(status: str) -> str:
    if "완료" in status:
        return "✅"
    if "⏳" in status:
        return "⏳"
    return "●" if "진행" in status else "○"


def show(plan: Plan, selected: str) -> None:
    status = load_status(plan)
    active = plan.active()
    target = selected or (active.id if active else "")
    print(f"🐉 {plan.config['project']}")
    print("   ".join(f"{mark(m.status)} {m.id} {m.status.lstrip('▶⏳✅ ')}" for m in plan.milestones) + f"   ○ 나중에 할 일 {len(plan.later)}")
    if status.get("updated"):
        print(f"갱신 {status['updated']}")
    for problem in plan.problems:
        print(f"[문제] {problem}")
    if status.get("now"):
        print(f"\n[지금 할 일] {status['now']}")
        if status.get("nowWhy"):
            print(f"  왜: {status['nowWhy']}")
    for problem in need_problems(status):
        print(f"[문제] {problem}")
    needs = [] if need_problems(status) else sorted(status.get("needsYou", []), key=lambda n: n["id"])
    waiting = [s["title"] for s in status.get("sessions", []) if re.search("needs|대기|input", s.get("state", ""), re.I)]
    if needs or waiting:
        left = sum(1 for n in needs if not n["checked"])
        print(f"\n[확인이 필요해요] 남음 {left} · 확인함 {len(needs) - left}")
        for n in needs:
            print(f"  {'☑' if n['checked'] else '☐'} #{n['id']} {n['title']}  ({n['added']})")
            if n["how"]:
                print(f"       확인: {n['how']}")
            for path in n.get("files", []):
                print(f"       파일: {path}")
        for title in waiting:
            print(f"  ⚠️ {title}: 세션에서 답을 기다립니다")
    print()
    if target.lower() == "later":
        print(f"[나중에 할 일 {len(plan.later)}]")
        for line in plan.later:
            print(f"  ○ {line}")
    else:
        show_milestone(plan, target)
    changes = status.get("changes", [])
    if changes:
        print("\n[최근 변화]")
        for change in changes[:SHOW_CHANGES]:
            print(f"  {change.get('time', '')} {change.get('text', '')}")
        if len(changes) > SHOW_CHANGES:
            print(f"  … 지난 기록 {len(changes) - SHOW_CHANGES}개 더(.shine 상태 파일·패널에서 펼쳐 보기)")
    sessions = status.get("sessions", [])
    print("\n[자식 세션]" + ("" if sessions else " 없음"))
    for s in sessions:
        print(f"  {s.get('name', '')} — {s.get('title', '')} ({s.get('state', '')})")
        if s.get("summary"):
            print(f"     {s['summary']}")


def show_milestone(plan: Plan, target: str) -> None:
    milestone = next((m for m in plan.milestones if m.id.lower() == target.lower()), None)
    if milestone is None:
        print(f"마일스톤 '{target}'이 로드맵에 없습니다.")
        return
    print(f"[{milestone.id} · {milestone.status}] {milestone.theme}")
    if milestone.concept:
        print(f"  한 줄 개념: {milestone.concept}")
    if not milestone.doc:
        print("  아직 계획 문서가 없습니다.")
        return
    items = [item for phase in milestone.phases for item in phase.items]
    done = sum(1 for i in items if i.state == "✅")
    built = sum(1 for i in items if i.state == "🟡")
    print(f"  {bar(done, built, len(items))} {done}/{len(items)}  (✅ {done} · 🟡 {built} · ⬜ {len(items) - done - built})")
    current = next((p for p in milestone.phases if any(i.state != "✅" for i in p.items)), None)
    is_active = "진행" in milestone.status
    for phase in milestone.phases:
        phase_done = sum(1 for i in phase.items if i.state == "✅")
        is_done = phase.items and phase_done == len(phase.items)
        head = "✅" if is_done else ("▶" if phase is current else "○")
        print(f"  {head} {phase.title} {phase_done}/{len(phase.items)}")
        if phase is not current and is_active:
            continue
        if phase.goal:
            print(f"     완료 조건: {phase.goal}")
        for item in phase.items:
            print(f"     {item.state} {item.text}")
            if item.why:
                print(f"        왜: {item.why}")


# ---------- 상태 파일 고치기 ----------

def cmd_now(plan: Plan, text: str, why: str) -> None:
    status = load_status(plan)
    status["now"] = text
    status["nowWhy"] = why
    save_status(plan, status)


def cmd_log(plan: Plan, text: str) -> None:
    status = load_status(plan)
    entry = {"time": dt.datetime.now().strftime("%H:%M"), "text": text}
    status["changes"] = [entry, *status.get("changes", [])][:MAX_CHANGES]
    save_status(plan, status)


def need_problems(status: dict) -> list[str]:
    """needsYou 항목 형식 검사. 항목 = {id, added, title, how, detail, files, checked}."""
    problems = []
    for index, need in enumerate(status.get("needsYou", [])):
        if not isinstance(need, dict) or not isinstance(need.get("id"), int) or not need.get("title"):
            problems.append(f"needsYou[{index}]: {{id, added, title, how, detail, files, checked}} 형식이 아닙니다(shine.py need add로 다시 넣기).")
    return problems


def cmd_need(plan: Plan, args: argparse.Namespace) -> int:
    status = load_status(plan)
    problems = need_problems(status)
    if problems and not (args.action == "clear" and not args.checked):
        for problem in problems:
            print(f"✗ {problem}")
        return 1
    needs = status.get("needsYou", [])
    if args.action == "add":
        title = (args.text or "").strip()
        if not title or len(title) > NEED_TITLE_MAX:
            print(f"✗ 요약은 1~{NEED_TITLE_MAX}자로 씁니다(지금 {len(title)}자). 긴 설명은 --detail에.")
            return 1
        if any(n["title"] == title for n in needs):
            print(f"이미 있음: {title}")
            return 0
        detail = args.detail.strip()
        if args.detail_file:
            detail_path = Path(args.detail_file)
            if not detail_path.is_absolute():
                detail_path = Path.cwd() / detail_path
            if not detail_path.is_file():
                print(f"✗ --detail-file 없음: {args.detail_file}")
                return 1
            detail = "\n\n".join(part for part in (detail, detail_path.read_text(encoding="utf-8").strip()) if part)
        number = max((n["id"] for n in needs), default=0) + 1
        needs.append({
            "id": number,
            "added": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "title": title,
            "how": args.how.strip(),
            "detail": detail,
            "files": [f.strip() for f in args.file if f.strip()],
            "checked": False,
        })
        print(f"#{number} 추가: {title}")
    elif args.action == "clear":
        needs = [n for n in needs if not n["checked"]] if args.checked else []
    else:
        ids = {int(part) for part in (args.text or "").replace(",", " ").split()}
        missing = ids - {n["id"] for n in needs}
        if not ids or missing:
            print(f"✗ 번호가 없습니다: {sorted(missing) or '(빈 값)'}")
            return 1
        if args.action == "remove":
            needs = [n for n in needs if n["id"] not in ids]
        else:
            for n in needs:
                if n["id"] in ids:
                    n["checked"] = args.action == "check"
    status["needsYou"] = sorted(needs, key=lambda n: n["id"])
    save_status(plan, status)
    return 0


def cmd_session(plan: Plan, args: argparse.Namespace) -> None:
    status = load_status(plan)
    sessions = [s for s in status.get("sessions", []) if s.get("name") != args.name]
    if not args.remove:
        previous = next((s for s in status.get("sessions", []) if s.get("name") == args.name), {})
        sessions.append({
            "name": args.name,
            "title": args.title or previous.get("title", ""),
            "state": args.state or previous.get("state", ""),
            "summary": args.summary or previous.get("summary", ""),
        })
    status["sessions"] = sessions
    save_status(plan, status)


def cmd_init(root: Path, project: str) -> None:
    config_path = root / CONFIG_CANDIDATES[0]
    if not config_path.is_file():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config = dict(DEFAULT_CONFIG, project=project)
        config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"만듦: {config_path.relative_to(root)}")
    config = load_config(root)
    templates = Path(__file__).resolve().parent.parent / "references" / "templates"
    targets = {
        root / config["roadmap"]: templates / "ROADMAP.md",
        root / config["milestonesDir"] / "M1-first-playable.md": templates / "M1.md",
    }
    if (root / "ProjectSettings" / "ProjectVersion.txt").is_file():  # 유니티 프로젝트일 때만
        targets[root / config["unityProfile"]] = templates / "UNITY_PROFILE.md"
    for target, source in targets.items():
        if target.exists():
            print(f"있음(건드리지 않음): {target.relative_to(root)}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        body = source.read_text(encoding="utf-8").replace("{{project}}", project)
        body = body.replace("docs/milestones", config["milestonesDir"])
        target.write_text(body, encoding="utf-8")
        print(f"만듦: {target.relative_to(root)}")


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="dragon-shine-planning 상태 도구")
    parser.add_argument("--root", type=Path, default=None, help="프로젝트 루트(기본: 현재 폴더에서 위로 찾음)")
    sub = parser.add_subparsers(dest="command", required=True)
    p_show = sub.add_parser("show")
    p_show.add_argument("target", nargs="?", default="")
    sub.add_parser("check")
    p_now = sub.add_parser("now")
    p_now.add_argument("text")
    p_now.add_argument("--why", default="")
    p_log = sub.add_parser("log")
    p_log.add_argument("text")
    p_need = sub.add_parser("need")
    p_need.add_argument("action", choices=["add", "check", "uncheck", "remove", "clear"])
    p_need.add_argument("text", nargs="?", default="", help="add: 한 줄 요약 / check·uncheck·remove: 번호(여러 개는 '1 3')")
    p_need.add_argument("--how", default="", help="사용자가 직접 확인하는 방법(파일·화면·명령)")
    p_need.add_argument("--detail", default="", help="긴 설명·추천안·대안(패널 '자세히'에 마크다운으로 전부 보임)")
    p_need.add_argument("--detail-file", default="", help="긴 설명을 파일(마크다운)에서 읽음. --detail 뒤에 붙음")
    p_need.add_argument("--file", action="append", default=[], help="자세히에서 보일 그림(png)·html 경로(프로젝트 기준). 여러 번 쓸 수 있음")
    p_need.add_argument("--checked", action="store_true", help="clear: 체크한 항목만 지움")
    p_session = sub.add_parser("session")
    p_session.add_argument("name")
    p_session.add_argument("--title", default="")
    p_session.add_argument("--state", default="")
    p_session.add_argument("--summary", default="")
    p_session.add_argument("--remove", action="store_true")
    p_init = sub.add_parser("init")
    p_init.add_argument("--project", default="My Game")
    args = parser.parse_args(argv)

    root = (args.root or find_root(Path.cwd())).resolve()
    if args.command == "init":
        cmd_init(root, args.project)
        return 0
    plan = load_plan(root)
    if args.command == "show":
        show(plan, args.target)
    elif args.command == "check":
        errors = check(plan)
        for error in errors:
            print(f"✗ {error}")
        items = sum(len(p.items) for m in plan.milestones for p in m.phases)
        print(f"{'통과' if not errors else '실패'}: 마일스톤 {len(plan.milestones)}개, 항목 {items}개, 위반 {len(errors)}개")
        return 1 if errors else 0
    elif args.command == "now":
        cmd_now(plan, args.text, args.why)
    elif args.command == "log":
        cmd_log(plan, args.text)
    elif args.command == "need":
        return cmd_need(plan, args)
    elif args.command == "session":
        cmd_session(plan, args)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
