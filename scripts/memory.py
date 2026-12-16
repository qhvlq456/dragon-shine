"""지금 남은 메모리. 표준 라이브러리만 사용."""

from __future__ import annotations

import ctypes
import os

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
