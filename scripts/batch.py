"""묶음 검증: 올라온 분기들을 최신 통합 분기 위에 합쳐 에디터 한 번으로 시험한다(crew.py pool submit).

결과를 기다리는 세션 가운데 하나가 빈 자리를 잡아, 그때까지 올라온 것을 한 묶음으로 돌린다.
빈 자리가 또 있으면 그다음 올라온 것은 다른 세션이 그 자리에서 동시에 돌린다(자리마다 묶음 하나).
합침 → 새로 고침·컴파일 → 굽기(필요할 때) → 전체 EditMode → 실패한 분기만 빼고 실패했던 시험만 다시 → PlayMode(실패면 같은 방식으로 가림).
설정 batch.areaMode가 "changed"면 바뀐 파일이 닿은 분야(batch.areas)와 공통만 돈다(분야 밖 파일·통합 검증이면 전체).
결과 커밋은 refs/heads/batch/<올린 이들>에 남는다(같은 이름이 있으면 -2, -3). push는 하지 않는다.
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol

import heavy
import pool_files
import quick
import shine_files
from gitcmd import clipped, content_key, must, patient

KEEP_REFS = 6
RESULT_NAME_TRIES = 50
KEEP_PASSED = 200
OUTSIDE_SHOWN = 3  # 전체가 된 이유로 보일 분야 밖 파일 수
KEEP_HISTORY = 30  # 사람마다 남기는 지난 결과 수
CLEAN_KEEP = ("Library", "Temp", "Logs", "UserSettings")


@dataclass
class Submission:
    who: str
    branch: str
    sha: str
    filters: list[str] = field(default_factory=list)
    playmode: list[str] = field(default_factory=list)
    bake: bool = False


@dataclass
class TestRow:
    name: str
    status: str
    seconds: float
    message: str = ""


@dataclass
class Outcome:
    status: str  # 통과 · 실패 · 충돌 · 오류 · 멈춤 · 미룸(줄로 되돌아가 다음 묶음에서 돎)
    note: str = ""
    failures: list[tuple[str, str]] = field(default_factory=list)
    ref: str = ""
    total: int = 0
    stage: str = ""  # 떨어진 단계: 합치기 · 컴파일·굽기 · EditMode · PlayMode


@dataclass
class Scope:
    """분야 스위치(batch.areaMode)를 켠 묶음이 돈 범위. areas가 None이면 전체이고 why가 그 이유."""
    areas: list[str] | None
    why: str = ""

    def line(self) -> str:
        if self.areas is None:
            return f"전체 돎({self.why})"
        return f"분야만 돎({'·'.join([*self.areas, '공통'])}): 전체 통과 기록 아님(통합 뒤 전체 시험에서 나머지 분야를 봄)"


class Editor(Protocol):
    """묶음이 에디터에 시키는 일. 문제가 있으면 글(실패 이유)이나 None(시험을 못 돌림)을 돌려준다."""

    def prepare(self) -> str | None: ...
    def bake(self, codes: list[str]) -> str | None: ...
    def run_tests(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[TestRow] | None: ...
    def run_playmode(self, name: str) -> list[TestRow] | None: ...


# ---------- 올리기·결과 ----------
def batch_dir(root: Path, *parts: str) -> Path:
    return pool_files.folder(root, "batch", *parts)


def stalled_path(root: Path, sha: str) -> Path:
    return batch_dir(root, "stalled", f"{sha}.json")


def mark_stalled(root: Path, subs: list[Submission], reason: str) -> None:
    """에디터를 멈추게 한 묶음의 커밋에 표시를 남긴다: 같은 커밋을 또 올리면 또 멈추므로 put이 거절한다(2026-12-24)."""
    together = [sub.who for sub in subs]
    for sub in subs:
        shine_files.write_json(stalled_path(root, sub.sha), {"who": sub.who, "branch": sub.branch, "reason": reason,
                                                              "together": together, "at": datetime.now().isoformat(timespec="seconds")})


def stalled_reason(root: Path, sub: Submission) -> str | None:
    path = stalled_path(root, sub.sha)
    data = read_sub(path) if path.exists() else None
    if not data:
        return None
    others = [who for who in data.get("together", []) if who != sub.who]
    return (f"이 커밋({sub.sha[:8]})은 에디터 멈춤으로 끝났음({data.get('reason', '')}). 고친 새 커밋으로 올릴 것"
            + (f". {', '.join(others)}와 같이 돈 묶음이었으니 내 탓이 아니면 메인에 알리고 --stalled-ok로 다시" if others else ""))


def put(root: Path, sub: Submission, stalled_ok: bool = False) -> tuple[bool, str]:
    """올린다. 같은 이름이 같은 분기를 또 올리면 새 커밋으로 바꾼다. 무엇이 바뀌었는지 말로 돌려준다(#196).
    아직 돌지 않은 다른 분기가 있으면 지우지 않고 올리지도 않는다(False). 받지 않은 앞 결과도 지우지 않는다.
    에디터를 멈추게 한 커밋은 stalled_ok 없이는 다시 받지 않는다."""
    stalled = stalled_reason(root, sub)
    if stalled and not stalled_ok:
        return False, stalled
    if stalled:
        stalled_path(root, sub.sha).unlink(missing_ok=True)
    name = pool_files.file_of(sub.who)
    inbox = batch_dir(root, "inbox", name)
    waiting = json.loads(inbox.read_text(encoding="utf-8")) if inbox.exists() else None
    if waiting and waiting["branch"] != sub.branch:
        return False, (f"아직 돌지 않은 {waiting['branch']} {waiting['sha'][:8]}가 있음. "
                       "두 분기를 한 분기로 합쳐 올리거나, 그것이 끝난 뒤 올릴 것")
    said = []
    if waiting and waiting["sha"] != sub.sha:
        said.append(f"아직 돌지 않은 {waiting['sha'][:8]}를 새 커밋으로 바꿈")
    for result in unclaimed(root, sub.who):
        if result["sha"] != sub.sha:
            said.append(f"앞서 올린 {result['sha'][:8]}의 결과({result['status']})를 아직 받지 않음(지우지 않고 남겨 둠)")
    for slot, names in running(root).items():
        if Path(name).stem in names:
            said.append(f"{slot}에서 도는 앞 묶음도 그대로 끝까지 돌고 결과는 따로 남음")
    shine_files.write_json(inbox, asdict(sub))
    return True, " · ".join(said)


def running(root: Path) -> dict[str, list[str]]:
    """자리마다 거기서 도는 세션 이름."""
    found: dict[str, list[str]] = {}
    for path in sorted(batch_dir(root, "running").glob("*/*.json")):
        found.setdefault(path.parent.name, []).append(path.stem)
    return found


def key(data: dict) -> tuple[str, str]:
    """같은 요청인지 가리는 열쇠: 분기와 커밋."""
    return data["branch"], data["sha"]


def read_sub(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # 그사이 옮겨졌다


def ready(root: Path) -> list[Path]:
    """지금 돌릴 수 있는 것(올라온 차례). 같은 이름의 앞선 것이 아직 돌면 그 결과와 섞이므로 끝날 때까지 남겨 둔다.
    같은 분기·같은 커밋이 이미 돌고 있으면 겹쳐 돌리지 않고 남겨 둔다: 그것이 끝날 때 결과를 나눠 받는다(finish)."""
    busy = {name for names in running(root).values() for name in names}
    doing = {key(data) for path in batch_dir(root, "running").glob("*/*.json") if (data := read_sub(path))}
    found = [p for p in batch_dir(root, "inbox").glob("*.json") if p.stem not in busy and (data := read_sub(p)) and key(data) not in doing]
    return sorted(found, key=lambda p: p.stat().st_mtime)


def unique(subs: list[Submission]) -> tuple[list[Submission], dict[str, str]]:
    """같은 분기·같은 커밋은 한 번만 돌린다. (돌릴 것, 따라가는 이름 → 대신 도는 이름)"""
    runs: dict[tuple[str, str], Submission] = {}
    riders = {}
    for sub in subs:
        first = runs.setdefault(key(asdict(sub)), sub)
        if first is not sub:
            riders[sub.who] = first.who
    return list(runs.values()), riders


def collect(root: Path, slot: str) -> list[Submission]:
    """돌릴 수 있는 것을 모두 가져와 그 자리에서 '도는 중'으로 옮긴다. 진행자 잠금을 쥐고 부른다."""
    subs = []
    folder = batch_dir(root, "running", slot)
    folder.mkdir(parents=True, exist_ok=True)
    for path in ready(root):
        os.replace(path, folder / path.name)
        subs.append(Submission(**json.loads((folder / path.name).read_text(encoding="utf-8"))))
    return subs


def recover(root: Path) -> None:
    """돌리던 프로그램이 죽은 묶음을 다시 올린 것으로 되돌린다(그사이 새로 올린 것이 우선). 진행자 잠금을 쥐고 부른다."""
    for slot in running(root):
        if alive(root, slot):
            continue
        for path in batch_dir(root, "running", slot).glob("*.json"):
            back = batch_dir(root, "inbox", path.name)
            back.parent.mkdir(parents=True, exist_ok=True)
            if back.exists():
                path.unlink()
            else:
                os.replace(path, back)


def passed_commits(root: Path) -> list[str]:
    """묶음 시험을 통과한 커밋(오래된 것부터). 현황판이 '시험 통과'로 올릴 때 본다."""
    path = batch_dir(root, "passed-commits.json")
    return json.loads(path.read_text(encoding="utf-8"))["commits"] if path.exists() else []


def defer(root: Path, slot: str, sub: Submission) -> None:
    """돌리지 않고 줄로 되돌린다(결과를 남기지 않아 올린 쪽은 그대로 기다린다). 그사이 새로 올린 것이 있으면 그것이 우선."""
    here = batch_dir(root, "running", slot, pool_files.file_of(sub.who))
    back = batch_dir(root, "inbox", here.name)
    if back.exists() or not here.exists():
        here.unlink(missing_ok=True)
        return
    back.parent.mkdir(parents=True, exist_ok=True)
    os.replace(here, back)


def finish(root: Path, slot: str, sub: Submission, outcome: Outcome) -> None:
    if outcome.status == "미룸":
        return defer(root, slot, sub)
    if outcome.status == "통과":
        path = batch_dir(root, "passed-commits.json")
        with shine_files.locked(path):
            commits = [sha for sha in passed_commits(root) if sha != sub.sha] + [sub.sha]
            shine_files.write_json(path, {"commits": commits[-KEEP_PASSED:]})
    put_result(root, sub.who, sub.sha, outcome)
    remember(root, sub, outcome)
    batch_dir(root, "running", slot, pool_files.file_of(sub.who)).unlink(missing_ok=True)
    # 도는 동안 같은 분기·같은 커밋을 또 올렸으면(끊긴 뒤 다시 올림·다른 이름) 다시 돌리지 않고 이 결과를 준다
    for path in batch_dir(root, "inbox").glob("*.json"):
        data = read_sub(path)
        if not data or key(data) != key(asdict(sub)):
            continue
        if path.name != pool_files.file_of(sub.who):
            put_result(root, data["who"], sub.sha, outcome)
            remember(root, Submission(**data), outcome)
        path.unlink(missing_ok=True)


def history_path(root: Path, who: str) -> Path:
    return batch_dir(root, "history", pool_files.file_of(who))


def history(root: Path, who: str) -> list[dict]:
    """지난 결과(오래된 것부터). 다음 실행이 덮어쓰지 않는다."""
    path = history_path(root, who)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def remember(root: Path, sub: Submission, outcome: Outcome) -> None:
    """결과를 사람마다 쌓아 둔다: 떨어진 시험의 실패 문구와 단계까지(done 파일은 읽으면 지워지고 다음 실행이 덮어쓴다)."""
    path = history_path(root, sub.who)
    with shine_files.locked(path):
        rows = history(root, sub.who) + [{"at": datetime.now().isoformat(timespec="seconds"), "branch": sub.branch, "sha": sub.sha, **asdict(outcome)}]
        shine_files.write_json(path, rows[-KEEP_HISTORY:])


def done_path(root: Path, who: str, sha: str) -> Path:
    """결과는 사람·커밋마다 따로 둔다(#196: 한 사람에 한 파일이면 같은 사람의 다음 묶음 결과가 앞 결과를 말없이 덮어,
    앞 결과를 기다리던 쪽이 끝까지 받지 못했다)."""
    return batch_dir(root, "done", Path(pool_files.file_of(who)).stem, f"{sha}.json")


STALE_SECONDS = 600  # 옛 자리 결과가 이만큼 안 받혔으면 받을 사람이 없는 것


def put_result(root: Path, who: str, sha: str, outcome: Outcome) -> None:
    """결과를 남긴다. 옛 자리(사람마다 한 파일)가 비었거나 거기 결과가 STALE_SECONDS 넘게 안 받힌 것이면 거기에도 쓴다
    (기다리는 명령은 몇 초 안에 받아 가니, 오래 남은 것은 받을 사람이 없는 것 — 그대로 두면 옛 코드로 기다리는 명령이 끝나지 않았다): 고치기 전에 떠서 기다리는 프로그램이 받게."""
    data = {"sha": sha, **asdict(outcome)}
    shine_files.write_json(done_path(root, who, sha), data)
    old = batch_dir(root, "done", pool_files.file_of(who))
    if not old.exists() or time.time() - old.stat().st_mtime > STALE_SECONDS:
        shine_files.write_json(old, data)


def unclaimed(root: Path, who: str) -> list[dict]:
    """아직 받지 않은 결과들(옛 모양의 한 파일 결과도 포함)."""
    name = pool_files.file_of(who)
    paths = sorted(batch_dir(root, "done", Path(name).stem).glob("*.json")) + [batch_dir(root, "done", name)]
    found = {}
    for p in paths:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            found.setdefault(data["sha"], data)
    return list(found.values())


def take_result(root: Path, who: str, sha: str) -> Outcome | None:
    path = done_path(root, who, sha)
    if not path.exists():
        path = batch_dir(root, "done", pool_files.file_of(who))  # 고치기 전에 남은 옛 모양
        if not path.is_file() or json.loads(path.read_text(encoding="utf-8"))["sha"] != sha:
            return None
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("sha")
    path.unlink()
    old = batch_dir(root, "done", pool_files.file_of(who))
    if old.is_file() and json.loads(old.read_text(encoding="utf-8"))["sha"] == sha:
        old.unlink()
    data["failures"] = [tuple(f) for f in data["failures"]]
    return Outcome(**data)


def leader_lock(root: Path) -> Path:
    """자리를 잡고 올라온 것을 가져가는 동안만 쥔다. 시험이 도는 동안은 run_lock."""
    return batch_dir(root, "leader.lock")


def run_lock(root: Path, slot: str) -> Path:
    return batch_dir(root, "running", f"{slot}.lock")


def alive(root: Path, slot: str) -> bool:
    """그 자리의 묶음을 돌리는 프로그램이 살아 있는가."""
    with shine_files.hold(run_lock(root, slot)) as free:
        return not free


# ---------- 같은 내용은 다시 돌리지 않기 ----------
def passed_path(root: Path) -> Path:
    return batch_dir(root, "passed.json")


def read_passed(root: Path) -> dict:
    path = passed_path(root)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def remember_passed(root: Path, key: str, total: int) -> None:
    with shine_files.locked(passed_path(root)):
        passed = read_passed(root)
        passed[key] = {"at": datetime.now().isoformat(timespec="minutes"), "total": total}
        shine_files.write_json(passed_path(root), dict(list(passed.items())[-KEEP_PASSED:]))


def full_key(tree: Path, commit: str, config: dict) -> str:
    return content_key(tree, commit, config.get("testedPaths", []))


def remember_full(root: Path, tree: Path, commit: str, config: dict, total: int) -> None:
    """에디터 전체 시험(순수 시험이 뺀 것 포함)이 그 커밋 내용으로 통과했다."""
    remember_passed(root, full_key(tree, commit, config), total)


def full_passed(root: Path, tree: Path, commit: str, config: dict) -> dict | None:
    """그 커밋 내용(testedPaths)의 전체 통과 기록. 문서만 다른 커밋도 같은 기록이다."""
    return read_passed(root).get(full_key(tree, commit, config))


# ---------- 누구 것인지 ----------
def changed_files(tree: Path, base: str, sub: Submission) -> set[str]:
    return {line for line in patient(tree, "diff", "--name-only", f"{base}...{sub.sha}").stdout.splitlines() if line}


def in_pattern(path: str, pattern: str) -> bool:
    """'/'로 끝나면 그 폴더 아래 전부, 아니면 파일 이름 무늬."""
    return path.startswith(pattern) if pattern.endswith("/") else fnmatch.fnmatch(path, pattern)


def areas_of(path: str, areas: dict) -> list[str]:
    """그 파일이 속한 분야 이름들(설정 areas의 paths). 없으면 빈 목록."""
    return [name for name, area in areas.items() if any(in_pattern(path, pattern) for pattern in area.get("paths", []))]


def score(name: str, message: str, sub: Submission, files: set[str]) -> int:
    """실패한 시험이 이 분기 것일 가능성. 필터가 맞음 > 시험 파일을 고침 > 실패 글에 고친 파일이 나옴."""
    points = 4 if any(f.lower() in name.lower() for f in sub.filters + sub.playmode) else 0
    words = set(re.split(r"[.(\s]", name))
    points += 2 if any(Path(f).stem in words for f in files if f.endswith(".cs")) else 0
    points += 1 if any(Path(f).name in message for f in files) else 0
    return points


def blame(name: str, message: str, subs: list[Submission], files: dict[str, set[str]]) -> str | None:
    """가장 그럴듯한 분기 하나. 없거나 같은 점수가 둘이면 None."""
    ranked = sorted(((score(name, message, s, files[s.who]), s.who) for s in subs), reverse=True)
    if not ranked or ranked[0][0] == 0 or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][1]


# ---------- 한 묶음 ----------
class Batch:
    def __init__(self, root: Path, tree: Path, base: str, editor: Editor, config: dict, step: Callable, say: Callable[[str], None],
                 pure: Callable[[str], str | None] | None = None) -> None:
        self.root, self.tree, self.editor, self.config, self.step, self.say = root, tree, editor, config, step, say
        self.pure = pure
        self.base = must(tree, "rev-parse", f"{base}^{{commit}}")
        self.out: dict[str, Outcome] = {}
        self.note: list[str] = []
        self.own: dict[str, list[str]] = {}  # 한 분기에만 해당하는 메모: 그 분기 결과에만 붙인다
        self.scope: Scope | None = None  # None이면 분야 스위치가 꺼져 예전처럼 전체

    def wipe(self) -> None:
        """커밋 안 된 것을 모두 지운다(에디터가 쓰는 폴더는 남김)."""
        must(self.tree, "reset", "-q", "--hard")
        must(self.tree, "clean", "-qfd", *(arg for name in CLEAN_KEEP for arg in ("-e", name)))

    def merge(self, subs: list[Submission], drop_conflicts: bool) -> list[Submission]:
        """통합 분기에서 새로 시작해 차례로 합친다. 충돌 난 분기는 빼고 돌려보낸다."""
        self.wipe()
        must(self.tree, "checkout", "-q", "--detach", self.base, undo=self.wipe)
        merged = []
        self.rebake = False
        binaries: dict[str, str] = {}  # 이진 파일 → 먼저 합친 분기
        for sub in subs:
            if drop_conflicts and self.same_binary(sub, binaries):
                continue
            done = patient(self.tree, "merge", "-q", "--no-ff", "-m", f"합침(묶음): {sub.branch}", sub.sha, undo=self.wipe)
            if done.returncode == 0:
                merged.append(sub)
                continue
            files = must(self.tree, "diff", "--name-only", "--diff-filter=U").splitlines()
            if files and self.config.get("bake") and self.keep_generated(files):
                merged.append(sub)
                continue
            self.wipe()
            if not drop_conflicts:
                continue
            if files:
                self.out[sub.who] = Outcome("충돌", f"최신 통합 분기를 합치고 다시 올릴 것. 충돌: {', '.join(files[:8])}", stage="합치기")
            else:
                self.out[sub.who] = Outcome("오류", f"합치지 못함. 그대로 다시 올릴 것: {clipped(done.stderr, 300)}", stage="합치기")
        return merged

    def same_binary(self, sub: Submission, binaries: dict[str, str]) -> bool:
        """앞서 합친 분기와 같은 이진 파일(xlsx 등)을 바꿨으면 이 분기를 다음 묶음으로 미룬다. 미뤘는지.
        2026-12-24: 같은 xlsx를 두 분기가 같이 바꿔 합치기에서 둘 다 세 번 멈췄다. 앞 분기는 그대로 돈다."""
        numstat = patient(self.tree, "diff", "--numstat", self.base, sub.sha).stdout.splitlines()  # 없는 커밋이면 합치기가 이유를 말한다
        mine = [line.split("\t", 2)[2] for line in numstat if line.startswith("-\t-\t")]
        both = [path for path in mine if path in binaries]
        if both:
            front = ", ".join(dict.fromkeys(binaries[path] for path in both))
            self.out[sub.who] = Outcome("미룸", f"{front}와 같은 이진 파일을 바꿈: {', '.join(both[:5])}. 다음 묶음으로 미룸"
                                        "(앞 분기가 통합에 들어가면 통합 분기를 합쳐 다시 올릴 것)", stage="합치기")
            return True
        binaries.update({path: sub.who for path in mine})
        return False

    def keep_generated(self, files: list[str]) -> bool:
        """구운 파일끼리만 부딪혔으면 앞쪽 것을 두고 다시 굽는다(손으로 합치지 않음). 원본이 하나라도 있으면 False."""
        if not all(any(fnmatch.fnmatch(f, pattern) for pattern in self.config.get("generated", [])) for f in files):
            return False
        for path in files:
            if patient(self.tree, "checkout", "--ours", "--", path).returncode == 0:
                must(self.tree, "add", "--", path)
            else:
                must(self.tree, "rm", "-q", "--", path)
        must(self.tree, "commit", "-q", "--no-edit")
        self.rebake = True
        self.note.append(f"구운 파일 {len(files)}개가 부딪혀 다시 구움")
        return True

    def commit_generated(self, baked: bool) -> None:
        """에디터가 만든 파일을 묶음 커밋에 넣는다. 굽지 않았으면 새 .meta만."""
        ignore = self.config.get("generatedIgnore", [])
        paths = []
        for line in patient(self.tree, "status", "--porcelain", "-uall").stdout.splitlines():
            path = line[3:].strip('"')
            fresh_meta = line.startswith("??") and path.endswith(".meta")
            if (baked or fresh_meta) and not any(fnmatch.fnmatch(path, pattern) for pattern in ignore):
                paths.append(path)
        if not paths:
            return
        must(self.tree, "add", "-A", "--pathspec-from-file=-", stdin="\n".join(paths))
        must(self.tree, "commit", "-qm", "묶음 생성물: 에디터가 만든 " + ("씬·프리팹·.meta" if baked else ".meta") + "\n\n현황판: 없음")
        self.note.append(f"생성물 {len(paths)}개 포함")

    def bakes(self, subs: list[Submission]) -> bool:
        return (self.rebake or any(s.bake for s in subs)) and bool(self.config.get("bake"))

    def build(self, subs: list[Submission]) -> str | None:
        """합친 코드를 에디터에 올리고 필요하면 굽고, 시험 직전에 돌릴 코드를 돌린다. 실패면 이유."""
        problem = self.editor.prepare()
        if problem:
            return problem
        baked = self.bakes(subs)
        if baked:
            problem = self.editor.bake(self.config["bake"])
            if problem:
                return problem
        before = self.config.get("beforeTests")
        if before:  # 굽지 않는 묶음도 시험 직전에 한 번(예: 캐시에서 온 낡은 생성물 맞추기)
            problem = self.editor.bake(before)
            if problem:
                return problem
        self.commit_generated(baked)
        return None

    def build_with_pure(self, subs: list[Submission], merged: str) -> str | None:
        """합친 내용의 순수 시험 목록이 없으면 에디터가 굽는 동안 에디터 밖에서 순수 시험을 같이 돌린다(2026-12-18).
        분기마다 통과한 목록은 합친 내용과 지문이 달라 쓸 수 없어, 없으면 에디터가 순수 시험까지 다 돌았다."""
        if not self.pure or quick.covered(self.root, self.tree, merged, self.config) is not None:
            return self.build(subs)
        with ThreadPoolExecutor(max_workers=1) as side:
            pending = side.submit(self.pure, merged)
            problem = self.build(subs)
            try:
                failed = pending.result()
            except Exception as error:  # 순수 시험이 못 돌아도 에디터가 전부 돌면 된다
                failed = f"돌리지 못함: {error}"
        if failed:
            self.note.append("합친 커밋의 유니티 없는 시험이 통과하지 않아 에디터가 전부 돌림: " + failed.strip().splitlines()[0][:200])
        return problem

    def failures(self, rows: list[TestRow]) -> list[tuple[str, str]]:
        return [(r.name, r.message) for r in rows if r.status == "Failed"]

    def retry(self, subs: list[Submission], names: list[str], play: list[str] | None = None) -> list[tuple[str, str]] | None:
        """남은 분기만 다시 합쳐 실패했던 시험과 그 분기들의 필터만 돌린다. play를 주면 EditMode 대신 그 PlayMode 시험만.
        None이면 시험 자체를 못 돌림."""
        self.say(f"[묶음] {', '.join(s.who for s in subs)}만 합쳐 다시 확인")
        if len(self.merge(subs, drop_conflicts=False)) != len(subs):
            return None
        problem = self.build(subs)
        if problem:
            return [("컴파일·굽기", problem)]
        if play:
            return self.play_rows(play)
        if not names:
            return []
        rows = self.run([re.escape(n) for n in names] + [f for s in subs for f in s.filters])
        return None if rows is None else self.failures(rows)

    def play_rows(self, names: list[str]) -> list[tuple[str, str]]:
        """PlayMode 시험을 이름마다 돌려 실패만 모은다. 결과가 없으면 "돌지 않음"."""
        failed = []
        for name in names:
            with self.step("시험"):
                rows = self.editor.run_playmode(name)
            failed += [(name, "돌지 않음")] if not rows else self.failures(rows)
        return failed

    def run(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[TestRow] | None:
        with self.step("시험"):
            return self.editor.run_tests(groups, skip) if skip else self.editor.run_tests(groups)

    def drop(self, subs: list[Submission], failed: list[tuple[str, str]], names: list[str],
             play: list[str] | None = None) -> list[Submission] | None:
        """실패를 만든 분기를 찾아 빼고 남은 분기를 돌려준다. 못 찾으면 None(결과는 부른 쪽이 적는다).
        play를 주면 PlayMode 실패: 그 시험만 다시 돌고, 다시 도는 횟수는 실린 분기 수까지(오래 걸림)."""
        files = {s.who: changed_files(self.tree, self.base, s) for s in subs}
        stage = "PlayMode" if play else "컴파일·굽기" if any(name == "컴파일·굽기" for name, _ in failed) else "EditMode"
        blamed = {blame(n, m, subs, files) for n, m in failed} - {None}
        order = sorted(subs, key=lambda s: -sum(score(n, m, s, files[s.who]) for n, m in failed))
        tries = [blamed] if blamed else []
        tries += [{s.who} for s in order if {s.who} != blamed]
        limit, ran = (len(subs) if play else len(tries)), 0
        found = None
        for out in tries:
            rest = [s for s in subs if s.who not in out]
            if not rest:
                continue
            if ran >= limit:
                break
            ran += 1
            if self.retry(rest, names, play) != []:
                continue
            for who in out:
                mine = [f for f in failed if len(out) == 1 or blame(*f, subs, files) in (who, None)]
                self.out[who] = Outcome("실패", "이 분기를 빼면 통과함", mine, stage=stage)
            self.note.append(f"뺀 분기: {', '.join(sorted(out))}. 남은 것은 실패했던 시험만 다시 확인")
            found = rest
            break
        if play and ran:
            self.note.append(f"PlayMode 실패를 가리려고 {ran}번 다시 돎")
        return found

    def settle(self, subs: list[Submission], failed: list[tuple[str, str]], names: list[str]) -> list[Submission]:
        """실패를 만든 분기를 찾아 빼고 남은 분기를 돌려준다. 못 찾으면 모두 실패."""
        rest = self.drop(subs, failed, names)
        if rest is not None:
            return rest
        stage = "컴파일·굽기" if any(name == "컴파일·굽기" for name, _ in failed) else "EditMode"
        alone = len(subs) == 1
        note = "" if alone else "누구 것인지 가리지 못함(통합 분기에 원래 있던 실패이거나 여러 분기가 같이 만든 실패)"
        if not read_passed(self.root).get(content_key(self.tree, self.base, self.config.get("testedPaths", []))):
            note += (" " if note else "") + "통합 분기만의 전체 통과 기록은 없음"
        for sub in subs:
            self.out[sub.who] = Outcome("실패", note, failed, stage=stage)
        return []

    def verify(self, subs: list[Submission]) -> None:
        paths = self.config.get("testedPaths", [])
        subs = self.merge(subs, drop_conflicts=True)
        if not subs:
            return
        known = read_passed(self.root).get(content_key(self.tree, "HEAD", paths))
        if known and not self.rebake and not any(s.bake or s.playmode for s in subs):
            self.note.append(f"같은 내용이 이미 전체 통과({known['at']})라 다시 돌리지 않음")
            if self.area_mode():
                self.scope = Scope(None, "같은 내용이 이미 전체 통과")
            return self.accept(subs, known["total"])
        # 분야는 합친 모든 분기로 한 번 정한다: 뒤에 떨어진 분기가 있어도 고른 범위는 더 넓을 뿐이다
        self.scope = self.scope_of(subs) if self.area_mode() else None
        source_key = content_key(self.tree, "HEAD", paths)
        merged = must(self.tree, "rev-parse", "HEAD")
        problem = self.build_with_pure(subs, merged)
        if problem:
            subs = self.settle(subs, [("컴파일·굽기", problem)], [])
            if not subs:
                return
            source_key = ""
        # 분기를 빼고 다시 합쳤으면 merged와 내용이 달라 목록을 쓰지 않는다
        skip = quick.covered(self.root, self.tree, merged, self.config) or {}
        groups = self.edit_groups(subs)
        if groups == []:
            rows: list[TestRow] | None = []
            self.note.append("고른 분야에 EditMode 시험이 없어 EditMode는 돌지 않음")
        else:
            rows = self.run(groups, skip)
            if not rows:
                for sub in subs:
                    self.out[sub.who] = Outcome("오류", "시험이 돌지 않음(에디터 상태 확인). 통과로 치지 않음", stage="EditMode")
                return
        for sub in subs:
            missing = [f for f in sub.filters if not any(re.search(f, name, re.IGNORECASE) for name in [*(r.name for r in rows), *skip])]
            if missing:
                self.own.setdefault(sub.who, []).append(f"{sub.who}의 필터에 맞는 시험 없음: {', '.join(missing)}")
        total = len(rows) + sum(skip.values())
        if skip:
            self.note.append(f"유니티 없는 시험이 통과한 {sum(skip.values())}개는 에디터에서 뺌")
        failed = self.failures(rows)
        if failed:
            early = self.play_early(subs)
            before = set(self.out)
            subs = self.settle(subs, failed, [n for n, _ in failed])
            for who in set(self.out) - before:
                if early and self.out[who].status == "실패":
                    self.out[who].failures = [*self.out[who].failures, *early]
                    self.out[who].stage = "EditMode·PlayMode"
        plan = self.play_plan(subs)
        if not failed and self.whole():  # 분야만 도는 묶음은 전체 통과로 남기지 않는다(main push 지킴이가 이 기록을 본다)
            for key in {content_key(self.tree, "HEAD", paths), source_key} - {""}:
                remember_passed(self.root, key, total)
        with heavy.playing("묶음") if any(s.playmode for s in subs) or self.config.get("playmodeAll") else contextlib.nullcontext():
            subs = self.play_all(self.play(subs), plan)
        self.accept(subs, total)

    def area_mode(self) -> bool:
        """설정 batch.areaMode가 "changed"일 때만 분야로 좁힌다. 없거나 "all"이면 늘 전체(예전과 같음)."""
        return self.config.get("areaMode", "all") == "changed"

    def whole(self) -> bool:
        return self.scope is None or self.scope.areas is None

    def scope_of(self, subs: list[Submission]) -> Scope:
        """이 묶음이 돌 범위. 바뀐 파일(통합 분기와의 차이)이 모두 어느 분야에 속할 때만 그 분야들의 합.
        통합 검증(fullWho 이름·통합 분기 자체), 분야 표 없음, 분야 밖 파일, 시험에 닿는 파일 없음은 전체.
        굽는 묶음에서는 구운 파일(generated)을 보지 않는다: 합친 원본으로 다시 구우므로 원본의 분야를 따른다."""
        integrate = self.config.get("integrate", "")
        full_who = {name.lower() for name in self.config.get("fullWho", ["main"])}
        checks = [s.who for s in subs if s.who.lower() in full_who or (integrate and s.branch in (integrate, f"origin/{integrate}"))]
        if checks:
            return Scope(None, f"통합 검증: {', '.join(checks)}")
        areas = self.config.get("areas") or {}
        if not areas:
            return Scope(None, "설정에 분야 표(areas) 없음")
        reach = tuple(dict.fromkeys([*self.config.get("testedPaths", []), *self.config.get("playmodePaths", ["Assets"])]))
        files = {f for s in subs for f in changed_files(self.tree, self.base, s)}
        seen = {f for f in files if f.startswith(reach) or areas_of(f, areas)}
        if self.bakes(subs):
            seen = {f for f in seen if not any(fnmatch.fnmatch(f, pattern) for pattern in self.config.get("generated", []))}
        if not seen:
            return Scope(None, "분야에 닿는 파일 없음")
        outside = sorted(f for f in seen if not areas_of(f, areas))
        if outside:
            more = f" 외 {len(outside) - OUTSIDE_SHOWN}개" if len(outside) > OUTSIDE_SHOWN else ""
            return Scope(None, f"분야 밖 파일: {', '.join(outside[:OUTSIDE_SHOWN])}{more}")
        return Scope([name for name in areas if any(name in areas_of(f, areas) for f in seen)])

    def picked(self) -> list[dict]:
        return [self.config["areas"][name] for name in self.scope.areas] if not self.whole() else []

    def edit_groups(self, subs: list[Submission]) -> list[str] | None:
        """EditMode 시험 이름 필터. 고른 분야가 모두 editmode 칸을 가질 때만 그것과 editmodeCommon·분기 필터로 좁힌다. None이면 전체."""
        picked = self.picked()
        if not picked or any("editmode" not in area for area in picked):
            return None
        names = [*self.config.get("editmodeCommon", []), *(f for area in picked for f in area["editmode"]), *(f for s in subs for f in s.filters)]
        return list(dict.fromkeys(names))

    def play_plan(self, subs: list[Submission]) -> list[str]:
        """이름을 안 올려도 돌 PlayMode 시험 이름. 분야만 돌면 그 분야들과 공통(playmodeCommon),
        전체면 화면·코드가 바뀌었거나 굽는 묶음만 playmodeAll."""
        whole = self.config.get("playmodeAll", "")
        if not subs or not whole:
            return []
        picked = self.picked()
        if picked:
            names = [*self.config.get("playmodeCommon", []), *(test for area in picked for test in area.get("playmode", []))]
            return list(dict.fromkeys(names))
        paths = tuple(self.config.get("playmodePaths", ["Assets"]))
        if not any(s.bake or any(f.startswith(paths) for f in changed_files(self.tree, self.base, s)) for s in subs):
            return []
        return [whole]

    def play_all(self, subs: list[Submission], names: list[str]) -> list[Submission]:
        """화면·코드가 바뀐 묶음은 이름을 안 올려도 PlayMode를 돈다: 분야만 돌면 그 분야와 공통만, 아니면 전체.
        2026-12-20: 이름을 올린 것만 돌아, 창이 안 열리는 결함이 EditMode 전체 통과로 지나갔다."""
        if not subs:
            return subs
        scope = "전체"
        if not self.whole():
            scope = f"분야({', '.join(self.scope.areas)}·공통)"
            ran = {name.lower() for sub in subs for name in sub.playmode}
            names = [name for name in names if name.lower() not in ran]
        failed = self.play_rows(names)
        if not failed:
            return subs
        self.note.append(f"PlayMode {scope} 실패 {len(failed)}개")
        if len(subs) > 1:  # EditMode처럼 하나씩 빼고 실패한 시험만 다시 돈다
            rest = self.drop(subs, failed, [], list(dict.fromkeys(name for name, _ in failed)))
            if rest is not None:
                return rest
        word = "못함" if len(subs) > 1 else "않음"  # 한 분기 묶음은 예전 문구 그대로
        for sub in subs:
            self.out[sub.who] = Outcome("실패", f"PlayMode {scope} 실패(누구 것인지 가리지 {word}, 통합 분기에 원래 있던 실패일 수 있음)", failed, stage="PlayMode")
        return []

    def play_early(self, subs: list[Submission]) -> list[tuple[str, str]]:
        """EditMode가 떨어져도 합친 그대로 PlayMode까지 돌려 실패를 한 결과에 같이 담는다(batch.playAfterEditFail, 기본 켬).
        2026-12-24: EditMode 실패면 PlayMode를 안 돌아 한 분기가 한 바퀴에 실패 하나씩 일곱 번 돌았다."""
        if not self.config.get("playAfterEditFail", True):
            return []
        names = list(dict.fromkeys([*self.play_plan(subs), *(n for s in subs for n in s.playmode)]))
        if not names:
            return []
        with heavy.playing("묶음"):
            failed = self.play_rows(names)
        self.note.append(f"EditMode가 떨어져도 PlayMode {len(names)}개를 돌림(실패 {len(failed)}개)")
        return [(f"[PlayMode] {name}", message) for name, message in failed]

    def play(self, subs: list[Submission]) -> list[Submission]:
        """올라온 PlayMode 시험. 이름을 올린 분기만 책임진다(다시 합치지 않음)."""
        rest = []
        for sub in subs:
            failed = self.play_rows(sub.playmode)
            if failed:
                self.out[sub.who] = Outcome("실패", "PlayMode 실패. 묶음 커밋에는 이 분기도 들어 있음", failed, stage="PlayMode")
                self.own.setdefault(sub.who, []).append(f"PlayMode 실패한 분기가 묶음 커밋에 있음: {sub.who}")
            else:
                rest.append(sub)
        return rest

    def keep_result(self, subs: list[Submission]) -> str:
        """누구 묶음인지 이름만 보고 알게 남긴다. 이미 있으면 덮지 않고 번호를 올린다."""
        who = "-".join(dict.fromkeys(re.sub(r"[^a-z0-9_]+", "_", sub.who.lower()).strip("_") or "work" for sub in subs))
        for number in range(1, RESULT_NAME_TRIES + 1):
            ref = f"batch/{who}" + (f"-{number}" if number > 1 else "")
            if patient(self.tree, "branch", ref, "HEAD").returncode == 0:
                return ref
        raise RuntimeError(f"묶음 결과 분기를 만들지 못함: batch/{who}")

    def accept(self, subs: list[Submission], total: int) -> None:
        if not subs:
            return
        ref = self.keep_result(subs)
        old = must(self.root, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads/batch/").splitlines()
        for name in old[KEEP_REFS:]:
            patient(self.root, "branch", "-D", name)
        for sub in subs:
            self.out[sub.who] = Outcome("통과", "", [], ref, total)


def run_batch(root: Path, tree: Path, base: str, subs: list[Submission], editor: Editor, config: dict,
              step: Callable | None = None, say: Callable[[str], None] = lambda text: None,
              pure: Callable[[str], str | None] | None = None) -> dict[str, Outcome]:
    from contextlib import nullcontext
    work = Batch(root, tree, base, editor, config, step or (lambda name: nullcontext()), say, pure)
    work.verify(subs)
    scope = [work.scope.line()] if work.scope else []  # 스위치가 꺼져 있으면 아무것도 덧붙이지 않는다
    for who, outcome in work.out.items():
        outcome.note = " / ".join(text for text in [*scope, outcome.note, *dict.fromkeys(work.note), *work.own.get(who, [])] if text)
    return work.out


def describe(outcome: Outcome) -> str:
    lines = [f"[묶음 결과] {outcome.status}" + (f" · 전체 {outcome.total}개" if outcome.total else "")]
    if outcome.note:
        lines.append(f"  {outcome.note}")
    if outcome.stage and outcome.status != "통과":
        lines.append(f"  떨어진 단계: {outcome.stage}")
    for name, message in outcome.failures[:30]:
        lines.append(f"  실패: {name} — {message[:400]}")
    if outcome.ref:
        lines.append(f"  받기: git merge {outcome.ref} (최신 통합 분기 + 같이 통과한 분기 + 에디터가 만든 .meta)")
    return "\n".join(lines)
