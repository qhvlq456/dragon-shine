"""에디터 풀의 자리 하나: 잡아서 분기 꺼내기, 풀기, 임대가 끝난 자리 거두기."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Iterator

import dialog_guard
import lease
import lock_file
import pool_files
import pool_health
import pool_log
import settings
import shine_files
import tell
import unity_editor
from gitcmd import git, tracked_changes
from tell import say

USE_WAIT_SECONDS = 10  # 다른 명령이 자리를 잠깐 보는 동안 기다릴 시간
OUTSIDE = "설정 밖 자리"


def outside(root: Path, slot: str) -> bool:
    """설정(editors.pool)에서 빠진 풀 자리인가. 그런 자리는 새 묶음·임대를 받지 않는다(쓰던 것은 끝까지 둔다)."""
    return slot != pool_files.MAIN_SLOT and slot not in settings.pool_slots(root)


def skipped(reason: str | None) -> bool:
    """못 잡은 이유가 고장이 아니라 다른 자리로 가면 되는 것인가(사용 중·에디터 꺼짐·설정 밖)."""
    return reason is not None and (reason == "" or reason.startswith((unity_editor.EDITOR_OFF, OUTSIDE)))


def check_out(tree: Path, branch: str) -> str | None:
    """분기를 꺼내고 정말 그 커밋인지 확인한다. 아니면 이유."""
    moved = git(tree, "checkout", "-q", "--detach", branch)
    if moved.returncode != 0:
        return f"{branch}를 꺼내지 못함: {moved.stderr.strip()}"
    return head_mismatch(tree, branch)


def head_mismatch(tree: Path, branch: str) -> str | None:
    """자리에 꺼낸 커밋이 분기 끝과 다르면 이유(옛 코드로 돌린 시험은 모두 헛일)."""
    want = git(tree, "rev-parse", "-q", "--verify", f"{branch}^{{commit}}").stdout.strip()
    head = git(tree, "rev-parse", "HEAD").stdout.strip()
    if want and want == head:
        return None
    return f"자리의 커밋 {head[:8]}이 {branch}의 {want[:8] or '(없음)'}와 다름"


def take_slot(root: Path, slot: str, who: str, branch: str | None) -> str | None:
    """자리 하나를 잡아 브랜치를 꺼낸다. 잡으면 None, 못 잡으면 이유(빈 문자열 = 이미 사용 중, skipped면 다른 자리로)."""
    lock, tree = pool_files.pool_paths(root, slot)
    if not tree.exists():
        return ""
    if outside(root, slot):
        return f"{OUTSIDE}(설정 editors.pool)"
    if slot != pool_files.MAIN_SLOT and (off := unity_editor.editor_off(tree)):
        return off
    if slot == pool_files.MAIN_SLOT and tracked_changes(tree):
        return ""
    length = lease.minutes(root)
    try:
        lock_file.take(lock, who)
    except FileExistsError:
        return ""
    dialog_guard.start_background()
    if not has_lease(slot, who):
        return fill_slot(root, slot, branch)
    with lease.using(lock, USE_WAIT_SECONDS):  # 꺼내는 동안은 거두지 못하게
        lease.write(lock, length)
        problem = fill_slot(root, slot, branch)
        if problem is None:
            lease.write(lock, length)
    return problem


def fill_slot(root: Path, slot: str, branch: str | None) -> str | None:
    """방금 잡은 자리에 브랜치를 꺼낸다. 못 꺼내면 자리를 놓고 이유."""
    lock, tree = pool_files.pool_paths(root, slot)
    if not branch:
        return None
    if slot == pool_files.MAIN_SLOT:
        home = git(tree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        lock.with_suffix(".home").write_text(home, encoding="utf-8")
    else:
        if pool_health.clear_left_index_lock(tree):
            say(f"[풀] {slot}: 끊긴 git이 남긴 index.lock을 치움")
        git(tree, "reset", "-q", "--hard")
        git(tree, "clean", "-qfd", "-e", "Library", "-e", "Temp", "-e", "Logs", "-e", "UserSettings")
    blocked = unity_editor.blank_editor_scene(tree)
    if blocked:
        drop_lock(lock)
        return f"{branch}를 꺼내지 않음: {blocked}"
    wrong = check_out(tree, branch)
    if wrong:
        drop_lock(lock)
        return wrong
    lock.with_suffix(".branch").write_text(branch, encoding="utf-8")
    return None


def drop_lock(lock: Path) -> None:
    """잠금과 거기 딸린 표시를 지운다. 잠금이 맨 나중이라 다음 사람의 표시를 지우지 않는다."""
    for mark in (".branch", ".warned", ".home", ".lease"):
        shine_files.remove(lock.with_suffix(mark))
    shine_files.remove(lock)


def free_slot(root: Path, slot: str) -> str | None:
    """자리를 푼다. 메인 자리는 원래 브랜치로 돌린다. 못 풀면 이유."""
    lock, tree = pool_files.pool_paths(root, slot)
    home_file = lock.with_suffix(".home")
    if slot == pool_files.MAIN_SLOT and home_file.exists():
        changed = tracked_changes(tree)
        if changed:
            return f"메인에 바뀐 파일 {changed}개 — 결과를 내 워크트리로 옮긴 뒤 `git -C {tree} checkout -- .` 하고 다시 free"
        home = home_file.read_text(encoding="utf-8").strip()
        blocked = unity_editor.blank_editor_scene(tree)
        if blocked:
            return f"메인을 {home}로 돌리지 않음: {blocked}"
        back = git(tree, "checkout", "-q", home)
        if back.returncode != 0:
            return f"메인을 {home}로 돌리지 못함: {back.stderr.strip()}"
        home_file.unlink()
    who, when = lock_file.read(lock)
    if when:
        pool_log.record(root, slot, who, pool_log.HOLD, (lock_file.now() - when).total_seconds())
    drop_lock(lock)
    return None


def has_lease(slot: str, who: str) -> bool:
    """임대가 끝나면 거둘 수 있는 자리인가. 메인 자리와 묶음은 거두지 않는다."""
    return slot != pool_files.MAIN_SLOT and who != pool_files.BATCH_WHO


def unsaved(root: Path, tree: Path) -> list[str]:
    """자리에 남은, 버리면 안 되는 커밋 안 한 파일."""
    return lease.changes(tree, settings.batch(root, settings.source(root)).get("generatedIgnore", []))


def reclaim(root: Path, slot: str, by: str) -> bool:
    """임대가 끝나 놀고 있는 자리를 거둔다. 커밋 안 한 것은 먼저 보관한다. 거뒀는지 돌려준다."""
    lock, tree = pool_files.pool_paths(root, slot)
    if not lock.exists() or not tree.exists():
        return False
    with lease.using(lock) as mine:
        if not mine or not lock.exists():  # 도구가 일하는 중이거나 다른 쪽이 먼저 거뒀다
            return False
        who = lock_file.read(lock)[0]
        if not who or not has_lease(slot, who):
            return False
        now = lease.read(lock)
        if now is None:
            lease.write(lock, lease.minutes(root), note="옛 도구로 잡아 이제부터 잼")
            return False
        if now.left > 0:
            return False
        problem, kept = unity_editor.editor_busy(tree), []
        if not problem:
            try:
                if files := unsaved(root, tree):
                    kept.append(f"커밋 안 한 변경 {len(files)}개는 {lease.save(root, tree, slot, who, files)}")
                if commit := lease.keep_commit(root, tree, slot):
                    kept.append(f"자리에서 만든 커밋은 분기 {commit}")
            except (OSError, RuntimeError) as error:
                problem = f"변경을 보관하지 못함: {error}"
        if problem:
            # 기다리는 쪽이 볼 때마다 에디터에 다시 묻지 않도록 조금 늘린다
            lease.write(lock, lease.after_test_minutes(root), note=f"만료됐지만 거두지 않음: {problem}")
            if not now.note.startswith("만료됐지만"):
                tell.announce(root, f"⚠ 풀 {slot}: {who}의 임대가 끝났지만 거두지 않음({problem})")
            return False
        notice = f"{slot}: {who}의 임대가 끝나 {lock_file.now():%m-%d %H:%M}에 {by}가 거둠. " + (", ".join(kept) or "남긴 변경 없음")
        lease.remember_reclaimed(root, who, notice)
        free_slot(root, slot)
    say(f"[풀] {notice}")
    tell.announce(root, f"풀 {notice}")
    return True


@contextlib.contextmanager
def use_slot(root: Path, slot: str, who: str) -> Iterator[str]:
    """내 자리에서 도구로 일하는 동안 쥔다. 쓸 수 없으면 이유, 쓸 수 있으면 빈 글을 준다."""
    lock = pool_files.pool_paths(root, slot)[0]
    with lease.using(lock, USE_WAIT_SECONDS) as mine:
        if not mine:
            yield f"{slot}에서 다른 명령이 일하는 중(시험 중이거나, 임대가 끝나 거두는 중). 끝난 뒤 다시"
        elif not lock.exists() or lock_file.read(lock)[0] != who:
            yield f"{slot}은 이제 {who}의 자리가 아님"
        else:
            yield ""


def holder(root: Path, slot: str) -> str:
    """지금 잡은 이름. 읽는 사이 풀렸으면 빈 글."""
    try:
        return lock_file.read(pool_files.pool_paths(root, slot)[0])[0]
    except FileNotFoundError:
        return ""


def my_slots(root: Path, who: str, only: str | None) -> list[str]:
    return [slot for slot in pool_files.held_slots(root, only) if holder(root, slot) == who]


def release(root: Path, slot: str, who: str) -> str | None:
    """자리를 풀고 알린다. 못 풀면 이유."""
    reason = free_slot(root, slot)
    if reason:
        return reason
    say(f"[풀] {slot}을 풂({who})")
    waiting = [w for w, _ in pool_files.read_queue(root)]
    tell.announce(root, f"풀 {slot} 빔({who} 끝)" + (f", 다음 차례 {waiting[0]}" if waiting else ""))
    return None
