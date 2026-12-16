"""에디터 자리의 임대 시간과, 만료돼 거둔 자리의 변경 보관(crew.py pool). 표준 라이브러리만 사용.

임대는 자리 잠금(<자리>.lock) 옆의 <자리>.lease에 적는다. 잠금 파일의 모양은 그대로라 옛 도구와 섞여 돌아도 된다.
도구가 자리에서 일하는 동안은 <자리>.use를 운영체제 잠금으로 쥔다. 프로그램이 죽으면 저절로 풀린다.
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import batch
import settings
import shine_files

LEASE_MINUTES = 20  # 설정이 없을 때. 시험 한 번(새로 고침·EditMode·씬)이 보통 10~15분
AFTER_TEST_MINUTES = 5
MAX_KEEP_MINUTES = 24 * 60


def now() -> datetime:
    return datetime.now()


def minutes(root: Path) -> int:
    return settings.count(root, "editors", "leaseMinutes", LEASE_MINUTES)


def after_test_minutes(root: Path) -> int:
    return settings.count(root, "editors", "leaseAfterTestMinutes", AFTER_TEST_MINUTES)


# ---------- 임대 ----------
@dataclass
class Lease:
    until: datetime
    why: str = ""  # 잡은 쪽이 길게 쓰는 이유(pool keep)
    note: str = ""  # 도구가 적는 말(거두기를 미룬 이유, 옮길 생성물)

    @property
    def left(self) -> float:
        """남은 분. 0 이하면 만료."""
        return (self.until - now()).total_seconds() / 60

    @property
    def kept(self) -> bool:
        return bool(self.why) and self.left > 0


def read(lock: Path) -> Lease | None:
    """이 잠금의 임대. 옛 도구가 잡았거나 앞사람의 임대가 남은 것이면 None."""
    try:
        data = json.loads(lock.with_suffix(".lease").read_text(encoding="utf-8"))
        if data["lock"] != lock.read_text(encoding="utf-8"):
            return None
        return Lease(datetime.fromisoformat(data["until"]), data["why"], data["note"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(lock: Path, length: float, why: str = "", note: str = "") -> Lease:
    """지금부터 length분. using 안에서 부른다."""
    lease = Lease(now() + timedelta(minutes=length), why, note)
    shine_files.write_json(lock.with_suffix(".lease"), {**asdict(lease), "until": lease.until.isoformat(), "lock": lock.read_text(encoding="utf-8")})
    return lease


def renew(lock: Path, length: float) -> Lease:
    """도구로 썼으니 다시 length분. pool keep으로 더 길게 잡아 둔 것은 줄이지 않는다."""
    old = read(lock)
    if old and old.kept:
        return write(lock, max(old.left, length), old.why)
    return write(lock, length)


def using(lock: Path, wait: float = 0) -> contextlib.AbstractContextManager[bool]:
    """자리에서 도구가 일하는 동안 쥔다. 쥐었는지 돌려준다. 쥔 동안은 만료돼도 아무도 거두지 못한다."""
    return batch.hold(lock.with_suffix(".use"), wait)


# ---------- 커밋 안 한 변경 ----------
def names(tree: Path, *args: str) -> list[str]:
    return [name for name in batch.must(tree, *args).split("\0") if name]


def changes(tree: Path, ignore: list[str]) -> list[str]:
    """커밋 안 한 변경과 추적 안 된 파일. 에디터가 늘 건드려 버려도 되는 것(ignore)만 있으면 빈 목록. git이 실패하면 RuntimeError."""
    found = (names(tree, "diff", "--name-only", "--no-renames", "-z", "HEAD")
             + names(tree, "ls-files", "--others", "--exclude-standard", "-z"))
    return found if any(not any(fnmatch.fnmatch(name, pattern) for pattern in ignore) for name in found) else []


def save(root: Path, tree: Path, slot: str, who: str, files: list[str]) -> Path:
    """커밋 안 한 것을 패치와 파일 사본으로 남긴다. 하나라도 못 남기면 OSError·RuntimeError(그때는 거두지 않는다)."""
    label = f"{now():%m%d-%H%M%S}-{slot}-{Path(batch.file_of(who)).stem}"
    place = folder(root, "saved", label)
    place.mkdir(parents=True)
    try:
        patch = subprocess.run(["git", "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-color", "HEAD"], cwd=tree, capture_output=True)
        if patch.returncode != 0:
            raise RuntimeError(patch.stderr.decode("utf-8", errors="replace").strip()[-300:])
        (place / "changes.patch").write_bytes(patch.stdout)
        for name in files:
            if (tree / name).is_file():  # 지운 파일은 패치에만 있다. 안에 든 다른 저장소 폴더는 아무도 지우지 않는다
                copy = place / "files" / name
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tree / name, copy)
        head = batch.must(tree, "rev-parse", "HEAD")
        (place / "README.txt").write_text(
            f"{who}가 {slot}에 남긴 커밋 안 한 변경 {len(files)}개\n꺼내 둔 커밋: {head}\n"
            "files = 바뀌거나 새로 생긴 파일 그대로(내 워크트리에 덮어쓴다), changes.patch = git apply로 넣는 차이(지운 파일 포함)\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise
    return place


def keep_commit(root: Path, tree: Path, slot: str) -> str:
    """자리에서 바로 커밋해 어느 분기에도 없는 커밋이면 분기로 남기고 그 이름. 없으면 빈 글."""
    if batch.must(tree, "for-each-ref", "--count=1", "--contains", "HEAD", "refs/"):
        return ""
    name = f"saved/{now():%m%d-%H%M%S}-{slot}"
    batch.must(tree, "branch", name, "HEAD")
    return name


# ---------- 거둔 기록 ----------
def folder(root: Path, *parts: str) -> Path:
    return root.joinpath(".git", "editor-pool", *parts)


def reclaimed(root: Path, who: str) -> list[str]:
    """이 이름이 잡고 있다가 거둬진 자리들의 알림."""
    path = folder(root, "reclaimed", batch.file_of(who))
    return json.loads(path.read_text(encoding="utf-8"))["notices"] if path.exists() else []


def remember_reclaimed(root: Path, who: str, notice: str) -> None:
    path = folder(root, "reclaimed", batch.file_of(who))
    with shine_files.locked(path):
        shine_files.write_json(path, {"notices": [*reclaimed(root, who), notice]})


def forget_reclaimed(root: Path, who: str) -> None:
    shine_files.remove(folder(root, "reclaimed", batch.file_of(who)))
