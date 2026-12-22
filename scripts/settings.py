"""프로젝트 설정(shine.config.json)을 찾고 읽는 한 곳. 자리와 무거운 시험의 개수도 여기서 읽는다. 표준 라이브러리만 사용.

설정 파일을 찾는 자리(CONFIG_CANDIDATES)와 읽는 법은 여기에만 둔다: 폴더의 파일은 config_file·read_file,
커밋의 파일은 read, 다른 길(통합 분기 먼저 등)은 first에 읽는 함수를 넘긴다.

개수는 컴퓨터 전체에서 하나여야 하므로 부른 분기가 아니라 통합 분기(origin)의 설정을 본다. 값이 없거나
1 이상의 정수가 아니면 짐작하지 않고, 어디에 무엇을 적을지 알려 주며 멈춘다.
"""

from __future__ import annotations

import json
import re
import string
from pathlib import Path
from typing import Callable

import shine_files
from gitcmd import git

CONFIG_CANDIDATES = ("shine.config.json", "docs/shine.config.json", "Docs/shine.config.json")
POOL_NAME = re.compile(r"pool_[a-z]")


class SettingError(Exception):
    """설정이 없거나 잘못됨. 글에 고칠 파일과 값이 들어 있다."""


def first(text_of: Callable[[str], str]) -> tuple[str, dict]:
    """후보 자리를 차례로 읽어(text_of(자리) = 그 파일의 글, 없으면 빈 글) 처음 있는 설정의 자리와 내용. 없으면 빈 값."""
    for where in CONFIG_CANDIDATES:
        body = text_of(where)
        if body:
            return where, json.loads(body)
    return "", {}


def read(cwd: Path, commit: str) -> tuple[str, dict]:
    """그 커밋의 설정 파일 경로와 내용. 없으면 빈 값."""
    def shown(where: str) -> str:
        done = git(cwd, "show", f"{commit}:{where}")
        return done.stdout if done.returncode == 0 else ""

    return first(shown)


def config_file(folder: Path) -> Path | None:
    """그 폴더에 놓인 설정 파일. 없으면 None."""
    return next((folder / where for where in CONFIG_CANDIDATES if (folder / where).is_file()), None)


def read_file(folder: Path) -> dict:
    """그 폴더에 놓인 설정 파일의 내용(커밋이 아니라 지금 파일). 없으면 빈 값."""
    path = config_file(folder)
    return json.loads(path.read_text(encoding="utf-8")) if path else {}


def batch(cwd: Path, commit: str) -> dict:
    """그 커밋의 설정에서 묶음 시험(batch) 칸."""
    return read(cwd, commit)[1].get("batch", {})


def integrate(root: Path, *given: str) -> str:
    """지금 통합 분기 이름. 이름은 여러 곳에 적혀 늦게 바뀐다(옛 분기 설정·현황판·본체 main).
    적힌 이름 중 분기가 있고 그 분기의 설정도 자기를 가리키는 것 가운데 가장 최근 커밋인 것. 없으면 있는 첫 이름, 그것도 없으면 빈 글.
    2026-12-18: 현황판에 남은 옛 이름(claude/m3-integrate)을 꺼내다 `checkout --detach`가 실패했다."""
    names = [*given, *(named(read(root, ref)[1]) for ref in ("HEAD", "origin/main")), (shine_files.read_json(root / shine_files.BOARD_FILE) or {}).get("integrate", "")]
    found = []
    for name in dict.fromkeys(n for n in names if n):
        ref = tip_ref(root, name)
        if ref:
            found.append((named(read(root, ref)[1]) == name, git(root, "log", "-1", "--format=%ct", ref).stdout.strip(), name))
    valid = [item for item in found if item[0]]
    return max(valid)[2] if valid else (found[0][2] if found else "")


def named(config: dict) -> str:
    return config.get("batch", {}).get("integrate", "")


def tip_ref(root: Path, name: str) -> str:
    for ref in (f"refs/remotes/origin/{name}", f"refs/heads/{name}"):
        if git(root, "rev-parse", "-q", "--verify", ref).returncode == 0:
            return ref
    return ""


def source(root: Path) -> str:
    """개수를 읽을 커밋: 통합 분기. 통합 분기를 쓰지 않는 프로젝트는 본체가 꺼낸 커밋."""
    name = integrate(root, *(named(read(Path.cwd(), "HEAD")[1]),))
    return tip_ref(root, name) if name else "HEAD"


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
