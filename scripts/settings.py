"""자리와 무거운 시험의 개수를 프로젝트 설정(shine.config.json) 한 곳에서 읽는다. 표준 라이브러리만 사용.

개수는 컴퓨터 전체에서 하나여야 하므로 부른 분기가 아니라 통합 분기(origin)의 설정을 본다. 값이 없거나
1 이상의 정수가 아니면 짐작하지 않고, 어디에 무엇을 적을지 알려 주며 멈춘다.
"""

from __future__ import annotations

import json
import re
import string
import subprocess
from pathlib import Path

import board

CONFIG_CANDIDATES = ("shine.config.json", "docs/shine.config.json", "Docs/shine.config.json")
POOL_NAME = re.compile(r"pool_[a-z]")


class SettingError(Exception):
    """설정이 없거나 잘못됨. 글에 고칠 파일과 값이 들어 있다."""


def read(cwd: Path, commit: str) -> tuple[str, dict]:
    """그 커밋의 설정 파일 경로와 내용. 없으면 빈 값."""
    for where in CONFIG_CANDIDATES:
        shown = subprocess.run(["git", "show", f"{commit}:{where}"], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if shown.returncode == 0:
            return where, json.loads(shown.stdout)
    return "", {}


def source(root: Path) -> str:
    """개수를 읽을 커밋: 현황판이나 설정에 적힌 통합 분기. 통합 분기를 쓰지 않는 프로젝트는 본체가 꺼낸 커밋."""
    name = (board.read(root) or {}).get("integrate") or next(
        (found for place in (root, Path.cwd()) if (found := read(place, "HEAD")[1].get("batch", {}).get("integrate"))), "")
    for ref in (f"refs/remotes/origin/{name}", f"refs/heads/{name}") if name else ():
        if subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=root, capture_output=True).returncode == 0:
            return ref
    return "HEAD"


def count(root: Path, section: str, key: str, default: int | None = None) -> int:
    """설정 맨 바깥 section 칸의 key 값(1 이상의 정수). default를 주면 안 적었을 때 그 값."""
    ref = source(root)
    where, data = read(root, ref)
    cell = data.get(section)
    value = cell.get(key) if isinstance(cell, dict) else None
    if type(value) is int and value >= 1:
        return value
    if value is None and default is not None:
        return default
    place = "본체 폴더가 꺼낸 커밋" if ref == "HEAD" else f"{ref.removeprefix('refs/remotes/').removeprefix('refs/heads/')} 분기"
    now = "칸이 없음" if value is None else f"지금 값 {json.dumps(value, ensure_ascii=False)}"
    raise SettingError(f'{place}의 {where or "shine.config.json"} 맨 바깥에 "{section}": {{"{key}": 개수}}를 1 이상의 정수로 적을 것({now}, 저장소 {root})')


def slot_names(pool: int) -> list[str]:
    """자리 이름은 여기서만 만든다."""
    if pool > len(string.ascii_lowercase):
        raise SettingError(f'"editors": {{"pool": {pool}}}은 너무 많음. {len(string.ascii_lowercase)}개까지')
    return [f"pool_{letter}" for letter in string.ascii_lowercase[:pool]]


def pool_slots(root: Path) -> list[str]:
    return slot_names(count(root, "editors", "pool"))
