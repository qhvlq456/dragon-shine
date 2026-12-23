"""에디터 풀의 지금 모습 보여 주기와 모자란 자리 만들기(crew.py pool show·setup)."""

from __future__ import annotations

import argparse
from pathlib import Path

import batch
import drift
import heavy
import lease
import lock_file
import pool_files
import pool_health
import pool_slots
import pool_submit
import pool_take
import settings
import unity_editor
from gitcmd import git, tracked_changes
from tell import say


def leftover_slots(root: Path, slots: list[str]) -> list[str]:
    """설정보다 많아 남은 자리(잡혀 있거나 워크트리가 있음)."""
    found = {*pool_files.held_slots(root), *(tree.name for tree in pool_files.pool_paths(root, "x")[1].parent.glob("pool_*"))}
    return sorted(name for name in found if settings.POOL_NAME.fullmatch(name) and name not in slots)


def slot_used(root: Path, slot: str) -> bool:
    """지금 도구가 그 자리에서 일하는 중인가."""
    with lease.using(pool_files.pool_paths(root, slot)[0]) as free:
        return not free


def lease_state(root: Path, slot: str, who: str, age: float | None) -> str:
    """잡힌 자리의 임대 설명."""
    if who == pool_files.BATCH_WHO:
        return ""
    now = lease.read(pool_files.pool_paths(root, slot)[0])
    why = f" · 이유: {now.why}" if now and now.why else ""
    if slot_used(root, slot):
        return f" · 도구가 일하는 중(만료 안 됨){why}"
    if slot == pool_files.MAIN_SLOT or now is None:
        late = age is not None and age >= lease.minutes(root) and not (now and now.kept)
        return (why + ("" if slot == pool_files.MAIN_SLOT else " · 옛 도구로 잡음(누가 자리를 찾으면 그때부터 임대를 잼)")
                + (f" ⚠ {lease.minutes(root)}분 넘음 — {who}에게 확인, 안 쓰면 free" if late else ""))
    note = f" · {now.note}" if now.note else ""
    if now.left > 0:
        cap = lease.max_minutes(root)
        over = f" ⚠ 상한 {cap}분 넘는 임대" + (f"(이유: {now.over})" if now.over else "") if now.over_cap(cap) else ""
        return f" · 남은 임대 {now.left:.0f}분{why}{note}{over}"
    return f" ⚠ 임대 만료 {-now.left:.0f}분 지남(놀고 있음) — 자리가 필요하면 take·wait·submit이 거둠{why}{note}"


def long_leases(root: Path, slots: list[str]) -> list[str]:
    """상한(leaseMaxMinutes)을 넘는 임대가 걸린 자리."""
    cap, found = lease.max_minutes(root), []
    for slot in slots:
        now = lease.read(pool_files.pool_paths(root, slot)[0])
        if now and now.over_cap(cap):
            found.append(f"{slot}({pool_slots.holder(root, slot)} 남은 {now.left:.0f}분, 상한 {cap}분" + (f", 이유: {now.over}" if now.over else "") + ")")
    return found


def idle_slots(root: Path, slots: list[str]) -> list[str]:
    """비었거나 임대가 끝나 놀고 있는 풀 자리."""
    idle = []
    for slot in slots:
        lock, tree = pool_files.pool_paths(root, slot)
        if not tree.exists():
            continue
        who = pool_slots.holder(root, slot)
        now = lease.read(lock)
        if not who:
            if not unity_editor.editor_off(tree):  # 꺼진 자리는 기다려도 아무도 못 쓴다
                idle.append(f"{slot}(비어 있음)")
        elif pool_slots.has_lease(slot, who) and now and now.left <= 0 and not slot_used(root, slot):
            idle.append(f"{slot}({who}의 임대 만료)")
    return idle


def slot_state(root: Path, slot: str) -> str:
    lock, tree = pool_files.pool_paths(root, slot)
    waiting = [w for w, _ in pool_files.read_queue(root)]
    if lock.exists():
        who, when = lock_file.read(lock)
        age = lock_file.age_minutes(when)
        state = f"{who} 사용 중" + (f" ({age:.0f}분째)" if age is not None else "")
        state += lease_state(root, slot, who, age)
        if who in waiting:
            state += " ⚠ 자리를 잡은 채 줄에도 서 있음(잊은 자리)"
        return state
    if not tree.exists():
        return "아직 안 만듦(잡을 수 없음)"
    if slot != pool_files.MAIN_SLOT:
        off = unity_editor.editor_off(tree)
        return f"비어 있음 ⚠ {off} — 묶음·자리를 보내지 않음. 켜려면 unity open \"{tree}\"" if off else "비어 있음"
    if tracked_changes(tree):
        return "메인 작업 중(바뀐 파일 있음)"
    return ("비어 있음 ⚠ 놀고 있음 — 메인 세션이 통합 분기 검증에 쓸 것(--who main --slots main)"
            + (", 대기 줄이 있으니 지금" if waiting else ""))


def show_pool(root: Path, args: argparse.Namespace) -> int:
    slots = [s for s in pool_take.wanted_slots(root, args) if s != pool_files.MAIN_SLOT]
    leftovers = [] if args.slots else leftover_slots(root, slots)
    for slot in (*slots, *leftovers, pool_files.MAIN_SLOT):
        tree = pool_files.pool_paths(root, slot)[1]
        head = git(tree, "log", "-1", "--format=%h %s").stdout.strip() if tree.exists() else "pool setup으로 만들 것"
        if slot in leftovers:
            say(f"[풀] {slot}: 설정 밖, 남은 자리 — {slot_state(root, slot)} · 새 묶음·임대를 받지 않음(쓰던 것은 끝까지, 다 쓰면 free) | {head}")
        else:
            say(f"[풀] {slot}: {slot_state(root, slot)} | {head}")
    say("[대기 줄] " + (" → ".join(w for w, _ in pool_files.read_queue(root)) or "없음"))
    if now := batch.running(root):
        say("[묶음 도는 중] " + ", ".join(f"{slot}({', '.join(names)})" for slot, names in now.items()))
    if lost := pool_health.left_behind(batch.batch_dir(root, "asking")):
        say(f"⚠⚠ [올리다 끊김] {', '.join(lost)} ← 그 세션이 결과를 못 받음. 같은 명령을 다시 부르게 할 것")
    names = [path.stem for path in batch.batch_dir(root, "inbox").glob("*.json")]
    if alone := pool_health.unattended(batch.batch_dir(root, "asking"), names):
        say(f"⚠⚠ [기다리는 쪽 없음] {', '.join(alone)} ← 올린 프로그램이 끊겼거나 --no-wait. "
            f"아무 submit이나 crew.py pool run --root \"{root}\"가 이어받아 돌림")
    waiting = list(dict.fromkeys([w for w, _ in pool_files.read_queue(root)] + names))
    if waiting and (long := long_leases(root, [*slots, *leftovers])):
        say(f"⚠⚠ [임대 상한 넘음] {', '.join(long)} ← 기다림: {', '.join(waiting)}. 잡은 쪽에 다 쓰면 바로 free하라고 알릴 것")
    idle = idle_slots(root, slots)
    if idle and (names or pool_files.read_queue(root)):
        wanting = list(dict.fromkeys([w for w, _ in pool_files.read_queue(root) if w != pool_files.BATCH_WHO] + names))
        say(f"⚠⚠ [자리가 놀고 있음] {', '.join(idle)} ← 기다림: {', '.join(wanting) or pool_files.BATCH_WHO}. 기다리는 쪽의 pool wait·submit이 살아 있는지 볼 것")
    if names:
        reason = pool_submit.why_not_together(root)
        say(f"[다음 묶음] {', '.join(names)}" + (f" | 동시에 시작하지 않음: {reason}" if reason else ""))
    say(heavy.describe())
    for line in drift.describe(root):
        say(line)
    return 0


def setup_pool(root: Path) -> int:
    """모자란 자리의 워크트리만 만든다. 있는 자리는 건드리지 않고, 에디터 켜기와 남은 자리 지우기는 안내만 한다."""
    slots = settings.pool_slots(root)
    code = 0
    for slot in slots:
        tree = pool_files.pool_paths(root, slot)[1]
        if tree.exists():
            say(f"[풀] {slot}: 이미 있음({tree})")
            continue
        made = git(root, "worktree", "add", "-q", "--detach", str(tree), settings.source(root))
        if made.returncode != 0:
            say(f"[실패] {slot}: {made.stderr.strip()}")
            code = 1
            continue
        say(f"[풀] {slot}: 만듦({tree})")
        say(f"  첫 가져오기를 줄이려면 닫혀 있는 워크트리의 Library를 복사한 뒤 켠다: unity open \"{tree}\"")
    for slot in leftover_slots(root, slots):
        tree = pool_files.pool_paths(root, slot)[1]
        say(f"[풀] {slot}: 설정 밖, 남은 자리. 쓰는 사람이 풀면 에디터를 닫고(unity close) 지운다: git worktree remove \"{tree}\"")
    return code
