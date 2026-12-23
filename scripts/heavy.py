"""무거운 시험을 컴퓨터 전체에서 정한 개수만 돌린다(crew.py heavy = 맨 아래 cmd_heavy). 표준 라이브러리만 사용.

온 순서대로 번호표를 뽑고, 빈 자리가 있으며 묶음의 PlayMode 시험이 없을 때 시작한다. 자리마다 쓰는 스레드가 달라 서로 겹치지 않는다. 번호표는 운영체제 잠금으로 쥐므로
주인 프로세스가 죽으면 저절로 사라진다. 명령과 그 자식은 Windows 작업 개체(Job Object)에 묶어 스레드 수와 우선순위를
누르고, 주인이 죽거나 명령이 끝나면 남은 자식까지 함께 끝낸다.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO, Callable, Iterator

import settings
import shine_files
from gitcmd import git
from shine_files import locked, try_lock
from tell import say

FOLDER_ENV = "DRAGON_SHINE_HEAVY_DIR"  # 시험에서 진짜 줄과 섞이지 않게 바꾸는 자리
TICKET_ENV = "DRAGON_SHINE_HEAVY_TICKET"  # 이미 자리 안에서 부른 명령인지 아는 표시
QUEUE, PLAY = "queue", "play"
HELD_BYTE = 1 << 30  # 윈도우 잠금은 잠근 글자를 남이 못 읽게 하므로 내용이 없는 먼 곳을 잠근다
POLL_SECONDS = 1.0
TIMED_OUT = 124
# 빌드 프로세스와 C# 컴파일 서버를 다른 세션과 같이 쓰면 일이 제한 밖에서 돈다
CHILD_ENV = {"MSBUILDDISABLENODEREUSE": "1", "UseSharedCompilation": "false"}


def folder() -> Path:
    return Path(os.environ.get(FOLDER_ENV) or Path.home() / ".dragon-shine" / "heavy")


# ---------- 번호표 ----------
def is_held(path: Path) -> bool:
    """주인이 살아 있는 번호표인가."""
    try:
        handle = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        os.lseek(handle, HELD_BYTE, os.SEEK_SET)
        return not try_lock(handle)
    finally:
        os.close(handle)


def live(kind: str) -> list[tuple[Path, dict]]:
    """살아 있는 번호표(앞에서부터). 주인이 죽은 것은 지운다. locked 안에서 부른다."""
    found = []
    for path in sorted((folder() / kind).glob("*.json")):
        if is_held(path):
            found.append((path, json.loads(path.read_text(encoding="utf-8"))))
        else:
            path.unlink(missing_ok=True)
    return found


@dataclass
class Limit:
    """한 번에 돌 개수와 하나가 쓸 스레드 수(설정 heavy)."""

    slots: int
    threads: int


class Ticket:
    def __init__(self, kind: str, who: str, what: str, slots: int = 1) -> None:
        self.info = {"who": who, "what": what, "pid": os.getpid(), "since": f"{datetime.now():%Y-%m-%dT%H:%M:%S}", "running": False, "slots": slots}
        with locked(folder() / "state"):
            taken = live(kind)
            number = int(taken[-1][0].stem) + 1 if taken else 1
            self.path = folder() / kind / f"{number:09}.json"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.lseek(self.handle, HELD_BYTE, os.SEEK_SET)
            try_lock(self.handle)
            self.write()

    def write(self) -> None:
        os.lseek(self.handle, 0, os.SEEK_SET)
        os.ftruncate(self.handle, 0)
        os.write(self.handle, json.dumps(self.info, ensure_ascii=False).encode("utf-8"))

    def start(self, slots: int | None = None) -> str:
        """시작할 수 있으면 '도는 중'으로 적고 빈 글, 아니면 기다리는 이유. slots를 주면 이 표의 동시 수를 그 값으로 고쳐 적는다."""
        with locked(folder() / "state"):
            if slots and slots != self.info["slots"]:
                self.info["slots"] = slots
                self.write()
            queue = live(QUEUE)
            reason = blocked_by(self.path, queue, live(PLAY))
            if not reason:
                taken = {info["lane"] for _, info in queue if info["running"]}
                lane = min(set(range(self.info["slots"])) - taken)
                self.info.update(running=True, lane=lane, since=f"{datetime.now():%Y-%m-%dT%H:%M:%S}")
                self.write()
            return reason

    def drop(self) -> None:
        with locked(folder() / "state"):
            os.close(self.handle)
            self.path.unlink(missing_ok=True)


def blocked_by(path: Path, queue: list[tuple[Path, dict]], plays: list[tuple[Path, dict]]) -> str:
    ahead = [info for other, info in queue if other < path]
    slots = next(info["slots"] for other, info in queue if other == path)
    running = sum(info["running"] for _, info in queue)
    if running >= slots or not all(info["running"] for info in ahead):
        return f"앞에 {', '.join(info['who'] for info in ahead)}"
    return f"{plays[0][1]['who']}의 PlayMode 시험이 끝나야 함" if plays else ""


@contextlib.contextmanager
def playing(who: str) -> Iterator[None]:
    """이 안에서는 무거운 시험이 새로 시작하지 않는다. 이미 도는 것은 기다리지 않는다."""
    ticket = Ticket(PLAY, who, "PlayMode")
    try:
        yield
    finally:
        ticket.drop()


def describe() -> str:
    """지금 도는 것과 기다리는 순서·이유 한 줄(pool show)."""
    with locked(folder() / "state"):
        queue, plays = live(QUEUE), live(PLAY)
    running = [info for _, info in queue if info["running"]]
    waiting = [f"{info['who']}({blocked_by(path, queue, plays)})" for path, info in queue if not info["running"]]
    now = [f"{info['who']} {(datetime.now() - datetime.fromisoformat(info['since'])).total_seconds() / 60:.0f}분째 `{info['what'][:60]}`" for info in running]
    return f"[무거운 시험] 도는 중: {', '.join(now) or '없음'} | 기다림: " + (" → ".join(waiting) or "없음")


# ---------- 자리 ----------
class Seat:
    def __init__(self, ticket: str, waited: float, threads: int) -> None:
        self.ticket, self.waited, self.threads = ticket, waited, threads

    def run(self, command: list[str], cwd: Path, out: IO | None = None, limit: float | None = None) -> int:
        """명령을 제한 안에서 돌리고 종료 코드를 돌려준다. out을 주면 나온 글을 거기에 모은다. limit초를 넘으면 자식까지 끝낸다."""
        env = {**os.environ, **CHILD_ENV, TICKET_ENV: self.ticket}
        program = [shutil.which(command[0]) or command[0], *command[1:]]
        with started(program, self.threads, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT if out else None) as child:
            try:
                code = child.wait(limit)
            except subprocess.TimeoutExpired:
                if out:
                    out.write(f"\n{limit / 60:.0f}분 안에 끝나지 않아 멈춤\n".encode("utf-8"))
                return TIMED_OUT
        return code - (1 << 32) if code >= 1 << 31 else code  # sys.exit는 부호 있는 수만 그대로 넘긴다


@contextlib.contextmanager
def seat(who: str, what: str, limit: Callable[[], Limit], say: Callable[[str], None]) -> Iterator[Seat]:
    """차례가 올 때까지 기다렸다가 자리를 준다. 이미 자리 안이면 자기 자신을 기다리지 않고 그 자리의 스레드를 그대로 쓴다."""
    outer = os.environ.get(TICKET_ENV)
    if outer and is_held(Path(outer)):
        yield Seat(outer, 0, my_threads())
        return
    wanted, mine = limit(), my_threads()
    ticket = Ticket(QUEUE, who, what, wanted.slots)
    try:
        begun, told = time.monotonic(), ""
        while reason := ticket.start(wanted.slots):
            if reason != told:
                say(f"[무거운 시험] 기다림: {reason}")
                told = reason
            time.sleep(POLL_SECONDS)
            wanted = fresh(limit, wanted)
        yield Seat(str(ticket.path), time.monotonic() - begun if told else 0, lane_threads(mine, wanted.threads, ticket.info["lane"]))
    finally:
        ticket.drop()


def fresh(limit: Callable[[], Limit], last: Limit) -> Limit:
    """기다리는 동안 설정을 다시 읽는다. 2026-12-23: 동시 수를 2로 올렸는데 그 전에 줄에 선 표가 1을 들고 있어
    맨 앞 표 뒤로 모두 하나씩만 돌았다. 설정을 못 읽으면 앞 값을 그대로 쓴다."""
    try:
        return limit()
    except settings.SettingError:
        return last


# ---------- 제한 ----------
def lane_threads(available: int, count: int, lane: int) -> int:
    """lane번째 자리가 쓸 스레드 비트. 뒤에서부터 count개씩 나눠 겹치지 않게 하고, 앞쪽 코어는 에디터와 시스템 몫으로 비워 둔다."""
    bits = [bit for bit in reversed(range(available.bit_length())) if available >> bit & 1]
    return sum(1 << bit for bit in bits[lane * count:(lane + 1) * count])


if os.name == "nt":
    from ctypes import wintypes

    CREATE_SUSPENDED = 0x4
    BELOW_NORMAL = 0x4000
    LIMIT_AFFINITY, LIMIT_PRIORITY, KILL_ON_CLOSE = 0x10, 0x20, 0x2000
    EXTENDED_LIMITS = 9
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _kernel.CreateJobObjectW.restype = _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    class _Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                    ("min_set", ctypes.c_size_t), ("max_set", ctypes.c_size_t), ("active", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class _Extended(ctypes.Structure):
        _fields_ = [("basic", _Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    def _check(done: int) -> None:
        if not done:
            raise ctypes.WinError(ctypes.get_last_error())

    def my_threads() -> int:
        mine, system = ctypes.c_size_t(), ctypes.c_size_t()
        _check(_kernel.GetProcessAffinityMask(_kernel.GetCurrentProcess(), ctypes.byref(mine), ctypes.byref(system)))
        return mine.value

    @contextlib.contextmanager
    def started(program: list[str], threads: int, **options) -> Iterator[subprocess.Popen]:
        job = _kernel.CreateJobObjectW(None, None)
        _check(job)
        try:
            limits = _Extended()
            limits.basic.flags = LIMIT_AFFINITY | LIMIT_PRIORITY | KILL_ON_CLOSE
            limits.basic.affinity = threads
            limits.basic.priority = BELOW_NORMAL
            _check(_kernel.SetInformationJobObject(job, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))
            # 멈춘 채로 만들어 묶은 뒤 풀어야, 묶기 전에 자식을 낳아 빠져나가지 못한다
            child = subprocess.Popen(program, creationflags=CREATE_SUSPENDED, **options)
            try:
                _check(_kernel.AssignProcessToJobObject(job, int(child._handle)))
            except OSError:
                child.kill()
                raise
            _ntdll.NtResumeProcess(int(child._handle))
            yield child
        finally:
            _kernel.CloseHandle(job)  # 남은 자식도 여기서 끝난다
else:
    import signal

    def my_threads() -> int:
        if hasattr(os, "sched_getaffinity"):
            return sum(1 << bit for bit in os.sched_getaffinity(0))
        return (1 << (os.cpu_count() or 1)) - 1

    @contextlib.contextmanager
    def started(program: list[str], threads: int, **options) -> Iterator[subprocess.Popen]:
        def limit() -> None:
            os.nice(5)
            if hasattr(os, "sched_setaffinity"):
                os.sched_setaffinity(0, [bit for bit in range(threads.bit_length()) if threads >> bit & 1])

        child = subprocess.Popen(program, preexec_fn=limit, start_new_session=True, **options)
        try:
            yield child
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)


def limit_of(root: Path) -> Limit:
    """프로젝트 설정(heavy 칸)이 정한 개수. 이 컴퓨터의 스레드보다 많으면 SettingError."""
    limit = Limit(settings.count(root, "heavy", "slots"), settings.count(root, "heavy", "threads"))
    available = my_threads().bit_count()
    if limit.slots * limit.threads > available:
        raise settings.SettingError(f"무거운 시험 {limit.slots}개 × 스레드 {limit.threads}개가 이 컴퓨터의 스레드 {available}개보다 많음. "
                                    'shine.config.json의 "heavy" 칸에서 slots나 threads를 줄일 것')
    return limit


def caller(args: argparse.Namespace) -> tuple[Path, Path, str]:
    """부른 폴더, 기록을 둘 저장소, 줄에 보일 이름."""
    cwd = Path.cwd()
    root = Path(args.root).resolve() if args.root else shine_files.shared_root(cwd)
    return cwd, root, args.who or git(cwd, "branch", "--show-current").stdout.strip() or cwd.name


def cmd_heavy(args: argparse.Namespace) -> int:
    if not args.run:
        say("[실패] 돌릴 명령이 없음: crew.py heavy -- <명령>")
        return 2
    cwd, root, who = caller(args)
    with seat(who, shlex.join(args.run), lambda: limit_of(root), say) as taken:
        return taken.run(args.run, cwd)
