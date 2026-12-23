"""현황판 자료와 프로젝트 문서 읽기(board.py·board_git.py·board_audit.py가 함께 쓴다).

자료: 저장소 본체의 `.shine/board.json`(git 밖), 모든 변경 기록 `.shine/board-log.jsonl`(덧붙이기만).
대분류·담당 대장과 중간 단계의 이름·수는 프로젝트 문서의 표에서 읽는다(parse_leads·parse_stages).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
from pathlib import Path
from typing import Iterator

import settings
from gitcmd import git
from shine_files import BOARD_FILE, locked, read_json, write_json

STEPS = ("할 일", "만드는 중", "시험 통과", "합쳐짐", "끝남")
TODO, MAKING, TESTED, MERGED, DONE = STEPS
STAGE_STEPS = ("만드는 중", "합치는 중", "시험 중", "피드백 받는 중", "끝남")
# 일 순서(사용자 2026-12-23): 밀린 병합 → 사용자 요구 → 마일스톤. show·html이 이 순서로 묶어 보인다
ORDERS = ("병합", "요구", "마일스톤")
DEFAULT_ORDER = ORDERS[-1]
# 시안 칸: 합격이면 확정본 경로가 꼭 하나(확정본·탈락안 치우기는 dragon-shine-approved-assets)
DRAFTS = ("없음", "대기", "합격", "반려")
NO_DRAFT, DRAFT_WAIT, DRAFT_PASS, DRAFT_FAIL = DRAFTS
TITLE_MAX = 60
LOG_FILE = ".shine/board-log.jsonl"
DEFAULT_STAGES_HEADING = "중간 단계"
FEEDBACK_HERE = "지금"
NO_BOARD = "현황판이 아직 없음: board start <마일스톤> --integrate <통합 분기>"


class BoardError(Exception):
    """사용자에게 그대로 보일 이유."""


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------- 프로젝트 문서 읽기 ----------
def table_rows(body: str) -> list[list[str]]:
    """글에서 첫 표의 줄들(제목 줄·구분 줄 제외)."""
    rows: list[list[str]] = []
    for line in body.splitlines():
        if line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        elif rows:
            break
    return [row for row in rows[1:] if not re.fullmatch(r":?-+:?", row[0])]


def parse_leads(body: str) -> list[dict]:
    """대장 표: 첫 칸 "대분류 `대장 이름`", 둘째 칸 맡는 일."""
    leads = []
    for row in table_rows(body):
        cell = re.match(r"^(.+?)\s*`([^`]+)`", row[0])
        if cell:
            leads.append({"area": cell.group(1), "owner": cell.group(2), "covers": row[1] if len(row) > 1 else ""})
    return leads


def parse_stages(body: str, heading: str) -> list[dict]:
    """마일스톤 문서의 "## <heading>" 아래 표: 첫 칸 이름, 둘째 칸 무엇까지."""
    section = re.search(rf"^##\s+{re.escape(heading)}.*?$(.*?)(?=^##\s|\Z)", body, re.M | re.S)
    return [{"name": row[0], "goal": row[1] if len(row) > 1 else ""} for row in table_rows(section.group(1))] if section else []


class Project:
    """설정과 문서를 통합 분기에서 먼저 읽는다. 본체 폴더의 문서는 main 분기라 늦다."""

    def __init__(self, root: Path, fallback: dict) -> None:
        self.root, self.fallback = root, fallback

    def read(self, path: str, integrate: str) -> str:
        for ref in (f"origin/{integrate}", integrate) if integrate else ():
            shown = git(self.root, "show", f"{ref}:{path}")
            if shown.returncode == 0:
                return shown.stdout
        file = self.root / path
        return file.read_text(encoding="utf-8") if file.is_file() else ""

    def config(self, integrate: str) -> dict:
        where, config = settings.first(lambda name: self.read(name, integrate))
        return config if where else self.fallback

    def refresh(self, data: dict) -> list[str]:
        """대분류·담당·중간 단계를 문서에서 다시 읽어 자료에 옮긴다. 어긋난 것을 글로 돌려준다."""
        integrate = data["integrate"]
        config = self.config(integrate)
        if "board" not in config and data["areas"]:
            return ["통합 분기의 설정에 board 칸이 없음. 전에 읽은 대분류와 중간 단계를 그대로 씀"]
        wanted = config.get("board", {})
        notes = []
        areas = [{"area": area, "owner": owner, "covers": ""} for area, owner in wanted.get("extraAreas", {}).items()]
        if wanted.get("leads"):
            leads = parse_leads(self.read(wanted["leads"], integrate))
            if not leads:
                notes.append(f"{wanted['leads']}에서 대장 표를 읽지 못함. 전에 읽은 대분류를 그대로 씀")
                leads = [a for a in data["areas"] if a["area"] not in wanted.get("extraAreas", {})]
            areas = leads + areas
        data["areas"] = areas
        doc = data["doc"]
        steps = {stage["name"]: stage["step"] for stage in data["stages"]}
        heading = wanted.get("stages", DEFAULT_STAGES_HEADING)
        body = self.read(doc, integrate) if doc else ""
        if body:
            data["stages"] = [{**stage, "step": steps.get(stage["name"], STAGE_STEPS[0])} for stage in parse_stages(body, heading)]
        known = {a["area"] for a in areas}
        for area in sorted({i["area"] for i in data["items"]} - known) if known else []:
            ids = [i["id"] for i in data["items"] if i["area"] == area]
            notes.append(f"대장 표에 없는 대분류 '{area}' 항목 {len(ids)}개: board set {','.join(map(str, ids[:12]))} --area <새 대분류>")
        return notes


# ---------- 자료 ----------
def empty() -> dict:
    return {"milestone": "", "doc": "", "integrate": "", "updated": "", "areas": [], "stages": [], "next": 1, "items": [], "dropped": []}


def read(root: Path) -> dict | None:
    return read_json(root / BOARD_FILE)


class Edit:
    """잠근 동안 고치는 자료와 남길 기록."""

    def __init__(self, root: Path, who: str, data: dict) -> None:
        self.root, self.who, self.data = root, who, data
        self.events: list[dict] = []

    def log(self, what: str, item: dict | None = None, **more: str) -> None:
        about = {"id": item["id"], "title": item["title"]} if item else {}
        self.events.append({"time": now(), "who": self.who, "what": what, **about, **more})

    def pick(self, ids: str) -> list[dict]:
        wanted = [int(part) for part in re.findall(r"\d+", ids)]
        found = {i["id"]: i for i in self.data["items"]}
        missing = [n for n in wanted if n not in found]
        if not wanted or missing:
            raise BoardError(f"없는 번호: {', '.join(map(str, missing)) or ids}")
        return [found[n] for n in wanted]


@contextlib.contextmanager
def editing(root: Path, who: str, need_board: bool = True) -> Iterator[Edit]:
    """잠그고 읽어서 고친 뒤 한 번에 쓴다. 안에서 예외가 나면 아무것도 바뀌지 않는다."""
    path = root / BOARD_FILE
    with locked(path):
        data = read(root)
        if data is None and need_board:
            raise BoardError(NO_BOARD)
        edit = Edit(root, who, data or empty())
        before = json.dumps(edit.data, ensure_ascii=False)
        yield edit
        if json.dumps(edit.data, ensure_ascii=False) == before:
            return
        edit.data["updated"] = now()[:16]
        write_json(path, edit.data)
        with (root / LOG_FILE).open("a", encoding="utf-8") as out:
            out.writelines(json.dumps(event, ensure_ascii=False) + "\n" for event in edit.events)


def check_title(title: str) -> str:
    title = title.strip()
    if not title or len(title) > TITLE_MAX:
        raise BoardError(f"소분류 제목은 1~{TITLE_MAX}자(지금 {len(title)}자). 긴 설명은 --detail에")
    return title


def check_area(data: dict, area: str) -> str:
    known = [a["area"] for a in data["areas"]]
    if known and area not in known:
        raise BoardError(f"대분류는 {' · '.join(known)} 가운데 하나(지금 '{area}')")
    return area


def current_stage(data: dict) -> dict | None:
    return next((s for s in data["stages"] if s["step"] != STAGE_STEPS[-1]), None)


def feedback_stage(data: dict, name: str) -> str:
    """피드백이 나온 중간 단계 이름. 이름을 안 주면 지금 단계."""
    if name != FEEDBACK_HERE:
        if data["stages"] and name not in [s["name"] for s in data["stages"]]:
            raise BoardError(f"중간 단계 이름은 {' · '.join(s['name'] for s in data['stages'])} 가운데 하나")
        return name
    stage = current_stage(data)
    if not stage:
        raise BoardError("마일스톤 문서에 중간 단계 표가 없거나 모두 끝남. --feedback \"이름\"으로 적을 것")
    return stage["name"]


def order_of(item: dict) -> str:
    return item.get("order") or DEFAULT_ORDER


def draft_of(item: dict) -> dict:
    """시안 칸 {"state", "paths"}. 옛 자료에 칸이 없으면 없음."""
    draft = item.get("draft") or {}
    return {"state": draft.get("state") or NO_DRAFT, "paths": list(draft.get("paths") or [])}


# 조각(완료 조건): detail의 체크 줄 "- [ ] 글" / "- [x] 글". 조각이 다 끝나야 합쳐짐(사용자 지적 2026-12-23:
# 머리 위 버프 줄과 상태창 두 조각 중 하나만 들어왔는데 합쳐짐이 됨).
PIECE = re.compile(r"^\s*[-*]\s*\[([ xX])\]\s*(.+?)\s*$", re.MULTILINE)


def pieces_of(item: dict) -> list[tuple[bool, str]]:
    """조각 목록 (끝났나, 글)."""
    return [(mark != " ", text) for mark, text in PIECE.findall(item.get("detail", ""))]


def pieces_left(item: dict) -> tuple[int, int]:
    """(끝난 조각 수, 전체 조각 수). 조각이 없으면 (0, 0)."""
    pieces = pieces_of(item)
    return sum(done for done, _ in pieces), len(pieces)


def unfinished(item: dict) -> bool:
    done, total = pieces_left(item)
    return done < total


def find_item(data: dict, number: int) -> dict | None:
    return next((i for i in data["items"] if i["id"] == number), None)


def require(root: Path) -> dict:
    data = read(root)
    if data is None:
        raise BoardError(NO_BOARD)
    return data
