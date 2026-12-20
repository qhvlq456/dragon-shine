"""위험한 셸 명령을 문서 대신 도구가 막는다(PreToolUse 훅, Bash·PowerShell). 표준 라이브러리만 사용.

사용: python -X utf8 scripts/danger_guard.py        # 표준 입력으로 훅 JSON을 받는다. 막으면 exit 2와 이유
막는 것:
- git push --force·-f·--force-with-lease·+분기
- git push --delete·-d·:분기 중 저장소 파일(설정 guard.branchFiles)에 이름이 적힌 분기와 기본 분기
- 기본 분기(main)로의 push 중 그 커밋 내용의 전체 시험 통과 기록(crew.py pool test --rest·pool submit이 남김)이 없는 것
- git branch -D, git worktree remove --force
- rm -r·Remove-Item -Recurse 중 저장소 밖(임시 폴더 제외)·저장소 자체·.git·큰 폴더(guard.bigFolderFiles개 이상)
- 설정 guard.neverTouch의 경로를 읽기 아닌 명령에 쓰는 것
설정: 저장소 shine.config.json 맨 바깥 "guard" 칸. 게임 이름은 여기 적지 않는다.
"""

from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch  # noqa: E402
import settings  # noqa: E402
import shine_files  # noqa: E402

BIG_FOLDER_FILES = 1000
SEPARATORS = re.compile(r"\s*(?:&&|\|\||;|\||\n)\s*")
TRIGGER = re.compile(r"\b(?:push|branch|worktree|rm|rmdir|rd|del|erase|Remove-Item|ri)\b", re.IGNORECASE)
READ_ONLY = {"ls", "dir", "cat", "head", "tail", "grep", "rg", "wc", "stat", "du", "type", "echo", "test", "cd",
             "get-childitem", "gci", "get-content", "gc", "test-path", "select-string", "get-item", "resolve-path"}
REMOVE_VERBS = {"remove-item", "ri", "del", "erase", "rd", "rmdir"}
FORCE_FLAGS = re.compile(r"^(?:-f|--force(?:-with-lease(?:=.*)?|-if-includes)?|-[a-zA-Z]*f[a-zA-Z]*)$")


def segments(command: str) -> list[str]:
    """따옴표 밖의 &&·||·;·|·줄바꿈으로 나눈다."""
    pieces, quote, buffer, at = [], "", "", 0
    while at < len(command):
        char = command[at]
        if quote:
            quote = "" if char == quote else quote
            buffer += char
        elif char in "\"'":
            quote = char
            buffer += char
        elif (found := SEPARATORS.match(command, at)) and found.group().strip():
            pieces.append(buffer)
            buffer, at = "", found.end()
            continue
        else:
            buffer += char
        at += 1
    pieces.append(buffer)
    return [piece.strip() for piece in pieces if piece.strip()]


def words(segment: str) -> list[str]:
    try:
        found = shlex.split(segment, posix=False)
    except ValueError:
        found = segment.split()
    return [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w for w in found]


def native(path: str, cwd: Path) -> Path:
    path = os.path.expanduser(os.path.expandvars(path))
    match = re.match(r"^/([a-zA-Z])(?:/(.*))?$", path)
    found = Path(f"{match.group(1)}:/{match.group(2) or ''}") if match else Path(path)
    return Path(os.path.normpath(found if found.is_absolute() else cwd / found))


def inside(path: Path, folder: Path) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(folder)]) == os.path.normcase(folder)
    except ValueError:
        return False


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


class Guard:
    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd
        self.top = Path(git(cwd, "rev-parse", "--show-toplevel").stdout.strip() or cwd)
        self.config = working_config(self.top)
        self.guard = self.config.get("guard", {})

    def never(self, text: str, cwd: Path) -> str:
        for place in self.guard.get("neverTouch", []):
            wanted = os.path.normcase(os.path.normpath(native(place, cwd)))
            for word in words(text):
                if word.startswith("-"):
                    continue
                if inside(Path(os.path.normcase(native(word, cwd))), Path(wanted)):
                    return place
        return ""

    # ---------- git ----------
    def default_branch(self, cwd: Path) -> str:
        head = git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").stdout.strip()
        return head.split("/", 1)[1] if "/" in head else "main"

    def git_args(self, argv: list[str], cwd: Path) -> tuple[list[str], Path]:
        rest = argv[1:]
        while rest and rest[0] in ("-C", "-c"):
            if rest[0] == "-C" and len(rest) > 1:
                cwd = native(rest[1], cwd)
            rest = rest[2:]
        return rest, cwd

    def check_git(self, argv: list[str], cwd: Path) -> str:
        rest, cwd = self.git_args(argv, cwd)
        if not rest:
            return ""
        verb, tail = rest[0], rest[1:]
        if verb == "push":
            return self.check_push(tail, cwd)
        if verb == "branch" and force_delete(tail):
            return "git branch -D는 합치지 않은 커밋까지 지웁니다. 합쳐졌는지 보는 `git branch -d`를 쓰고, 안 지워지면 사용자에게 물으세요."
        if verb == "worktree" and tail[:1] == ["remove"] and any(w in ("-f", "--force") for w in tail):
            return ("git worktree remove --force는 커밋 안 한 변경까지 지웁니다. `crew.py worktree check`로 남은 것을 보고 "
                    "옮기거나 커밋한 뒤 --force 없이 지우세요.")
        return ""

    def check_push(self, tail: list[str], cwd: Path) -> str:
        flags = [w for w in tail if w.startswith("-")]
        plain = [w for w in tail if not w.startswith("-")]
        if any(FORCE_FLAGS.match(w) and w not in ("-d", "--delete") for w in flags) or any(w.startswith("+") for w in plain[1:]):
            return "강제 push는 남의 커밋을 지울 수 있어 금지입니다(헌법 7장). 최신을 받아 합친 뒤 그냥 push하세요."
        default = self.default_branch(cwd)
        deleting = any(w in ("-d", "--delete") for w in flags)
        specs = plain[1:]
        gone = [s.lstrip(":") for s in specs if deleting or s.startswith(":")]
        for name in gone:
            short = re.sub(r"^refs/heads/", "", name)
            if short == default:
                return f"기본 분기 {default}는 지우지 않습니다."
            where = self.mentions(short, cwd)
            if where:
                return (f"분기 {short}는 {', '.join(where[:3])}에 적혀 있어(빌드·설정이 씀) 지우면 깨집니다. "
                        "그 파일을 먼저 바꾸거나 사용자에게 물으세요.")
        if deleting:
            return ""
        current = git(cwd, "branch", "--show-current").stdout.strip()
        pushes = [(current, current)] if not specs else []
        for spec in specs:
            source, _, target = spec.partition(":")
            source = current if source == "HEAD" else source
            pushes.append((source, target or source))
        if "--all" in flags or "--mirror" in flags:
            pushes.append((default, default))
        for source, target in pushes:
            if re.sub(r"^refs/heads/", "", target) == default and source:
                reason = self.untested(source, cwd, default)
                if reason:
                    return reason
        return ""

    def mentions(self, name: str, cwd: Path) -> list[str]:
        specs = self.guard.get("branchFiles", [])
        if not specs or not name:
            return []
        whole = re.compile(rf"(?<![\w./-]){re.escape(name)}(?![\w./-])")  # claude/a는 claude/a-b에 걸리지 않게
        found = git(cwd, "grep", "-l", "--full-name", "-F", "-e", name, "--", *specs).stdout.splitlines()
        top = Path(git(cwd, "rev-parse", "--show-toplevel").stdout.strip() or cwd)
        return [line for line in found if line and whole.search((top / line).read_text(encoding="utf-8", errors="replace"))]

    def untested(self, source: str, cwd: Path, default: str) -> str:
        sha = git(cwd, "rev-parse", "-q", "--verify", f"{source}^{{commit}}").stdout.strip()
        if not sha:
            return ""  # git이 스스로 거절한다
        where, whole = settings.read(cwd, sha)
        if not where:
            return ""  # 시험 풀이 없는 저장소(이 스킬 저장소 등)에는 게임의 전체 시험 규칙이 해당 없음(사용자 허락 2026-12-20)
        config = whole.get("batch", {})
        root = shine_files.shared_root(cwd)
        if batch.full_passed(root, cwd, sha, config):
            return ""
        return (f"기본 분기({default})로 올리는 커밋 {sha[:8]}의 내용으로 통과한 전체 시험 기록이 없습니다. "
                "메인이 그 커밋 그대로 `crew.py pool test --rest`(또는 pool submit 묶음)를 통과시킨 뒤 push하세요(docs/TEST_AREAS.md).")

    # ---------- 지우기 ----------
    def check_remove(self, argv: list[str], cwd: Path) -> str:
        verb = argv[0].lower()
        flags = [w for w in argv[1:] if w.startswith("-") and len(w) > 1]
        targets = [w for w in argv[1:] if not (w.startswith("-") and len(w) > 1)]
        if verb == "rm":
            recursive = any(w == "--recursive" or re.fullmatch(r"-[a-zA-Z]+", w) and re.search("[rR]", w) for w in flags)
        else:
            recursive = verb in ("rd", "rmdir") or any(w.lower().startswith("-r") or w.lower() == "/s" for w in flags + targets)
            targets = [w for w in targets if not w.startswith("/")]
        if not recursive:
            return ""
        for target in targets:
            reason = self.check_folder(target, cwd)
            if reason:
                return reason
        return ""

    def check_folder(self, target: str, cwd: Path) -> str:
        if "$" in os.path.expandvars(target) or "`" in target:
            return f"지울 경로 {target}를 풀 수 없습니다. 실제 경로를 적어 다시 부르세요."
        paths = [Path(p) for p in glob.glob(str(native(target, cwd)))] or [native(target, cwd)]
        temp = scratch_folder()
        for path in paths:
            if path == self.top or inside(self.top, path):
                return f"{path}는 저장소 자체나 그 위 폴더입니다. 지우지 않습니다."
            if any(part == ".git" for part in path.parts):
                return f"{path}는 git 기록입니다. 지우지 않습니다."
            if not inside(path, self.top) and not inside(path, temp):
                return f"{path}는 저장소({self.top}) 밖입니다. 다른 워크트리·프로젝트는 `git worktree remove`나 사용자 확인으로 지우세요."
            limit = int(self.guard.get("bigFolderFiles", BIG_FOLDER_FILES))
            if path.is_dir() and count_files(path, limit) >= limit:
                return f"{path}에 파일이 {limit}개 넘게 있습니다. 큰 폴더는 사용자에게 묻고 지우세요(헌법 7장 대량 삭제)."
        return ""

    def check(self, command: str) -> str:
        cwd = self.cwd
        for segment in segments(command):
            argv = words(segment)
            if not argv:
                continue
            head = argv[0].lower()
            if head == "cd" and len(argv) > 1:
                cwd = native(argv[1], cwd)
                continue
            if head not in READ_ONLY and (place := self.never(segment, cwd)):
                return f"{place}는 어떤 경우에도 건드리지 않는 폴더입니다(설정 guard.neverTouch)."
            if not TRIGGER.search(segment):
                continue
            if head == "git":
                reason = self.check_git(argv, cwd)
            elif head == "rm" or head in REMOVE_VERBS:
                reason = self.check_remove(argv, cwd)
            else:
                reason = ""
            if reason:
                return reason
        return ""


def working_config(top: Path) -> dict:
    """지금 폴더의 설정 파일(커밋 전 고친 것도 바로 지킨다). 없으면 빈 값."""
    for where in settings.CONFIG_CANDIDATES:
        path = top / where
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                return {}
    return {}


def scratch_folder() -> Path:
    """세션이 임시 파일을 두는 곳. 여기는 저장소 밖이어도 지워도 된다."""
    return Path(tempfile.gettempdir())


def force_delete(tail: list[str]) -> bool:
    shorts = "".join(w[1:] for w in tail if re.fullmatch(r"-[a-zA-Z]+", w))
    longs = {w for w in tail if w.startswith("--")}
    deleting = "D" in shorts or "d" in shorts or "--delete" in longs
    return "D" in shorts or deleting and ("f" in shorts or "--force" in longs)


def count_files(folder: Path, limit: int) -> int:
    seen = 0
    for _, _, files in os.walk(folder):
        seen += len(files)
        if seen >= limit:
            break
    return seen


def main() -> int:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    if not command:
        return 0
    try:
        reason = Guard(Path(event.get("cwd") or os.getcwd())).check(command)
    except Exception as error:  # 지킴이가 망가져도 모든 명령을 막지는 않는다
        print(f"[위험 명령 지킴이] 검사 못 함: {error}", file=sys.stderr)
        return 0
    if reason:
        print(f"[위험 명령 지킴이] 막음: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
