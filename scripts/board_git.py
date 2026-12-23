"""현황판이 git을 읽는 곳: 커밋 꼬리 `현황판: #N`, 통합 분기·묶음 시험 기록으로 단계 올리기(board sync).

꼬리 모양(프로젝트 push 검사와 같음): `현황판: #26 #27`, 항목이 없는 일은 `현황판: 없음`,
빠뜨린 커밋을 나중 커밋에서 채우는 `현황판 보충: <커밋> <커밋> #N`.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import batch
import settings
from board_data import DONE, MAKING, MERGED, STEPS, TESTED, Edit, Project, editing, read, unfinished
from drift import WORKERS
from gitcmd import git

MENTION = re.compile(r"현황판\s*:?\s*((?:#\d+[\s,·]*)+)")  # 커밋 본문 "현황판: #26 #27" = 그 항목이 이 커밋으로 들어감
NONE_TAIL = re.compile(r"현황판\s*:\s*없음")
SUPPLEMENT = re.compile(r"^현황판 보충:\s*((?:[0-9a-f]{7,40}\s+)+)", re.M)
ANY_NUMBER = re.compile(r"(?<![\w&])#(\d+)\b")
DOC_ONLY = re.compile(r"^(docs/|[^/]+\.md$)")
LOG_FORMAT = "--format=%x1e%H%x1f%cs%x1f%s%x1f%B%x1d"


@dataclass(frozen=True)
class Commit:
    sha: str
    day: str
    subject: str
    body: str
    files: tuple[str, ...]

    @property
    def numbers(self) -> list[int]:
        """꼬리에 적은 번호들(겹침 없이, 적은 순서)."""
        found = [int(n) for tail in MENTION.finditer(self.body) for n in re.findall(r"#(\d+)", tail.group(1))]
        return list(dict.fromkeys(found))

    @property
    def says_none(self) -> bool:
        return bool(NONE_TAIL.search(self.body)) and not self.numbers

    @property
    def tailed(self) -> bool:
        return bool(self.numbers) or self.says_none

    @property
    def docs_only(self) -> bool:
        return only_docs(list(self.files))

    def line(self) -> str:
        return f"{self.sha[:8]} {self.day[5:]} {self.subject[:70]}"


def only_docs(names: list[str]) -> bool:
    """바뀐 파일이 모두 문서(docs/ 아래, 맨 위 .md)인가. 목록이 없는 병합 커밋은 문서만이 아니다."""
    return bool(names) and all(DOC_ONLY.match(name) for name in names)


def same_content(root: Path, commit: Commit, ref: str) -> bool:
    """커밋이 바꾼 파일이 ref 끝에서 모두 같은 내용인가(커밋 번호는 달라도 내용이 들어갔나)."""
    files = list(commit.files)
    return bool(files) and git(root, "diff", "--quiet", commit.sha, ref, "--", *files).returncode == 0


def patch_ids(root: Path, *args: str) -> set[str]:
    patch = git(root, *args, binary=True).stdout
    found = git(root, "patch-id", "--stable", stdin=patch, binary=True).stdout.decode()
    return {line.split()[0] for line in found.splitlines() if line.strip()}


def same_patch(root: Path, commit: Commit, ref: str) -> bool:
    """같은 패치(patch-id)가 커밋 날 뒤 ref에 있나. 바꾼 파일만 보아 빠르다(git cherry는 기록 전체를 본다)."""
    files = list(commit.files)
    if not files:
        return False
    own = patch_ids(root, "show", "--no-color", commit.sha)
    return bool(own) and own <= patch_ids(root, "log", "-p", "--no-merges", "--no-color", f"--since={commit.day} 00:00", ref, "--", *files)


def log_commits(root: Path, *revs: str) -> list[Commit]:
    """git log 결과를 커밋 목록으로(바뀐 파일 이름 포함)."""
    commits = []
    for entry in git(root, "-c", "core.quotepath=false", "log", *revs, "--name-only", LOG_FORMAT).stdout.split("\x1e"):
        head, _, names = entry.partition("\x1d")
        parts = head.strip("\n").split("\x1f", 3)
        if len(parts) == 4:
            commits.append(Commit(parts[0].strip(), parts[1], parts[2], parts[3], tuple(n for n in names.splitlines() if n.strip())))
    return commits


def supplemented(commits: list[Commit]) -> set[str]:
    """`현황판 보충:` 줄이 채워 준 커밋 앞자리들."""
    return {sha for c in commits for found in SUPPLEMENT.findall(c.body) for sha in found.split()}


class History:
    """통합 분기·로컬 분기·묶음 시험 기록을 한 번 읽어 두고, 항목 하나의 단계를 답한다."""

    def __init__(self, root: Path, integrate: str) -> None:
        self.root = root
        listed = git(root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes/origin").stdout
        self.refs = dict(line.split() for line in listed.splitlines() if len(line.split()) == 2)
        self.base = self.tip(integrate, "refs/remotes/origin/", "refs/heads/") if integrate else ""
        self.landed: dict[int, list[Commit]] = {}  # 통합 분기 안, 꼬리에 번호를 적은 일 커밋(문서만 바꾼 것 빼고)
        self.outside: dict[int, list[Commit]] = {}  # 통합 분기 밖(로컬·원격 분기)에만 있는 같은 커밋
        self.equal: dict[str, bool] = {}  # 통합 분기 밖 커밋의 내용이 통합 분기 끝에 이미 있나(캐시)
        self.inside: set[str] = set()
        if not self.base:
            return
        for commit in log_commits(root, self.base, "--grep=현황판"):
            if not commit.docs_only:  # 결정·스펙 문서만 바꾼 커밋은 일이 들어간 것이 아니다(#199)
                for number in commit.numbers:
                    self.landed.setdefault(number, []).append(commit)
        for commit in log_commits(root, "--branches", "--remotes=origin", f"^{self.base}", "--grep=현황판"):
            if not commit.docs_only:
                for number in commit.numbers:
                    self.outside.setdefault(number, []).append(commit)
        self.inside = set(git(root, "rev-list", self.base).stdout.split())
        self.own_line = set(git(root, "rev-list", "--first-parent", self.base).stdout.split())
        passed = [sha for sha in batch.passed_commits(root) if sha not in self.inside]
        self.tested = {commit for sha in passed for commit in git(root, "rev-list", sha, f"^{self.base}").stdout.split()}

    def tip(self, branch: str, *order: str) -> str:
        return next((self.refs[place + branch] for place in order or ("refs/heads/", "refs/remotes/origin/") if place + branch in self.refs), "")

    @staticmethod
    def since_added(item: dict, commits: list[Commit]) -> list[Commit]:
        """항목을 넣은 날 뒤의 커밋만(지난 마일스톤의 같은 번호와 섞이지 않게)."""
        return [c for c in commits if c.day >= item.get("added", "9999")]

    def named(self, item: dict) -> bool:
        """통합 분기의 커밋이 꼬리에 이 항목 번호를 적었나."""
        return bool(self.since_added(item, self.landed.get(item["id"], [])))

    def landed_content(self, commit: Commit) -> bool:
        """커밋 번호는 달라도 바꾼 파일이 통합 분기 끝에서 같은 내용인가(cherry-pick·다시 쓴 병합)."""
        if commit.sha not in self.equal:  # 파일이 같으면 바로, 뒤에 더 고쳐졌으면 같은 패치가 그날 뒤 통합 분기에 있나
            self.equal[commit.sha] = same_content(self.root, commit, self.base) or same_patch(self.root, commit, self.base)
        return self.equal[commit.sha]

    def warm(self, items: list[dict]) -> None:
        """통합에 꼬리가 있는 번호의 밖 커밋 내용 비교를 미리 나눠 돌린다(한 커밋씩이면 몇 분)."""
        todo = {c.sha: c for item in items if self.named(item)
                for c in self.since_added(item, self.outside.get(item["id"], [])) if c.sha not in self.equal}
        with ThreadPoolExecutor(WORKERS) as pool:
            for sha, same in zip(todo, pool.map(self.landed_content, todo.values())):
                self.equal[sha] = same

    def pending(self, item: dict) -> list[Commit]:
        """이 번호를 꼬리에 적었는데 아직 통합 분기에 없는 커밋(내용이 이미 들어간 것은 뺌)."""
        found = self.since_added(item, self.outside.get(item["id"], []))
        return [c for c in found if not self.landed_content(c)]

    def named_outside(self, item: dict) -> str:
        """통합 분기 밖에만 있는 꼬리 커밋이 보여 주는 단계(시험 통과·만드는 중). 없으면 빈 글."""
        found = self.since_added(item, self.outside.get(item["id"], []))
        if not found:
            return ""
        return TESTED if any(c.sha in self.tested for c in found) else MAKING

    def step(self, item: dict) -> str:
        """항목에 적힌 분기가 보여 주는 단계. 알 수 없으면 빈 글. 통합 분기 밖에서 본 커밋은 item["tip"]에 적어 둔다."""
        if not item["branch"]:
            return ""
        tip = self.tip(item["branch"])
        if tip and tip not in self.inside:
            item["tip"] = tip
            return TESTED if tip in self.tested else MAKING
        if item["tip"]:  # 전에 본 일이 이제 통합 분기 안에 있나(분기를 지운 뒤에도 적어 둔 커밋으로 본다)
            return MERGED if (tip or item["tip"]) in self.inside else ""
        # 시작한 뒤 본 적 없이 바로 합쳐진 일. 통합 분기를 따라가기만 한 빈 분기는 아니다.
        return MERGED if tip and tip != item["start"] and tip not in self.own_line else ""

    def best(self, item: dict) -> str:
        """git이 보여 주는 가장 앞선 단계. 같은 번호의 꼬리 커밋 가운데 일부만 통합 분기에 들어왔으면
        (남은 커밋이 다른 분기에 있으면) 합쳐짐으로 올리지 않는다(2026-12-23: 그림 1커밋만 들어와 합쳐짐이 된 일)."""
        left = self.pending(item) if self.named(item) else []  # 내용 비교는 통합에 꼬리가 있는 번호만(느림)
        if self.named(item) and not left:
            found = [MERGED]
        else:
            found = [s for s in (self.step(item), self.named_outside(item)) if s and not (left and s == MERGED)]
        best = max(found, key=STEPS.index) if found else ""
        return MAKING if best == MERGED and unfinished(item) else best  # 안 끝난 조각이 있으면 합쳐짐이 아님


def watch_branch(root: Path, item: dict, branch: str) -> None:
    """지금 커밋을 적어 둔다. 갓 만든 빈 분기를 '합쳐짐'으로 잘못 보지 않으려면 그 뒤의 커밋만 세야 한다."""
    if branch != item["branch"]:
        item.update(branch=branch, start=History(root, "").tip(branch), tip="")


def follow_integrate(edit: Edit, lines: list[str]) -> None:
    data = edit.data
    current = settings.integrate(edit.root, data["integrate"])
    if current and current != data["integrate"]:
        edit.log(f"통합 분기 바뀜: {data['integrate']} → {current}", None)
        lines.append(f"통합 분기를 {current}로 고침(전에 적힌 {data['integrate'] or '없음'})")
        data["integrate"] = current


def sync(project: Project, fetch: bool = True) -> list[str]:
    """단계를 올리기만 한다. 끝남은 사람만 올리고, 내리는 것은 audit이 알려 주면 사람이 판단한다."""
    root = project.root
    if read(root) is None:
        return []
    if fetch:
        git(root, "fetch", "-q", "origin")
    lines: list[str] = []
    with editing(root, "sync") as edit:
        follow_integrate(edit, lines)
        notes = project.refresh(edit.data)
        history = History(root, edit.data["integrate"])
        if not history.base:
            return notes + ["통합 분기를 찾지 못해 단계를 올리지 않음"]
        history.warm([i for i in edit.data["items"] if i["step"] not in (MERGED, DONE)])
        for item in edit.data["items"]:
            if item["step"] in (MERGED, DONE):
                continue
            step = history.best(item)
            if step and STEPS.index(step) > STEPS.index(item["step"]):
                edit.log(f"{item['step']} → {step}", item)
                lines.append(f"#{item['id']} {item['title']}: {item['step']} → {step}")
                item["step"] = step
    return lines + notes
