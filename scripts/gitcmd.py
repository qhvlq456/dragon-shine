"""git을 부르는 공통 함수. git 프로그램은 여기서만 띄운다(다른 도구는 git·patient·must를 부른다). 표준 라이브러리만 사용."""

from __future__ import annotations

import hashlib
import re
import subprocess
import time
from pathlib import Path
from typing import Callable

# 다른 프로그램(백신 등)이 git 파일을 잠깐 쥐고 있을 때 나는 글. git은 0.1초도 안 기다리고 끝난다.
HELD_FILE = re.compile(r"unable to write|could not write|couldn't set '|unable to create '.*\.lock'|unable to unlink", re.IGNORECASE)
HELD_PAUSES = (0.2, 0.5, 1, 2, 4)



def clipped(text: str, limit: int = 1500) -> str:
    """긴 오류를 줄인다. 앞 3분의 1(첫 줄의 예외 이름)과 끝(마지막 위치)을 함께 남긴다."""
    text = text.strip()
    head = limit // 3
    return text if len(text) <= limit else text[:head] + "\n…(가운데 줄임)…\n" + text[-(limit - head):]


def git(cwd: Path | None, *args: str, stdin: str | bytes | None = None, binary: bool = False,
        timeout: float | None = None) -> subprocess.CompletedProcess:
    """git을 한 번 부른다. 실패해도 예외 없이 결과를 돌려준다(returncode로 본다).
    cwd = 돌릴 폴더(없는 폴더면 OSError). None이면 지금 폴더: 폴더를 `-C`로 넘겨 없는 폴더도 실패 결과로 받고 싶을 때.
    binary = 글로 풀지 않고 바이트 그대로(패치·엑셀). timeout = 이 초가 지나면 subprocess.TimeoutExpired."""
    if binary:
        return subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, timeout=timeout)
    return subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def patient(cwd: Path, *args: str, stdin: str | None = None, undo: Callable[[], None] | None = None) -> subprocess.CompletedProcess[str]:
    """git 파일이 잠깐 잠겨 쓰지 못한 것이면 기다렸다가 다시 한다. 한글 파일 이름도 그대로 나온다. undo = 다시 하기 전에 반쯤 한 것을 지우는 일."""
    def once() -> subprocess.CompletedProcess[str]:
        return git(cwd, "-c", "core.quotepath=false", *args, stdin=stdin)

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
    """patient로 부르고, 실패하면 RuntimeError."""
    done = patient(cwd, *args, **options)
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def worktrees(root: Path) -> list[tuple[Path, str]]:
    """워크트리 폴더와 꺼내 둔 분기(없으면 빈 글). 저장소 본체가 맨 앞."""
    found: list[tuple[Path, str]] = []
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("worktree "):
            found.append((Path(line.removeprefix("worktree ").strip()), ""))
        elif line.startswith("branch refs/heads/") and found:
            found[-1] = (found[-1][0], line.removeprefix("branch refs/heads/"))
    return found


def tracked_changes(tree: Path) -> int:
    """커밋 안 한 변경 수(추적 안 된 파일은 빼고)."""
    out = git(tree, "status", "--porcelain", "--untracked-files=no").stdout
    return len([line for line in out.splitlines() if line.strip()])


def content_key(cwd: Path, commit: str, paths: list[str]) -> str:
    """시험에 쓰이는 폴더들의 내용 지문. 문서만 바뀐 커밋은 같은 지문이다."""
    digest = hashlib.sha256()
    for path in paths or ["."]:
        spec = f"{commit}^{{tree}}" if path == "." else f"{commit}:{path}"
        digest.update(f"{path} {patient(cwd, 'rev-parse', '-q', '--verify', spec).stdout.strip()}\n".encode())
    return digest.hexdigest()[:24]
