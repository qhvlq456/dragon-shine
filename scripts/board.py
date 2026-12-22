"""개발 현황판(shine.py board). 진행 중인 마일스톤의 할 일은 이 자료 하나가 원본이다.

자료: 저장소 본체의 `.shine/board.json`(git 밖), 모든 변경 기록 `.shine/board-log.jsonl`(덧붙이기만).
대분류·담당 대장과 중간 단계의 이름·수는 프로젝트 문서의 표에서 읽는다(아래 parse_leads·parse_stages).
쓰는 법: references/board.md
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import re
from pathlib import Path
from typing import Iterator

import batch
import board_html
from gitcmd import git
from shine_files import locked, shared_root, write_json

STEPS = ("할 일", "만드는 중", "시험 통과", "합쳐짐", "끝남")
TODO, MAKING, TESTED, MERGED, DONE = STEPS
STAGE_STEPS = ("만드는 중", "합치는 중", "시험 중", "피드백 받는 중", "끝남")
TITLE_MAX = 60
BOARD_FILE = ".shine/board.json"
LOG_FILE = ".shine/board-log.jsonl"
DEFAULT_STAGES_HEADING = "중간 단계"
FEEDBACK_HERE = "지금"
BAR_CELLS = 20
NO_BOARD = "현황판이 아직 없음: board start <마일스톤> --integrate <통합 분기>"
MENTION = re.compile(r"현황판\s*:?\s*((?:#\d+[\s,·]*)+)")  # 커밋 본문 "현황판: #26 #27" = 그 항목이 이 커밋으로 들어감
STALE_DAYS = 3
STALE_LOOKBACK_DAYS = 14  # 항목을 넣기 전에 이미 들어간 일도 찾도록
STALE_TOP = 3
STALE_MIN_HITS = 2
PARTICLES = ("으로", "을", "를", "이", "가", "은", "는", "의", "로", "에", "와", "과", "도")
STOP_WORDS = {"다시", "하기", "만들기", "정하기", "에서", "그리고", "사용자", "지금", "남은", "것", "한", "같이"}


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

    def __init__(self, root: Path, config_names: tuple[str, ...], fallback: dict) -> None:
        self.root, self.config_names, self.fallback = root, config_names, fallback

    def read(self, path: str, integrate: str) -> str:
        for ref in (f"origin/{integrate}", integrate) if integrate else ():
            shown = git(self.root, "show", f"{ref}:{path}")
            if shown.returncode == 0:
                return shown.stdout
        file = self.root / path
        return file.read_text(encoding="utf-8") if file.is_file() else ""

    def config(self, integrate: str) -> dict:
        for name in self.config_names:
            body = self.read(name, integrate)
            if body:
                return json.loads(body)
        return self.fallback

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
    path = root / BOARD_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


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


# ---------- 분기로 단계 올리기 ----------
DOC_ONLY = re.compile(r"^(docs/|[^/]+\.md$)")


def only_docs(names: list[str]) -> bool:
    """바뀐 파일이 모두 문서(docs/ 아래, 맨 위 .md)인가. 목록이 없는 병합 커밋은 문서만이 아니다."""
    return bool(names) and all(DOC_ONLY.match(name) for name in names)


class History:
    """통합 분기와 묶음 시험 기록을 한 번 읽어 두고, 커밋 하나의 단계를 답한다."""

    def __init__(self, root: Path, integrate: str) -> None:
        listed = git(root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes/origin").stdout
        self.refs = dict(line.split() for line in listed.splitlines())
        self.base = self.tip(integrate, "refs/remotes/origin/", "refs/heads/") if integrate else ""
        self.mentioned: dict[int, str] = {}
        if not self.base:
            return
        for entry in git(root, "log", self.base, "--grep=현황판", "--name-only", "--format=%x1e%cs%x1f%B%x1d").stdout.split("\x1e"):
            head, _, names = entry.partition("\x1d")
            day, _, body = head.strip().partition("\x1f")
            if only_docs(names.split()):
                continue  # 결정·스펙 문서만 바꾼 커밋은 일이 들어간 것이 아니다(#199)
            for found in MENTION.finditer(body):
                for number in re.findall(r"#(\d+)", found.group(1)):
                    self.mentioned[int(number)] = max(day, self.mentioned.get(int(number), ""))
        self.inside = set(git(root, "rev-list", self.base).stdout.split())
        self.own_line = set(git(root, "rev-list", "--first-parent", self.base).stdout.split())
        passed = [sha for sha in batch.passed_commits(root) if sha not in self.inside]
        self.tested = {commit for sha in passed for commit in git(root, "rev-list", sha, f"^{self.base}").stdout.split()}

    def tip(self, branch: str, *order: str) -> str:
        return next((self.refs[place + branch] for place in order or ("refs/heads/", "refs/remotes/origin/") if place + branch in self.refs), "")

    def named(self, item: dict) -> bool:
        """통합 분기의 커밋이 "현황판: #번호"로 이 항목을 적었나(항목을 넣은 날 뒤의 커밋만: 지난 마일스톤 번호와 섞이지 않게)."""
        return self.mentioned.get(item["id"], "") >= item.get("added", "9999")

    def step(self, item: dict) -> str:
        """git이 보여 주는 단계. 알 수 없으면 빈 글. 통합 분기 밖에서 본 커밋은 item["tip"]에 적어 둔다."""
        tip = self.tip(item["branch"])
        if tip and tip not in self.inside:
            item["tip"] = tip
            return TESTED if tip in self.tested else MAKING
        if item["tip"]:  # 전에 본 일이 이제 통합 분기 안에 있나(분기를 지운 뒤에도 적어 둔 커밋으로 본다)
            return MERGED if (tip or item["tip"]) in self.inside else ""
        # 시작한 뒤 본 적 없이 바로 합쳐진 일. 통합 분기를 따라가기만 한 빈 분기는 아니다.
        return MERGED if tip and tip != item["start"] and tip not in self.own_line else ""


def watch_branch(root: Path, item: dict, branch: str) -> None:
    """지금 커밋을 적어 둔다. 갓 만든 빈 분기를 '합쳐짐'으로 잘못 보지 않으려면 그 뒤의 커밋만 세야 한다."""
    if branch != item["branch"]:
        item.update(branch=branch, start=History(root, "").tip(branch), tip="")


def sync(project: Project, fetch: bool = True) -> list[str]:
    root = project.root
    if read(root) is None:
        return []
    if fetch:
        git(root, "fetch", "-q", "origin")
    lines = []
    with editing(root, "sync") as edit:
        data = edit.data
        import settings  # settings가 board를 읽는다: 서로 부르므로 여기서
        now = settings.integrate(root, data["integrate"])
        if now and now != data["integrate"]:
            edit.log(f"통합 분기 바뀜: {data['integrate']} → {now}", None)
            lines.append(f"통합 분기를 {now}로 고침(전에 적힌 {data['integrate'] or '없음'})")
            data["integrate"] = now
        notes = project.refresh(data)
        history = History(root, data["integrate"])
        if not history.base:
            return notes + ["통합 분기를 찾지 못해 단계를 올리지 않음"]
        for item in data["items"]:
            if item["step"] in (MERGED, DONE) or not (item["branch"] or history.named(item)):
                continue
            step = MERGED if history.named(item) else history.step(item)
            if step and STEPS.index(step) > STEPS.index(item["step"]):
                edit.log(f"{item['step']} → {step}", item)
                lines.append(f"#{item['id']} {item['title']}: {item['step']} → {step}")
                item["step"] = step
    return lines + notes


# ---------- 오래 멈춘 항목 ----------
def keywords(text: str) -> set[str]:
    words = set()
    for word in re.findall(r"[0-9A-Za-z가-힣]{2,}", text):
        for tail in PARTICLES:
            if word.endswith(tail) and len(word) - len(tail) >= 2:
                word = word[: -len(tail)]
                break
        if word not in STOP_WORDS:
            words.add(word)
    return words


def cmd_stale(project: Project, args: argparse.Namespace) -> int:
    """할 일·만드는 중에 오래 있는 항목마다 통합 분기에서 비슷한 커밋을 찾아 후보로 보인다. 판정은 읽는 사람(AI)이 한다."""
    data = read(project.root)
    if data is None:
        raise BoardError(NO_BOARD)
    history = History(project.root, data["integrate"])
    if not history.base:
        raise BoardError("통합 분기를 찾지 못함")
    cutoff = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()
    waiting = [i for i in data["items"] if i["step"] in (TODO, MAKING) and i.get("added", "") <= cutoff]
    if not waiting:
        print(f"{args.days}일 넘게 멈춘 항목 없음")
        return 0
    oldest = min(i.get("added", "") or cutoff for i in waiting)
    since = (dt.date.fromisoformat(oldest) - dt.timedelta(days=STALE_LOOKBACK_DAYS)).isoformat()
    subjects = git(project.root, "log", history.base, f"--since={since}", "--no-merges", "--format=%h %cs %s").stdout.splitlines()
    for item in waiting:
        words = keywords(" ".join((item["title"], item["group"], item.get("detail", "")[:120])))
        scored = sorted(((sum(w in line for w in words), line) for line in subjects), key=lambda pair: -pair[0])
        hits = [line for score, line in scored[:STALE_TOP] if score >= STALE_MIN_HITS]
        print(f"#{item['id']} {item['title']} ({item['step']}, {item.get('added', '?')}부터)")
        print("\n".join(f"   후보 {line[:100]}" for line in hits) or "   후보 없음")
    print("맞으면: board set N --step 합쳐짐 --detail \"<커밋>\". 다음부터는 커밋 본문에 \"현황판: #N\"")
    return 0


# ---------- 명령 ----------
def read_detail(args: argparse.Namespace) -> str:
    parts = [args.detail.strip()] if args.detail else []
    if args.detail_file:
        path = Path(args.detail_file)
        if not path.is_file():
            raise BoardError(f"--detail-file 없음: {args.detail_file}")
        parts.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)


def apply_fields(edit: Edit, item: dict, args: argparse.Namespace) -> None:
    """add·set이 함께 쓰는 칸 채우기. 안 준 옵션은 건드리지 않는다."""
    for key in ("owner", "blocked"):
        value = getattr(args, key)
        if value is not None:
            item[key] = value.strip()
    if args.detail is not None or args.detail_file:
        item["detail"] = read_detail(args)
    if args.file is not None:
        item["files"] = [f.strip() for f in args.file if f.strip()]
    if args.feedback is not None:
        item["feedback"] = feedback_stage(edit.data, args.feedback) if args.feedback else ""
    if args.branch is not None:
        watch_branch(edit.root, item, args.branch.strip())
    if args.step == DONE and not (args.approved or "").strip():
        raise BoardError('"끝남"은 사용자 승인이 있어야 함: --approved "사용자 날짜, 원문"')
    if args.step:
        item["step"] = args.step
        item["approved"] = (args.approved or "").strip() if args.step == DONE else ""
        if args.step == DONE:
            item["blocked"] = ""


def cmd_add(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        data = edit.data
        area, group, title = check_area(data, args.area.strip()), args.group.strip(), check_title(args.title)
        same = next((i for i in data["items"] if (i["area"], i["group"], i["title"]) == (area, group, title)), None)
        if same:
            print(f"이미 있음: #{same['id']} {title}")
            return 0
        item = {"id": data["next"], "area": area, "group": group, "title": title, "step": TODO, "owner": "", "blocked": "",
                "branch": "", "start": "", "tip": "", "detail": "", "files": [], "feedback": "", "approved": "", "added": now()[:10]}
        apply_fields(edit, item, args)
        data["next"] += 1
        data["items"].append(item)
        edit.log("넣음", item, area=area)
    print(f"#{item['id']} 넣음: {area} › {group} › {title}")
    return 0


def cmd_set(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        for item in edit.pick(args.ids):
            old = dict(item)
            if args.area is not None:
                item["area"] = check_area(edit.data, args.area.strip())
            if args.group is not None:
                item["group"] = args.group.strip()
            if args.title is not None:
                item["title"] = check_title(args.title)
            apply_fields(edit, item, args)
            changed = {key: item[key] for key in item if item[key] != old[key] and key not in ("start", "tip")}
            if changed:
                edit.log("고침", item, **{f"new_{key}": value for key, value in changed.items()})
            print(f"#{item['id']} {item['title']} — {item['step']}" + ("" if changed else " (바뀐 것 없음)"))
    return 0


def cmd_drop(project: Project, args: argparse.Namespace) -> int:
    reason = args.reason.strip()
    if not reason:
        raise BoardError("뺄 때는 이유가 필요함: --reason \"왜\"")
    with editing(project.root, args.who) as edit:
        for item in edit.pick(args.ids):
            edit.data["items"].remove(item)
            edit.data["dropped"].append({**item, "reason": reason, "droppedBy": args.who, "droppedAt": now()[:16]})
            edit.log("뺌", item, reason=reason)
            print(f"#{item['id']} 뺌: {item['title']} — {reason}")
    return 0


def cmd_stage(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        project.refresh(edit.data)
        stage = next((s for s in edit.data["stages"] if s["name"] == args.name), None)
        if not stage:
            names = " · ".join(s["name"] for s in edit.data["stages"])
            raise BoardError(f"중간 단계는 {names} 가운데 하나" if names else f"{edit.data['doc']}에 중간 단계 표가 없음")
        edit.log(f"중간 단계 {stage['name']}: {stage['step']} → {args.step}")
        stage["step"] = args.step
    print(stage_line(edit.data))
    return 0


def cmd_start(project: Project, args: argparse.Namespace, docs: dict[str, str]) -> int:
    if args.milestone not in docs:
        raise BoardError(f"로드맵에 없는 마일스톤: {args.milestone}")
    with editing(project.root, args.who, need_board=False) as edit:
        data = edit.data
        if data["milestone"] and data["milestone"] != args.milestone:
            raise BoardError(f"{data['milestone']}이 아직 열려 있음. 먼저 board close")
        config = project.config(args.integrate)
        data.update(milestone=args.milestone, doc=docs[args.milestone], integrate=args.integrate or config.get("batch", {}).get("integrate", ""))
        notes = project.refresh(data)
        edit.log(f"{args.milestone} 시작")
    print(f"{args.milestone} 현황판: 대분류 {len(data['areas'])}개 · 중간 단계 {len(data['stages'])}개 · 넘어온 항목 {len(data['items'])}개")
    print("\n".join(f"[확인] {note}" for note in notes), end="\n" if notes else "")
    return 0


EXPORT_HEAD = "<!-- board close가 쓴 부분 -->"


def export_text(data: dict) -> str:
    """끝난 항목과 뺀 항목을 마일스톤 문서 형식(Phase·완료 조건·항목)으로."""
    done = [i for i in data["items"] if i["step"] == DONE]
    lines = [EXPORT_HEAD]
    for number, area in enumerate(dict.fromkeys(i["area"] for i in done), start=1):
        lines += ["", f"## Phase {number} — {area}", "완료 조건: 아래 항목이 모두 사용자 승인을 받음."]
        for item in (i for i in done if i["area"] == area):
            origin = f" (피드백: {item['feedback']})" if item["feedback"] else ""
            lines.append(f"- ✅ [{item['group']}] {item['title']}{origin} — 왜: {item['approved']}")
    if data["dropped"]:
        lines += ["", "## 뺀 항목"]
        lines += [f"- {i['area']} › {i['group']} › {i['title']} — {i['reason']} ({i['droppedAt'][:10]})" for i in data["dropped"]]
    return "\n".join(lines) + "\n"


def cmd_close(project: Project, args: argparse.Namespace, docs_root: Path) -> int:
    """끝난 것은 문서로 남기고 현황판에서 비운다. 안 끝난 것은 남아 다음 마일스톤으로 넘어간다."""
    with editing(project.root, args.who) as edit:
        data = edit.data
        if not data["milestone"]:
            raise BoardError("열린 마일스톤이 없음")
        left = [i for i in data["items"] if i["step"] != DONE]
        if left and not args.carry:
            listed = "\n".join(f"  #{i['id']} {i['title']} — {i['step']}" for i in left[:20])
            raise BoardError(f"안 끝난 항목 {len(left)}개. 끝내거나 빼거나, 다음 마일스톤으로 넘기려면 --carry\n{listed}")
        doc = docs_root / data["doc"]
        if not doc.is_file():
            raise BoardError(f"문서 없음: {doc}(문서를 고칠 워크트리에서 부를 것)")
        kept = doc.read_text(encoding="utf-8").split(EXPORT_HEAD)[0].rstrip()
        doc.write_text(kept + "\n\n" + export_text(data), encoding="utf-8", newline="\n")
        write_json(project.root / BOARD_FILE.replace(".json", f"-{data['milestone']}.json"), data)
        edit.log(f"{data['milestone']} 끝", None, carried=str(len(left)))
        print(f"{data['milestone']} 기록: {doc} · 다음으로 넘긴 항목 {len(left)}개. 문서를 커밋할 것")
        data.update(milestone="", doc="", stages=[], dropped=[], items=left)
    return 0


# ---------- 보기 ----------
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


def item_line(item: dict) -> str:
    line = f"#{item['id']} {item['title']} — {item['step']}"
    line += f" [피드백 · {item['feedback']}]" if item["feedback"] else ""
    return line + (f" ⛔ {item['blocked']}" if item["blocked"] else "")


def areas_in_order(data: dict) -> list[str]:
    return list(dict.fromkeys([a["area"] for a in data["areas"]] + [i["area"] for i in data["items"]]))


def show(root: Path, data: dict, only: str = "", owner: str = "") -> None:
    owners = {a["area"]: a["owner"] for a in data["areas"]}
    items = data["items"]
    print(f"[{data['milestone'] or '마일스톤 없음'} 현황판] 끝남 {sum(i['step'] == DONE for i in items)}/{len(items)} · 갱신 {data['updated']}")
    print(f"  {counts(items)}")
    if data["stages"]:
        print(f"  {stage_line(data)}")
    for area in areas_in_order(data):
        mine = [i for i in items if i["area"] == area and (not owner or owner == (i["owner"] or owners.get(area)))]
        if (only and only != area) or not mine:
            continue
        print(f"\n{area} {bar(mine)} {sum(i['step'] == DONE for i in mine)}/{len(mine)}  ({owners.get(area, '담당 없음')})")
        for group in dict.fromkeys(i["group"] for i in mine):
            print(f"  {group}")
            for item in (i for i in mine if i["group"] == group):
                print(f"    {item_line(item)}")


def cmd_show(project: Project, args: argparse.Namespace) -> int:
    data = read(project.root)
    if data is None:
        raise BoardError(NO_BOARD)
    if args.target.isdigit():
        item = next((i for i in data["items"] if i["id"] == int(args.target)), None)
        if not item:
            raise BoardError(f"없는 번호: {args.target}")
        print(f"{item['area']} › {item['group']}\n{item_line(item)}")
        print("\n".join(text for text in [f"분기: {item['branch']}" if item["branch"] else "", item["detail"], *item["files"]] if text))
        return 0
    show(project.root, data, args.target, args.owner)
    return 0


def add_parser(sub: argparse._SubParsersAction) -> None:
    board = sub.add_parser("board", help="개발 현황판(대·중·소 분류)")
    actions = board.add_subparsers(dest="action", required=True)

    def fields(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--step", choices=STEPS)
        parser.add_argument("--approved", help="끝남으로 올릴 때: 사용자가 승인한 날짜와 말")
        parser.add_argument("--branch", help="이 일이 들어가는 분기. sync가 이것으로 단계를 올린다")
        parser.add_argument("--blocked", help="막힌 이유 한 줄(풀리면 빈 글)")
        parser.add_argument("--detail", help="누르면 보이는 설명(마크다운): 무엇을·왜·추천안과 대안")
        parser.add_argument("--detail-file", default="")
        parser.add_argument("--file", action="append", help="그림(png)·html 경로(프로젝트 기준), 여러 번")
        parser.add_argument("--feedback", nargs="?", const=FEEDBACK_HERE, help="중간 단계에서 나온 사용자 피드백. 이름을 안 주면 지금 단계")
        parser.add_argument("--owner", help="대분류 담당과 다른 대장이 맡을 때만")

    add = actions.add_parser("add")
    add.add_argument("area", help="대분류")
    add.add_argument("group", help="중분류")
    add.add_argument("title", help="소분류 한 줄")
    fields(add)
    change = actions.add_parser("set")
    change.add_argument("ids", help="번호(여러 개는 3,5,8)")
    change.add_argument("--area")
    change.add_argument("--group")
    change.add_argument("--title")
    fields(change)
    drop = actions.add_parser("drop")
    drop.add_argument("ids")
    drop.add_argument("--reason", default="")
    view = actions.add_parser("show")
    view.add_argument("target", nargs="?", default="", help="대분류 이름이나 항목 번호")
    view.add_argument("--owner", default="", help="이 대장 것만")
    update = actions.add_parser("sync")
    update.add_argument("--no-fetch", action="store_true")
    stage = actions.add_parser("stage")
    stage.add_argument("name")
    stage.add_argument("--step", choices=STAGE_STEPS, required=True)
    start = actions.add_parser("start")
    start.add_argument("milestone")
    start.add_argument("--integrate", default="", help="통합 분기(기본: 설정 batch.integrate)")
    page = actions.add_parser("html", help="현황판을 html 한 장으로(.shine/board.html, 바뀔 때마다 저절로 다시 씀)")
    page.add_argument("--out", default="", help="다른 곳에 쓸 때만")
    stale = actions.add_parser("stale", help="오래 멈춘 할 일·만드는 중 항목과 비슷한 커밋 후보")
    stale.add_argument("--days", type=int, default=STALE_DAYS)
    close = actions.add_parser("close")
    close.add_argument("--carry", action="store_true", help="안 끝난 항목을 다음 마일스톤으로 넘김")
    for parser in (add, change, drop, stage, start, close):
        parser.add_argument("--who", default="", help="고치는 사람(대장 이름). 기록에 남는다")


def refresh_html(project: Project) -> None:
    data = read(project.root)
    if data is not None:
        board_html.write(project.root, data)


def run(args: argparse.Namespace, root: Path, config_names: tuple[str, ...], config: dict, docs: dict[str, str]) -> int:
    project = Project(shared_root(root), config_names, config)
    try:
        if args.action == "start":
            return cmd_start(project, args, docs)
        if args.action == "close":
            return cmd_close(project, args, root)
        if args.action == "html":
            data = read(project.root)
            if data is None:
                raise BoardError(NO_BOARD)
            print(board_html.write(project.root, data, Path(args.out) if args.out else None))
            return 0
        if args.action == "sync":
            lines = sync(project, fetch=not args.no_fetch)
            refresh_html(project)
            print("\n".join(lines) or "현황판: 바뀐 단계 없음")
            return 0
        code = {"add": cmd_add, "set": cmd_set, "drop": cmd_drop, "show": cmd_show, "stage": cmd_stage, "stale": cmd_stale}[args.action](project, args)
        if args.action not in ("show", "stale"):
            refresh_html(project)
        return code
    except (BoardError, TimeoutError) as error:
        print(f"✗ {error}")
        return 1
