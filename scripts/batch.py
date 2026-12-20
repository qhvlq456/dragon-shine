"""묶음 검증: 올라온 분기들을 최신 통합 분기 위에 합쳐 에디터 한 번으로 시험한다(crew.py pool submit).

결과를 기다리는 세션 가운데 하나가 빈 자리를 잡아, 그때까지 올라온 것을 한 묶음으로 돌린다.
빈 자리가 또 있으면 그다음 올라온 것은 다른 세션이 그 자리에서 동시에 돌린다(자리마다 묶음 하나).
합침 → 새로 고침·컴파일 → 굽기(필요할 때) → 전체 EditMode → 실패한 분기만 빼고 실패했던 시험만 다시.
결과 커밋은 refs/heads/batch/<올린 이들>에 남는다(같은 이름이 있으면 -2, -3). push는 하지 않는다.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Protocol

import heavy
import quick
import shine_files

HOLD_POLL_SECONDS = 0.05
KEEP_REFS = 6
RESULT_NAME_TRIES = 50
KEEP_PASSED = 200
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
    status: str  # 통과 · 실패 · 충돌 · 오류
    note: str = ""
    failures: list[tuple[str, str]] = field(default_factory=list)
    ref: str = ""
    total: int = 0


class Editor(Protocol):
    """묶음이 에디터에 시키는 일. 문제가 있으면 글(실패 이유)이나 None(시험을 못 돌림)을 돌려준다."""

    def prepare(self) -> str | None: ...
    def bake(self, codes: list[str]) -> str | None: ...
    def run_tests(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[TestRow] | None: ...
    def run_playmode(self, name: str) -> list[TestRow] | None: ...


# 다른 프로그램(백신 등)이 git 파일을 잠깐 쥐고 있을 때 나는 글. git은 0.1초도 안 기다리고 끝난다.
HELD_FILE = re.compile(r"unable to write|could not write|couldn't set '|unable to create '.*\.lock'|unable to unlink", re.IGNORECASE)
HELD_PAUSES = (0.2, 0.5, 1, 2, 4)


def git(cwd: Path, *args: str, stdin: str | None = None, undo: Callable[[], None] | None = None) -> subprocess.CompletedProcess[str]:
    """git 파일이 잠깐 잠겨 쓰지 못한 것이면 기다렸다가 다시 한다. undo = 다시 하기 전에 반쯤 한 것을 지우는 일."""
    def once() -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace")

    done = once()
    for pause in HELD_PAUSES:
        if done.returncode == 0 or not HELD_FILE.search(done.stderr):
            break
        time.sleep(pause)
        if undo:
            undo()
        done = once()
    return done


def must(cwd: Path, *args: str, **options) -> str:
    done = git(cwd, *args, **options)
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


# ---------- 올리기·결과 ----------
def batch_dir(root: Path, *parts: str) -> Path:
    return root.joinpath(".git", "editor-pool", "batch", *parts)


def file_of(who: str) -> str:
    return re.sub(r"[^\w.-]", "_", who) + ".json"


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}.part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)


def put(root: Path, sub: Submission) -> None:
    """올린다. 같은 이름이 또 올리면 새 것으로 바뀐다."""
    batch_dir(root, "done", file_of(sub.who)).unlink(missing_ok=True)
    write_json(batch_dir(root, "inbox", file_of(sub.who)), asdict(sub))


def running(root: Path) -> dict[str, list[str]]:
    """자리마다 거기서 도는 세션 이름."""
    found: dict[str, list[str]] = {}
    for path in sorted(batch_dir(root, "running").glob("*/*.json")):
        found.setdefault(path.parent.name, []).append(path.stem)
    return found


def ready(root: Path) -> list[Path]:
    """지금 돌릴 수 있는 것(올라온 차례). 같은 이름의 앞선 것이 아직 돌면 그 결과와 섞이므로 끝날 때까지 남겨 둔다."""
    busy = {name for names in running(root).values() for name in names}
    return sorted((p for p in batch_dir(root, "inbox").glob("*.json") if p.stem not in busy), key=lambda p: p.stat().st_mtime)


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


def finish(root: Path, slot: str, sub: Submission, outcome: Outcome) -> None:
    if outcome.status == "통과":
        path = batch_dir(root, "passed-commits.json")
        with shine_files.locked(path):
            commits = [sha for sha in passed_commits(root) if sha != sub.sha] + [sub.sha]
            shine_files.write_json(path, {"commits": commits[-KEEP_PASSED:]})
    write_json(batch_dir(root, "done", file_of(sub.who)), {"sha": sub.sha, **asdict(outcome)})
    batch_dir(root, "running", slot, file_of(sub.who)).unlink(missing_ok=True)


def take_result(root: Path, who: str, sha: str) -> Outcome | None:
    path = batch_dir(root, "done", file_of(who))
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.pop("sha") != sha:
        return None
    path.unlink()
    data["failures"] = [tuple(f) for f in data["failures"]]
    return Outcome(**data)


@contextlib.contextmanager
def hold(path: Path, wait: float = 0) -> Iterator[bool]:
    """path를 혼자 쥔다(wait초까지 기다림). 쥐었는지 돌려준다. 프로그램이 죽으면 운영체제가 푼다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + wait
        while not (mine := shine_files.try_lock(handle)) and time.monotonic() < deadline:
            time.sleep(HOLD_POLL_SECONDS)
        yield mine
    finally:
        os.close(handle)


def leader_lock(root: Path) -> Path:
    """자리를 잡고 올라온 것을 가져가는 동안만 쥔다. 시험이 도는 동안은 run_lock."""
    return batch_dir(root, "leader.lock")


def run_lock(root: Path, slot: str) -> Path:
    return batch_dir(root, "running", f"{slot}.lock")


def alive(root: Path, slot: str) -> bool:
    """그 자리의 묶음을 돌리는 프로그램이 살아 있는가."""
    with hold(run_lock(root, slot)) as free:
        return not free


# ---------- 같은 내용은 다시 돌리지 않기 ----------
def content_key(cwd: Path, commit: str, paths: list[str]) -> str:
    """시험에 쓰이는 폴더들의 내용 지문. 문서만 바뀐 커밋은 같은 지문이다."""
    digest = hashlib.sha256()
    for path in paths or ["."]:
        spec = f"{commit}^{{tree}}" if path == "." else f"{commit}:{path}"
        digest.update(f"{path} {git(cwd, 'rev-parse', '-q', '--verify', spec).stdout.strip()}\n".encode())
    return digest.hexdigest()[:24]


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
    return {line for line in git(tree, "diff", "--name-only", f"{base}...{sub.sha}").stdout.splitlines() if line}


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
        for sub in subs:
            done = git(self.tree, "merge", "-q", "--no-ff", "-m", f"합침(묶음): {sub.branch}", sub.sha, undo=self.wipe)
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
                self.out[sub.who] = Outcome("충돌", f"최신 통합 분기를 합치고 다시 올릴 것. 충돌: {', '.join(files[:8])}")
            else:
                self.out[sub.who] = Outcome("오류", f"합치지 못함. 그대로 다시 올릴 것: {done.stderr.strip()[-200:]}")
        return merged

    def keep_generated(self, files: list[str]) -> bool:
        """구운 파일끼리만 부딪혔으면 앞쪽 것을 두고 다시 굽는다(손으로 합치지 않음). 원본이 하나라도 있으면 False."""
        if not all(any(fnmatch.fnmatch(f, pattern) for pattern in self.config.get("generated", [])) for f in files):
            return False
        for path in files:
            if git(self.tree, "checkout", "--ours", "--", path).returncode == 0:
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
        for line in git(self.tree, "status", "--porcelain", "-uall").stdout.splitlines():
            path = line[3:].strip('"')
            fresh_meta = line.startswith("??") and path.endswith(".meta")
            if (baked or fresh_meta) and not any(fnmatch.fnmatch(path, pattern) for pattern in ignore):
                paths.append(path)
        if not paths:
            return
        must(self.tree, "add", "-A", "--pathspec-from-file=-", stdin="\n".join(paths))
        must(self.tree, "commit", "-qm", "묶음 생성물: 에디터가 만든 " + ("씬·프리팹·.meta" if baked else ".meta") + "\n\n현황판: 없음")
        self.note.append(f"생성물 {len(paths)}개 포함")

    def build(self, subs: list[Submission]) -> str | None:
        """합친 코드를 에디터에 올리고 필요하면 굽고, 시험 직전에 돌릴 코드를 돌린다. 실패면 이유."""
        problem = self.editor.prepare()
        if problem:
            return problem
        baked = (self.rebake or any(s.bake for s in subs)) and bool(self.config.get("bake"))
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

    def retry(self, subs: list[Submission], names: list[str]) -> list[tuple[str, str]] | None:
        """남은 분기만 다시 합쳐 실패했던 시험과 그 분기들의 필터만 돌린다. None이면 시험 자체를 못 돌림."""
        self.say(f"[묶음] {', '.join(s.who for s in subs)}만 합쳐 다시 확인")
        if len(self.merge(subs, drop_conflicts=False)) != len(subs):
            return None
        problem = self.build(subs)
        if problem:
            return [("컴파일·굽기", problem)]
        if not names:
            return []
        rows = self.run([re.escape(n) for n in names] + [f for s in subs for f in s.filters])
        return None if rows is None else self.failures(rows)

    def run(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[TestRow] | None:
        with self.step("시험"):
            return self.editor.run_tests(groups, skip) if skip else self.editor.run_tests(groups)

    def settle(self, subs: list[Submission], failed: list[tuple[str, str]], names: list[str]) -> list[Submission]:
        """실패를 만든 분기를 찾아 빼고 남은 분기를 돌려준다. 못 찾으면 모두 실패."""
        files = {s.who: changed_files(self.tree, self.base, s) for s in subs}
        blamed = {blame(n, m, subs, files) for n, m in failed} - {None}
        order = sorted(subs, key=lambda s: -sum(score(n, m, s, files[s.who]) for n, m in failed))
        tries = [blamed] if blamed else []
        tries += [{s.who} for s in order if {s.who} != blamed]
        for out in tries:
            rest = [s for s in subs if s.who not in out]
            if not rest or self.retry(rest, names) != []:
                continue
            for who in out:
                mine = [f for f in failed if len(out) == 1 or blame(*f, subs, files) in (who, None)]
                self.out[who] = Outcome("실패", "이 분기를 빼면 통과함", mine)
            self.note.append(f"뺀 분기: {', '.join(sorted(out))}. 남은 것은 실패했던 시험만 다시 확인")
            return rest
        alone = len(subs) == 1
        note = "" if alone else "누구 것인지 가리지 못함(통합 분기에 원래 있던 실패이거나 여러 분기가 같이 만든 실패)"
        if not read_passed(self.root).get(content_key(self.tree, self.base, self.config.get("testedPaths", []))):
            note += (" " if note else "") + "통합 분기만의 전체 통과 기록은 없음"
        for sub in subs:
            self.out[sub.who] = Outcome("실패", note, failed)
        return []

    def verify(self, subs: list[Submission]) -> None:
        paths = self.config.get("testedPaths", [])
        subs = self.merge(subs, drop_conflicts=True)
        if not subs:
            return
        known = read_passed(self.root).get(content_key(self.tree, "HEAD", paths))
        if known and not self.rebake and not any(s.bake or s.playmode for s in subs):
            self.note.append(f"같은 내용이 이미 전체 통과({known['at']})라 다시 돌리지 않음")
            return self.accept(subs, known["total"])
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
        rows = self.run(None, skip)
        if not rows:
            for sub in subs:
                self.out[sub.who] = Outcome("오류", "시험이 돌지 않음(에디터 상태 확인). 통과로 치지 않음")
            return
        for sub in subs:
            missing = [f for f in sub.filters if not any(re.search(f, name, re.IGNORECASE) for name in [*(r.name for r in rows), *skip])]
            if missing:
                self.note.append(f"{sub.who}의 필터에 맞는 시험 없음: {', '.join(missing)}")
        total = len(rows) + sum(skip.values())
        if skip:
            self.note.append(f"유니티 없는 시험이 통과한 {sum(skip.values())}개는 에디터에서 뺌")
        failed = self.failures(rows)
        if failed:
            subs = self.settle(subs, failed, [n for n, _ in failed])
        else:
            for key in {content_key(self.tree, "HEAD", paths), source_key} - {""}:
                remember_passed(self.root, key, total)
        with heavy.playing("묶음") if any(s.playmode for s in subs) or self.config.get("playmodeAll") else contextlib.nullcontext():
            subs = self.play_all(self.play(subs))
        self.accept(subs, total)

    def play_all(self, subs: list[Submission]) -> list[Submission]:
        """화면·코드가 바뀐 묶음은 이름을 안 올려도 PlayMode 전체를 돈다.
        2026-12-20: 이름을 올린 것만 돌아, 창이 안 열리는 결함이 EditMode 전체 통과로 지나갔다."""
        name = self.config.get("playmodeAll", "")
        paths = tuple(self.config.get("playmodePaths", ["Assets"]))
        if not subs or not name:
            return subs
        if not any(s.bake or any(f.startswith(paths) for f in changed_files(self.tree, self.base, s)) for s in subs):
            return subs
        with self.step("시험"):
            rows = self.editor.run_playmode(name)
        failed = [(name, "돌지 않음")] if not rows else self.failures(rows)
        if not failed:
            return subs
        for sub in subs:
            self.out[sub.who] = Outcome("실패", "PlayMode 전체 실패(누구 것인지 가리지 않음, 통합 분기에 원래 있던 실패일 수 있음)", failed)
        self.note.append(f"PlayMode 전체 실패 {len(failed)}개")
        return []

    def play(self, subs: list[Submission]) -> list[Submission]:
        """올라온 PlayMode 시험. 이름을 올린 분기만 책임진다(다시 합치지 않음)."""
        rest = []
        for sub in subs:
            failed = []
            for name in sub.playmode:
                with self.step("시험"):
                    rows = self.editor.run_playmode(name)
                failed += [(name, "돌지 않음")] if not rows else self.failures(rows)
            if failed:
                self.out[sub.who] = Outcome("실패", "PlayMode 실패. 묶음 커밋에는 이 분기도 들어 있음", failed)
                self.note.append(f"PlayMode 실패한 분기가 묶음 커밋에 있음: {sub.who}")
            else:
                rest.append(sub)
        return rest

    def keep_result(self, subs: list[Submission]) -> str:
        """누구 묶음인지 이름만 보고 알게 남긴다. 이미 있으면 덮지 않고 번호를 올린다."""
        who = "-".join(dict.fromkeys(re.sub(r"[^a-z0-9_]+", "_", sub.who.lower()).strip("_") or "work" for sub in subs))
        for number in range(1, RESULT_NAME_TRIES + 1):
            ref = f"batch/{who}" + (f"-{number}" if number > 1 else "")
            if git(self.tree, "branch", ref, "HEAD").returncode == 0:
                return ref
        raise RuntimeError(f"묶음 결과 분기를 만들지 못함: batch/{who}")

    def accept(self, subs: list[Submission], total: int) -> None:
        if not subs:
            return
        ref = self.keep_result(subs)
        old = must(self.root, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads/batch/").splitlines()
        for name in old[KEEP_REFS:]:
            git(self.root, "branch", "-D", name)
        for sub in subs:
            self.out[sub.who] = Outcome("통과", "", [], ref, total)


def run_batch(root: Path, tree: Path, base: str, subs: list[Submission], editor: Editor, config: dict,
              step: Callable | None = None, say: Callable[[str], None] = lambda text: None,
              pure: Callable[[str], str | None] | None = None) -> dict[str, Outcome]:
    from contextlib import nullcontext
    work = Batch(root, tree, base, editor, config, step or (lambda name: nullcontext()), say, pure)
    work.verify(subs)
    for outcome in work.out.values():
        outcome.note = " / ".join(text for text in [outcome.note, *dict.fromkeys(work.note)] if text)
    return work.out


def describe(outcome: Outcome) -> str:
    lines = [f"[묶음 결과] {outcome.status}" + (f" · 전체 {outcome.total}개" if outcome.total else "")]
    if outcome.note:
        lines.append(f"  {outcome.note}")
    for name, message in outcome.failures[:30]:
        lines.append(f"  실패: {name} — {message[:400]}")
    if outcome.ref:
        lines.append(f"  받기: git merge {outcome.ref} (최신 통합 분기 + 같이 통과한 분기 + 에디터가 만든 .meta)")
    return "\n".join(lines)
