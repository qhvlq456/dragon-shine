"""현황판 점검(board audit)과 한 번호 찾기(board where). 읽기만 하고 현황판을 고치지 않는다.

2026-12-23에 실제로 난 구멍을 한 번에 본다: 분기에 구현이 있는데 '할 일', 통합 분기에 없는데 '합쳐짐',
사용자가 이미 답했는데 '결정 기다림', 하루 넘게 밀린 분기, 꼬리 없이 들어온 커밋, 시안 칸이 어긋난 항목.
"그거 됐어?"에는 `board where N`(분기·통합·main 한 줄씩)과 `board audit`으로 답한다. 쓰는 법: references/board.md 8장.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import drift
import settings
from board_data import (DONE, DRAFT_PASS, DRAFT_WAIT, LOG_FILE, MAKING, MERGED, TODO, BoardError, Project, draft_of,
                        find_item, pieces_left, require)
from board_git import ANY_NUMBER, Commit, History, log_commits, same_content, supplemented
from gitcmd import git

AUDIT_DAYS = 3  # 꼬리 검사로 거슬러 볼 날 수(--days)
SHOWN = 12  # 한 칸에 보일 줄 수
MANY_NUMBERS = 3  # 한 커밋에 번호가 이만큼 넘게 적히면 확인 후보(두 개는 짝을 이룬 일이 흔하다)
WAITING = re.compile(r"사용자[^:]*(결정|판정|답|고르|골라)|(결정|판정|답)\s*기다림")
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
MAIN_NAMES = ("main", "master")
PARTICLES = ("으로", "을", "를", "이", "가", "은", "는", "의", "로", "에", "와", "과", "도")
STOP_WORDS = {"다시", "하기", "만들기", "정하기", "에서", "그리고", "사용자", "지금", "남은", "것", "한", "같이"}
MIN_HITS = 2  # 꼬리 없는 커밋과 항목이 이만큼 낱말이 겹치면 후보
SAME_WORDS = 3  # 두 항목이 이만큼 낱말이 겹치고
SAME_RATIO = 0.6  # 짧은 쪽 낱말의 이만큼이 같으면 같은 일 후보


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


def item_words(item: dict) -> set[str]:
    return keywords(" ".join((item["title"], item["group"], item.get("detail", "")[:120])))


def branches_with(root: Path, sha: str) -> list[str]:
    """그 커밋이 들어 있는 로컬·원격(origin/…) 분기."""
    names = git(root, "branch", "--all", "--contains", sha, "--format=%(refname:short)").stdout.split()
    return [n for n in names if n != "origin" and not n.endswith("/HEAD")]


def main_ref(history: History) -> str:
    return next((history.tip(name) for name in MAIN_NAMES if history.tip(name)), "")


def is_ancestor(root: Path, sha: str, ref: str) -> bool:
    return bool(ref) and git(root, "merge-base", "--is-ancestor", sha, ref).returncode == 0


class Report:
    """칸마다 제목과 줄. 비어 있는 칸은 '없음'으로 한 줄."""

    def __init__(self) -> None:
        self.parts: list[tuple[str, list[str]]] = []

    def add(self, title: str, lines: list[str], hint: str = "") -> None:
        self.parts.append((title, lines + ([f"   → {hint}"] if lines and hint else [])))

    @staticmethod
    def counted(lines: list[str]) -> list[str]:
        return [line for line in lines if not line.startswith(("   →", "("))]

    def warnings(self) -> int:
        return sum(len(self.counted(lines)) for _, lines in self.parts)

    def text(self) -> str:
        out = []
        for title, lines in self.parts:
            body = self.counted(lines)
            out.append(f"{title} — {len(body)}건" if body else f"{title} — 없음")
            out += [f"   {line}" for line in lines if line.startswith("(")]
            out += [f"   {line}" for line in body[:SHOWN]]
            if len(body) > SHOWN:
                out.append(f"   … 외 {len(body) - SHOWN}건")
            out += [line for line in lines if line.startswith("   →")]
        return "\n".join(out)


def evidence_inside(root: Path, history: History, item: dict) -> bool:
    """'합쳐짐'의 근거가 통합 분기에 있나: 꼬리 커밋, 적어 둔 분기·커밋, 설명에 적은 커밋 번호."""
    if history.landed.get(item["id"]):
        return True
    tips = [history.tip(item["branch"]) if item["branch"] else "", item.get("tip", "")]
    if any(tip and tip in history.inside for tip in tips):
        return True
    for token in SHA.findall(item.get("detail", "")):
        full = git(root, "rev-parse", "-q", "--verify", f"{token}^{{commit}}").stdout.strip()
        if full and full in history.inside:
            return True
    return False


def added_as_merged(root: Path) -> set[int]:
    """처음 넣을 때부터 '합쳐짐'이던 번호(현황판을 만들며 옛 일을 옮겨 적은 것). 기록에 단계를 바꾼 줄이 없다."""
    path = root / LOG_FILE
    if not path.is_file():
        return set()
    changed = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line) if line.strip() else {}
        if "id" in event and ("new_step" in event or "→" in event.get("what", "")):
            changed.add(event["id"])
    return changed


def check_steps(root: Path, history: History, data: dict, report: Report) -> None:
    started, missing, imported, partly, pieces = [], [], [], [], []
    moved = added_as_merged(root)
    history.warm([i for i in data["items"] if i["step"] in (MERGED, DONE)])
    for item in data["items"]:
        if item["step"] == TODO:
            outside = history.since_added(item, history.outside.get(item["id"], []))
            tip = history.tip(item["branch"]) if item["branch"] else ""
            branch_work = tip and tip != item["start"] and tip not in history.inside
            if history.named(item) or outside or branch_work:
                where = f" ← {outside[0].line()}" if outside else ""
                started.append(f"#{item['id']} {item['title']}{where}")
        if item["step"] in (MERGED, DONE) and history.named(item):
            left = history.pending(item)
            if left:
                skip = {data["integrate"], f"origin/{data['integrate']}"}
                names = sorted({b for c in left for b in branches_with(root, c.sha) if b not in skip})
                partly.append(f"일부만 합쳐짐: #{item['id']} {item['title']} — 남은 분기 {', '.join(names[:3]) or '?'}(커밋 {len(left)}개)")
        done, total = pieces_left(item)
        if item["step"] in (MERGED, DONE) and done < total:
            pieces.append(f"조각 남음: #{item['id']} {item['title']} — {done}/{total}")
        if item["step"] == MERGED and not evidence_inside(root, history, item):
            outside = history.outside.get(item["id"], [])
            if item["id"] not in moved and not outside:
                imported.append(item["id"])
                continue
            why = f"분기에만 있음: {outside[0].line()}" if outside else "꼬리 커밋·분기·커밋 번호를 못 찾음"
            missing.append(f"#{item['id']} {item['title']} — {why}")
    report.add("① 구현 커밋이 있는데 '할 일'", started, "board sync가 올림. 안 올라가면 board where N")
    report.add(f"② '합쳐짐'인데 통합 분기({data['integrate']})에 근거 없음", missing,
               "board where N으로 보고, 아직 안 들어갔으면 board set N --step 만드는 중. sync는 단계를 내리지 않음")
    report.add("②-1 일부만 합쳐짐(같은 번호의 커밋이 다른 분기에 남음)", partly,
               "남은 분기를 합치거나 board set N --step 만드는 중. sync는 남은 커밋이 있으면 합쳐짐으로 올리지 않음")
    report.add("②-2 조각(완료 조건)이 남았는데 '합쳐짐' 이상", pieces,
               "남은 조각을 하거나 board set N --step 만드는 중. 끝난 조각은 board set N --piece-done k")
    if imported:
        listed = " ".join(f"#{n}" for n in imported[:30]) + (f" 외 {len(imported) - 30}개" if len(imported) > 30 else "")
        report.parts[-3][1].insert(0, f"(넣을 때부터 '합쳐짐'인 옛 항목 {len(imported)}개는 근거를 못 찾아도 세지 않음: {listed})")


def decision_lines(project: Project, data: dict) -> list[str]:
    config = project.config(data["integrate"])
    path = config.get("board", {}).get("decisions") or config.get("tidy", {}).get("decisions", "")
    return project.read(path, data["integrate"]).splitlines() if path else []


def check_waiting(project: Project, data: dict, report: Report) -> None:
    lines = decision_lines(project, data)
    if not lines:
        report.add("③ 결정 기다림인데 결정 문서에 답이 있음(결정 문서 설정 없음: 건너뜀)", [])
        return
    found = []
    for item in data["items"]:
        if item["step"] == DONE or not WAITING.search(item.get("blocked", "")):
            continue
        answer = next((line for line in lines if str(item["id"]) in ANY_NUMBER.findall(line)), "")
        if answer:
            found.append(f"#{item['id']} {item['title']} ⛔ {item['blocked'][:40]} ← 결정: {answer.strip()[:80]}")
    report.add("③ ⛔ 결정 기다림인데 결정 문서에 그 번호가 있음", found,
               "답이 맞으면 같은 턴에 board set N --blocked \"\" 와 맡은 대장에게 전달")


def numbers_in(root: Path, ref: str, branch: str) -> list[int]:
    commits = log_commits(root, f"{ref}..refs/heads/{branch}", "--grep=현황판")
    return sorted({n for c in commits for n in c.numbers})


def check_drift(root: Path, report: Report) -> None:
    found = drift.behind(root, every=True)
    ref = settings.tip_ref(root, settings.integrate(root))
    late_ones = [b for b in found if b.late]
    with ThreadPoolExecutor(drift.WORKERS) as pool:
        numbers_of = list(pool.map(lambda b: numbers_in(root, ref, b.branch), late_ones))
    late = [b.text() + (" — " + " ".join(f"#{n}" for n in numbers[:12]) if numbers else " — 꼬리 번호 없음")
            for b, numbers in zip(late_ones, numbers_of)]
    days, most = drift.limits(root)
    report.add(f"④ 통합에서 밀린 분기(한도 {days}일·{most}커밋, 설정 drift)", late,
               "그 분기를 합치거나 묶음에 올리기 전에는 새 일을 멈춤. 통합 분기만 보고 '안 됐다'고 답하지 않음")
    report.add("④-1 내용은 통합에 들어 있음·정리 후보(커밋 번호만 다름)", [b.text() for b in found if b.landed],
               "밀림으로 세지 않음. 지우기는 dragon-shine-session-tidy로(사용자 승인)")


def check_tails(root: Path, history: History, data: dict, days: int, report: Report) -> None:
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    commits = log_commits(root, history.base, "--branches", "--no-merges", f"--since={since}")
    filled = supplemented(commits)
    open_items = [i for i in data["items"] if i["step"] in (TODO, MAKING)]
    words = {i["id"]: item_words(i) for i in open_items}
    said_none, bare, many = [], [], []
    for commit in commits:
        if commit.says_none:
            named = [n for n in ANY_NUMBER.findall(commit.body) if find_item(data, int(n))]
            if named:
                said_none.append(f"{commit.line()} — 꼬리 '없음'인데 #{' #'.join(dict.fromkeys(named))}")
        elif not commit.tailed and not commit.docs_only and not any(commit.sha.startswith(s) for s in filled):
            named = [f"#{n}" for n in dict.fromkeys(ANY_NUMBER.findall(commit.body)) if find_item(data, int(n))]
            text = commit.subject + " " + commit.body[:200]
            scored = sorted(((sum(w in text for w in words[i["id"]]), i["id"]) for i in open_items), reverse=True)
            guess = named[:3] or [f"#{n}" for score, n in scored[:2] if score >= MIN_HITS]
            bare.append(f"{commit.line()}" + (f" — 후보 {' '.join(guess)}" if guess else ""))
        if len(commit.numbers) > MANY_NUMBERS:
            many.append(f"{commit.line()} — #{' #'.join(map(str, commit.numbers))}")
    report.add(f"⑤-1 꼬리 '현황판: 없음'인데 본문에 번호(최근 {days}일)", said_none, "맞으면 다음 커밋에 `현황판 보충: <커밋> #N`")
    report.add(f"⑤-2 꼬리 없이 들어온 커밋(최근 {days}일)", bare, "후보가 맞으면 `현황판 보충: <커밋> #N`, 없는 일이면 board add")
    report.add(f"⑤-3 한 커밋에 번호 {MANY_NUMBERS}개 넘게", many, "번호마다 정말 그 커밋으로 끝났는지 board where N")


def draft_problem(root: Path, integrate: str, item: dict) -> str:
    draft = draft_of(item)
    if draft["state"] == DRAFT_PASS:
        if item["step"] in (MERGED, DONE) and not item.get("match"):
            return "합격했는데 대조 없음(실제 화면과 확정본 나란히 캡처나 값 파일:줄을 --match로)"
        if len(draft["paths"]) != 1:
            return f"합격인데 확정본 경로가 {len(draft['paths'])}개(하나여야 함)"
        path = draft["paths"][0]
        here = (root / path).exists() or git(root, "cat-file", "-e", f"{integrate}:{path}").returncode == 0
        return "" if here else f"합격 확정본이 없음: {path}"
    if draft["state"] == DRAFT_WAIT and not draft["paths"]:
        return "시안 대기인데 시안 경로가 없음"
    return ""


def check_drafts(root: Path, data: dict, report: Report) -> None:
    found = []
    for item in data["items"]:
        problem = draft_problem(root, data["integrate"], item)
        if problem:
            found.append(f"#{item['id']} {item['title']} — {problem}")
    report.add("⑥ 시안 칸", found, "board set N --draft 합격 --draft-path <확정본>, 정리는 dragon-shine-approved-assets")


def check_same(data: dict, report: Report) -> None:
    open_items = [i for i in data["items"] if i["step"] != DONE]
    words = [(i, keywords(i["title"])) for i in open_items]
    pairs = []
    for n, (left, a) in enumerate(words):
        for right, b in words[n + 1:]:
            shared = a & b
            if len(shared) >= SAME_WORDS and len(shared) >= SAME_RATIO * min(len(a), len(b)):
                pairs.append(f"#{left['id']} {left['title']} ≈ #{right['id']} {right['title']}")
    report.add("⑦ 같은 일을 두 번호로 적은 후보", pairs, "같으면 board drop M --reason \"#N에 합침\"")


def audit(project: Project, days: int = AUDIT_DAYS) -> Report:
    data = require(project.root)
    history = History(project.root, data["integrate"])
    if not history.base:
        raise BoardError("통합 분기를 찾지 못함")
    report = Report()
    check_steps(project.root, history, data, report)
    check_waiting(project, data, report)
    check_drift(project.root, report)
    check_tails(project.root, history, data, days, report)
    check_drafts(project.root, data, report)
    check_same(data, report)
    return report


def cmd_audit(project: Project, args: argparse.Namespace) -> int:
    data = require(project.root)
    report = audit(project, args.days)
    print(f"[현황판 점검] {data['milestone']} · 통합 {data['integrate']} · {dt.date.today().isoformat()}")
    print(report.text())
    print(f"합계: 확인할 것 {report.warnings()}건. 끝남은 사람만 올림(--approved)")
    return 0


# ---------- 한 번호 ----------
def tail_commits(root: Path, history: History, number: int) -> list[Commit]:
    commits = log_commits(root, "--branches", history.base, "--grep=현황판")
    return [c for c in commits if number in c.numbers]


@dataclass
class Place:
    commit: Commit
    inside: str  # "있음" · "내용 들어 있음(커밋 번호 다름)" · "없음"
    on_main: bool
    branches: list[str]

    def text(self) -> str:
        shown = ", ".join(self.branches[:6]) + (" 외" if len(self.branches) > 6 else "")
        return f"{self.commit.line()}\n     분기: {shown or '없음'} · 통합 {self.inside} · main {'있음' if self.on_main else '없음'}"


def place(root: Path, history: History, commit: Commit, integrate: str, main: str) -> Place:
    inside = "있음" if commit.sha in history.inside else "내용 들어 있음(커밋 번호 다름)" if same_content(root, commit, history.base) else "없음"
    branches = [b for b in branches_with(root, commit.sha) if b not in (integrate, f"origin/{integrate}")]
    return Place(commit, inside, is_ancestor(root, commit.sha, main), branches)


def cmd_where(project: Project, args: argparse.Namespace) -> int:
    root = project.root
    data = require(root)
    number = int(args.number)
    item = find_item(data, number)
    dropped = next((i for i in data["dropped"] if i["id"] == number), None)
    history = History(root, data["integrate"])
    if not history.base:
        raise BoardError("통합 분기를 찾지 못함")
    if item:
        print(f"#{number} {item['title']} — 현황판 단계 {item['step']}" + (f" ⛔ {item['blocked']}" if item["blocked"] else ""))
    else:
        print(f"#{number} " + (f"뺀 항목: {dropped['title']} — {dropped['reason']}" if dropped else "현황판에 없는 번호"))
    main = main_ref(history)
    tails = tail_commits(root, history, number)
    loose = [c for c in log_commits(root, "--branches", history.base, f"--grep=#{number}", "-n", "40")
             if str(number) in ANY_NUMBER.findall(c.body) and number not in c.numbers][:5]
    places = [place(root, history, c, data["integrate"], main) for c in tails[:8] + loose]
    for spot in places:
        print("  " + ("" if spot.commit in tails else "(꼬리 아닌 본문에만 번호) ") + spot.text())
    if len(tails) > 8:
        print(f"  … 꼬리 커밋 {len(tails) - 8}개 더")
    waiting = 0
    branch = item["branch"] if item else ""
    if branch:
        tip = history.tip(branch)
        waiting = len(git(root, "rev-list", f"{history.base}..{tip}").stdout.split()) if tip and tip not in history.inside else 0
        state = "없음(지웠거나 아직 안 만듦)" if not tip else f"통합에 안 들어간 커밋 {waiting}개" if waiting else "통합 있음"
        print(f"  적어 둔 분기 {branch}: {state}")
    if not places and not waiting and item and item["step"] in (MERGED, DONE):
        print(f"판정: 커밋 기록 없음 — 현황판은 '{item['step']}'(꼬리 규칙 전에 넣은 항목이면 근거는 문서·사람 판정뿐)")
    else:
        print("판정: " + verdict(places, branch if waiting else ""))
    if loose:
        print("  꼬리 없는 커밋은 다음 커밋 본문에 `현황판 보충: <커밋> #N`으로 채울 것")
    return 0


def verdict(places: list[Place], open_branch: str) -> str:
    """"그거 됐어?"에 줄 한 줄. 통합 밖에 남은 관련 커밋이 하나라도 있으면 다 들어갔다고 하지 않는다."""
    if not places and not open_branch:
        return "관련 커밋 없음 — 아직 시작 안 했거나 꼬리를 빠뜨림(board audit ⑤)"
    out = [p for p in places if p.inside == "없음"]
    names = sorted({b for p in out for b in p.branches} | ({open_branch} if open_branch else set()))
    where_out = ", ".join(names[:4]) or "분기 없음"
    if not out and not open_branch:
        return "main까지 들어감" if all(p.on_main for p in places) else "통합 분기에 들어감(main은 아직)"
    if len(out) == len(places):
        return f"분기에만 있음({where_out}) — 통합에 아직 안 들어감"
    return f"일부만 통합에 들어감 — 통합 밖에 남은 것: {where_out}. 다 됐다고 답하지 않음"
