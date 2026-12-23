"""지금 남은 메모리. 표준 라이브러리만 사용."""

from __future__ import annotations

import ctypes
import os
import subprocess

GB = 2 ** 30


class _Status(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "extended")]


def free_gb() -> float | None:
    """남은 실제 메모리(GB). 알 수 없는 운영체제면 None."""
    if os.name == "nt":
        status = _Status(size=ctypes.sizeof(_Status))
        return status.free / GB if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / GB
    except (ValueError, OSError):
        return None


class _Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
    _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32)] + [
        (name, ctypes.c_size_t) for name in ("peak_set", "working_set", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
                                             "pagefile", "peak_pagefile", "private")]


def process_gb(pid: int) -> float | None:
    """그 프로세스가 쥔 메모리(GB): 윈도우는 전용 메모리, 그 밖은 상주 메모리. 못 재면 None."""
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000 | 0x0010, False, pid)  # 정보 조회(제한) | 메모리 읽기
        if not handle:
            return None
        try:
            counters = _Counters(size=ctypes.sizeof(_Counters))
            done = ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size)
            return counters.private / GB if done else None
        finally:
            kernel.CloseHandle(handle)
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return int(out) * 1024 / GB if out.isdigit() else None

