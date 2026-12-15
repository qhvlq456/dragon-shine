"""에디터 확인 창 지킴이. 유니티의 "Moving file failed" 창에서 다시 시도를 대신 누른다.

왜: 다른 프로그램이 Library 캐시 파일을 잠깐 잡으면 유니티가 이 창을 띄우고 멈춘다. 잠깐 뒤 다시 시도하면
풀리는데, 사람이 누를 때까지 테스트와 대기 줄이 모두 멈췄다(2026-12-15).
다른 창(씬 저장 여부 등)은 내용을 골라야 하므로 누르지 않는다. 강제 종료·취소도 누르지 않는다.

사용: python scripts/dialog_guard.py watch   # 유니티가 모두 꺼질 때까지 지켜봄(하나만 돎)
      python scripts/dialog_guard.py once    # 지금 한 번만
기록: ~/.claude/.dialog-guard/log.txt       끄기: 환경변수 DIALOG_GUARD_OFF=1
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

TITLE = "Moving file failed"
RETRY_LABELS = ("Try Again",)
EDITOR_EXE = "unity.exe"
POLL_SECONDS = 3
IDLE_EXIT_SECONDS = 600
MAX_TRIES = 20            # 이만큼 눌러도 계속 뜨면 잠깐 잡힌 것이 아니다 → 사람이 봐야 함
TRY_WINDOW_SECONDS = 300
LOG = Path.home() / ".claude" / ".dialog-guard" / "log.txt"
MUTEX = "dragon-shine-dialog-guard"
BM_CLICK = 0x00F5
ERROR_ALREADY_EXISTS = 183
QUERY_LIMITED = 0x1000


def log(text: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"{datetime.now().isoformat(timespec='seconds')} {text}\n")


def may_press(times: list[float], now: float) -> bool:
    """최근 TRY_WINDOW_SECONDS 안에 누른 횟수가 한도 아래인가."""
    return sum(1 for t in times if now - t < TRY_WINDOW_SECONDS) < MAX_TRIES


def wants_press(title: str, exe: str, labels: list[str]) -> str | None:
    """눌러야 할 단추 글자. 이 창이 아니면 None."""
    if title != TITLE or exe.lower() != EDITOR_EXE:
        return None
    return next((x for x in labels if x.replace("&", "") in RETRY_LABELS), None)


class Windows:
    """Win32 창 읽기. 윈도우에서만 만든다."""

    def __init__(self) -> None:
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.user.EnumWindows.argtypes = [self.proc, wintypes.LPARAM]
        self.user.EnumChildWindows.argtypes = [wintypes.HWND, self.proc, wintypes.LPARAM]
        self.user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user.IsWindowVisible.argtypes = [wintypes.HWND]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

    def text(self, hwnd: int) -> str:
        buffer = ctypes.create_unicode_buffer(1024)
        self.user.GetWindowTextW(hwnd, buffer, 1024)
        return buffer.value

    def top(self) -> list[int]:
        found: list[int] = []
        self.user.EnumWindows(self.proc(lambda h, _: bool(found.append(h)) or True), 0)
        return [h for h in found if self.user.IsWindowVisible(h)]

    def children(self, hwnd: int) -> list[int]:
        found: list[int] = []
        self.user.EnumChildWindows(hwnd, self.proc(lambda h, _: bool(found.append(h)) or True), 0)
        return found

    def exe(self, hwnd: int) -> str:
        pid = wintypes.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = self.kernel.OpenProcess(QUERY_LIMITED, False, pid.value)
        if not handle:
            return ""
        buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size))
        self.kernel.CloseHandle(handle)
        return Path(buffer.value).name if ok else ""

    def press(self, hwnd: int) -> None:
        self.user.PostMessageW(hwnd, BM_CLICK, 0, 0)


def sweep(win, times: list[float], now: float) -> int:
    """열린 창을 한 번 훑어 누른 수를 돌려준다."""
    pressed = 0
    for hwnd in win.top():
        if win.text(hwnd) != TITLE:
            continue
        kids = {win.text(k): k for k in win.children(hwnd)}
        label = wants_press(TITLE, win.exe(hwnd), list(kids))
        if label is None:
            continue
        detail = next((t for t in kids if t.startswith("Moving ")), "").replace("\r", "").replace("\n", " ")
        if not may_press(times, now):
            if not times or times[-1] != -1:
                log(f"[사람 확인] {MAX_TRIES}번 눌러도 계속 뜸, 멈춤: {detail}")
                times.append(-1)
            continue
        win.press(kids[label])
        times.append(now)
        pressed += 1
        log(f"다시 시도 누름: {detail}")
    return pressed


def editor_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EDITOR_EXE}", "/NH"], capture_output=True, text=True,
                         errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return EDITOR_EXE in out.lower()


def watch() -> int:
    win = Windows()
    win.kernel.CreateMutexW(None, False, MUTEX)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0
    times: list[float] = []
    seen = checked = time.monotonic()
    while True:
        now = time.monotonic()
        sweep(win, times, now)
        if now - checked > 60:
            checked = now
            if editor_running():
                seen = now
            elif now - seen > IDLE_EXIT_SECONDS:
                return 0
        time.sleep(POLL_SECONDS)


def start_background() -> None:
    """풀 자리를 잡을 때 부른다. 이미 돌면 새 것이 스스로 끝난다."""
    if os.name != "nt" or os.environ.get("DIALOG_GUARD_OFF"):
        return
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "watch"], creationflags=flags, close_fds=True,
                     cwd=str(Path.home()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    if os.name != "nt" or os.environ.get("DIALOG_GUARD_OFF"):
        sys.exit(0)
    if sys.argv[1:] == ["watch"]:
        sys.exit(watch())
    print(sweep(Windows(), [], time.monotonic()))
