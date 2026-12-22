"""`.shine/` 상태 파일을 여러 세션이 함께 쓰기 위한 잠금과 바꿔 쓰기. 표준 라이브러리만 사용.

잠금은 운영체제가 쥔다. 쓰던 프로그램이 죽으면 저절로 풀려 남는 잠금이 없다.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Callable, Iterator

from gitcmd import git

LOCK_WAIT_SECONDS = 30
BOARD_FILE = ".shine/board.json"  # 현황판 자료(board.py가 쓰고, settings.py가 통합 분기 이름을 읽는다)
RETRY_SECONDS = 0.05


def shared_root(root: Path) -> Path:
    """워크트리에서 불러도 상태 파일은 저장소 본체의 것 하나다(git에 매이지 않아 본체에만 있다)."""
    done = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    common = Path(done.stdout.strip()) if done.returncode == 0 else Path()
    return common.parent if common.name == ".git" else root


def try_lock(handle: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """path가 있는 폴더의 상태 파일을 혼자 쓴다. 읽고-고치고-쓰기를 통째로 감쌀 것."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path.parent / "state.lock", os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while not try_lock(handle):
            if time.monotonic() > deadline:
                raise TimeoutError(f"{path.name}: 다른 세션이 {LOCK_WAIT_SECONDS}초 넘게 쓰고 있음. 다시 부를 것")
            time.sleep(RETRY_SECONDS)
        yield
    finally:
        os.close(handle)  # 닫으면 잠금도 풀린다


@contextlib.contextmanager
def hold(path: Path, wait: float = 0) -> Iterator[bool]:
    """path를 혼자 쥔다(wait초까지 기다림). 쥐었는지 돌려준다. 프로그램이 죽으면 운영체제가 푼다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + wait
        while not (mine := try_lock(handle)) and time.monotonic() < deadline:
            time.sleep(RETRY_SECONDS)
        yield mine
    finally:
        os.close(handle)


def read_json(path: Path) -> dict | None:
    """JSON 파일 내용. 파일이 없으면 None."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def write_json(path: Path, data: dict) -> None:
    """읽는 쪽이 반쯤 쓴 파일을 보지 않게 통째로 바꾼다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}.part")  # 잠금 없이 쓰는 곳도 있어 프로그램마다 다른 이름
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    when_readable(lambda: os.replace(part, path))


def remove(path: Path) -> None:
    when_readable(lambda: path.unlink(missing_ok=True))


def when_readable(change: Callable[[], None]) -> None:
    """윈도우: 다른 프로그램이 읽는 순간에는 바꾸거나 지우지 못하므로 잠깐 뒤 다시 한다."""
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            return change()
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(RETRY_SECONDS)
