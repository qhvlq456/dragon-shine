"""멈춘 에디터 지킴이(묶음·pool test 공통): 알아채고, 무인으로 닫았다 다시 켠다.

2026-12-24 07:44: PlayMode 첫 틱이 끝없이 돌아 에디터가 답하지 않았고, 정상 닫기 둘 다 실패해 --force로 껐더니
다시 켤 때 'Recovering Scene Backups' 창이 떠 사람이 없으면 멈춰 있었다.
알아채기: 도는 동안 Editor.log가 editors.stallQuietMinutes분(기본 10, 0이면 끔) 조용하고, 에디터 프로세스가 응답 없음.
복구: close → close --discard → close --force(풀 워크트리 에디터만) → 남은 InitTestScene* 지움 → 씬 백업 지움 → open.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

DEFAULT_QUIET_MINUTES = 10
TAIL_LINES = 30
CLOSE_TIMEOUT_SECONDS = 60
CLOSE_WAIT_SECONDS = 90
OPEN_WAIT_SECONDS = 1200
POLL_SECONDS = 5
BACKUP_FOLDER = Path("Temp") / "__Backupscenes"  # 있으면 다시 켤 때 'Recovering Scene Backups' 창이 뜬다
LOCKFILE = Path("Temp") / "UnityLockfile"


class Stalled(Exception):
    """에디터가 멈춰 지금 일을 끝냄. reason은 한 줄 이유."""

    def __init__(self, reason: str, tail: str = "") -> None:
        super().__init__(reason)
        self.reason, self.tail = reason, tail


def editors_cell(root: Path) -> dict:
    import settings  # 설정 읽기는 git을 부른다: 시험에서 바꿔 끼우기 쉽게 여기서만
    cell = settings.read(root, settings.source(root))[1].get("editors")
    return cell if isinstance(cell, dict) else {}


def quiet_minutes(root: Path) -> float:
    """조용하면 멈춤으로 볼 분. 0이면 끔."""
    value = editors_cell(root).get("stallQuietMinutes", DEFAULT_QUIET_MINUTES)
    return float(value) if isinstance(value, (int, float)) and value >= 0 else DEFAULT_QUIET_MINUTES


def log_path(root: Path) -> Path:
    """에디터 로그. 설정 editors.logPath, 없으면 유니티 기본 위치."""
    named = editors_cell(root).get("logPath")
    if isinstance(named, str) and named:
        return Path(os.path.expandvars(named))
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Unity" / "Editor" / "Editor.log"


def tail(path: Path, lines: int = TAIL_LINES) -> str:
    """파일 끝 몇 줄. 못 읽으면 빈 글."""
    try:
        with path.open("rb") as file:
            file.seek(0, os.SEEK_END)
            file.seek(max(0, file.tell() - 64 * 1024))
            text = file.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def last_write(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def responding(pid: int, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> bool | None:
    """창이 응답하는지(Windows 'Not Responding'). 모르면 None."""
    try:
        done = run(["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {pid}).Responding"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return None
    word = (done.stdout or "").strip().lower()
    return True if word == "true" else False if word == "false" else None


class Watch:
    """부를 때마다 멈췄는지 본다. 멈췄으면 한 줄 이유, 아니면 None. 바깥 것은 바꿔 끼울 수 있다(시험)."""

    def __init__(self, minutes: float, log: Path, pid: Callable[[], int | None],
                 clock: Callable[[], float] = time.time, last_write: Callable[[Path], float | None] = last_write,
                 responding: Callable[[int], bool | None] = responding) -> None:
        self.minutes, self.log, self.pid = minutes, log, pid
        self.clock, self.last_write, self.responding = clock, last_write, responding

    def __call__(self) -> str | None:
        if not self.minutes:
            return None
        written = self.last_write(self.log)
        if written is None:
            return None
        quiet = self.clock() - written
        if quiet < self.minutes * 60:
            return None
        pid = self.pid()
        if pid is None or self.responding(pid) is not False:  # 꺼졌으면 다른 검사가 본다. 응답하면 오래 도는 시험일 뿐
            return None
        return f"Editor.log가 {quiet / 60:.0f}분 조용하고 에디터(프로세스 {pid})가 응답 없음"


def for_editor(unity: str, root: Path, tree: Path) -> Watch:
    """그 폴더 에디터를 지키는 Watch(설정 값으로)."""
    import editor_memory
    return Watch(quiet_minutes(root), log_path(root), editor_memory.Restarter(unity, tree, lambda text: None).pid)


def same_folder(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def clean_leftovers(tree: Path) -> list[str]:
    """멈춘 시험이 남긴 InitTestScene*과 씬 백업을 지운다. 무엇을 지웠는지."""
    gone = []
    for path in sorted((tree / "Assets").glob("InitTestScene*")):
        path.unlink(missing_ok=True)
        gone.append(path.name)
    backup = tree / BACKUP_FOLDER
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
        gone.append("씬 백업(복구 창 막음)")
    return gone


def wait_for(check: Callable[[], bool], seconds: float, sleep: Callable[[float], None]) -> bool:
    """check가 참이 될 때까지 기다린다. 기다린 시간은 잠든 만큼으로 센다(시험에서 sleep을 바꿔 끼워도 끝난다)."""
    waited = 0.0
    while not check():
        if waited >= seconds:
            return False
        sleep(POLL_SECONDS)
        waited += POLL_SECONDS
    return True


def recover(unity: str, root: Path, tree: Path, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
            pid: Callable[[], int | None] | None = None, answered: Callable[[], bool] | None = None,
            sleep: Callable[[float], None] = time.sleep) -> list[str]:
    """멈춘 풀 에디터를 닫고 정리해 다시 켠다. 한 일을 줄마다. 메인 폴더 에디터는 절대 건드리지 않는다."""
    if same_folder(tree, root):
        return ["메인 폴더 에디터는 건드리지 않음 — 사람이 볼 것"]
    if pid is None or answered is None:
        import editor_memory
        import unity_editor
        pid = pid or editor_memory.Restarter(unity, tree, lambda text: None).pid
        answered = answered or (lambda: (tree / LOCKFILE).exists() and '"compiling"' in unity_editor.answer(unity, tree, "console", "status"))
    notes = []

    def call(*args: str) -> None:
        try:
            run([unity, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CLOSE_TIMEOUT_SECONDS + 120)
        except (subprocess.TimeoutExpired, OSError) as error:
            notes.append(f"unity {args[0]} 부르지 못함: {error}")

    for flag in ("", "--discard", "--force"):
        call("close", *([flag] if flag else []), "--timeout", str(CLOSE_TIMEOUT_SECONDS), str(tree))
        if wait_for(lambda: pid() is None, CLOSE_WAIT_SECONDS, sleep):
            notes.append(f"닫음(close {flag or '기본'})")
            break
    else:
        return notes + ["⚠ --force로도 닫히지 않음 — 사람이 볼 것"]
    gone = clean_leftovers(tree)
    if gone:
        notes.append("지움: " + ", ".join(gone))
    call("open", str(tree))
    if not wait_for(lambda: pid() is not None and answered(), OPEN_WAIT_SECONDS, sleep):
        return notes + [f"⚠ 다시 켰지만 {OPEN_WAIT_SECONDS // 60}분 안에 답하지 않음 — 창이 떴는지 사람이 볼 것"]
    return notes + ["다시 켬(잠금 파일·응답 확인)"]
