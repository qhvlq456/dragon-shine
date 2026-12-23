"""에디터 풀의 자리를 직접 쓰는 명령: 잡기·기다리기·늘리기·풀기와 대기 줄 서기(crew.py pool take·wait·keep·free)."""

from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import sys
import time
from pathlib import Path

import lease
import lock_file
import pool_files
import pool_log
import pool_slots
import settings
import tell
import unity_editor
from gitcmd import tracked_changes
from tell import say


def wanted_slots(root: Path, args: argparse.Namespace) -> list[str]:
    """새로 잡을 수 있는 자리(앞에서부터). --slots로 직접 줘도 설정에서 빠진 자리는 잡지 않는다."""
    given = pool_files.split_names(args.slots)
    if given == [pool_files.MAIN_SLOT]:
        return given
    configured = settings.pool_slots(root)
    outside = [s for s in given if s != pool_files.MAIN_SLOT and s not in configured]
    if outside:
        raise settings.SettingError(f"{', '.join(outside)}은 설정 밖의 자리라 새로 잡지 않음. 지금 자리: {', '.join(configured)}(설정 editors.pool)")
    return given or configured


def why_waiting(root: Path, slots: list[str], who: str) -> str:
    """지금 못 잡는 이유(자리마다 하나). 자리는 비었는데 앞사람이 있으면 앞사람."""
    reasons = []
    for slot in slots:
        lock, tree = pool_files.pool_paths(root, slot)
        if not tree.exists():
            reasons.append(f"{slot} 아직 안 만듦")
        elif lock.exists():
            reasons.append(f"{slot} 사용 중({lock_file.read(lock)[0]})")
        elif slot != pool_files.MAIN_SLOT and (off := unity_editor.editor_off(tree)):
            reasons.append(f"{slot} {off}")
        elif slot == pool_files.MAIN_SLOT and (changed := tracked_changes(tree)):
            reasons.append(f"main에 커밋 안 한 파일 {changed}개가 있음(커밋하거나 되돌리면 잡음)")
    waiting = [w for w, _ in pool_files.read_queue(root)]
    if slots != [pool_files.MAIN_SLOT] and waiting and waiting[0] != who:
        reasons.append(f"앞 차례 {waiting[0]}")
    return ", ".join(reasons)


def warn_long_holds(root: Path) -> None:
    """임대가 없는 자리(메인, 옛 도구로 잡은 자리)를 오래 잡고 있으면 패널 기록에 한 번만 알린다(줄에서 기다리는 쪽이 대신 본다)."""
    limit = lease.minutes(root)
    for lock in pool_files.folder(root).glob("*.lock"):
        who, when = lock_file.read(lock)
        age, told = lock_file.age_minutes(when), lock.with_suffix(".warned")
        if who == pool_files.BATCH_WHO or lease.read(lock) or age is None or age < limit or (told.exists() and told.read_text(encoding="utf-8") == str(when)):
            continue
        told.write_text(str(when), encoding="utf-8")
        tell.announce(root, f"⚠ 풀 {lock.stem}: {who}가 {age:.0f}분째 잡고 있음(제한 {limit}분). 바로 free하고, 시험은 pool submit으로")


def tell_reclaimed(root: Path, who: str) -> None:
    for notice in lease.reclaimed(root, who):
        say(f"[거둬짐] {notice}")


def take_pool(root: Path, args: argparse.Namespace) -> tuple[int, str]:
    """자리를 잡는다. (종료 코드, 잡은 자리)"""
    # 이미 잡은 자리가 있으면 줄에 서지 않고 그 자리를 쓴다(잊고 줄 서면 자리가 논다, 2026-12-12 main).
    # 묶음은 여럿이 같은 이름으로 동시에 돌므로 늘 새 자리를 잡는다.
    given = pool_files.split_names(args.slots)
    for slot in pool_slots.my_slots(root, args.who, None) if args.who != pool_files.BATCH_WHO else []:
        lock, tree = pool_files.pool_paths(root, slot)
        if slot not in given if given else slot == pool_files.MAIN_SLOT:
            continue
        with pool_slots.use_slot(root, slot, args.who) as problem:
            if problem:
                say(f"[대기] {problem}")
                return 1, ""
            pool_files.leave_queue(root, args.who)
            if args.branch:
                blocked = unity_editor.blank_editor_scene(tree)
                if blocked:
                    say(f"[실패] {args.branch}를 꺼내지 않음: {blocked}")
                    return 1, ""
                wrong = pool_slots.check_out(tree, args.branch)
                if wrong:
                    say(f"[실패] {wrong}")
                    return 1, ""
                lock.with_suffix(".branch").write_text(args.branch, encoding="utf-8")
            if pool_slots.outside(root, slot):
                say(f"[풀] {slot}은 설정 밖 자리라 임대를 늘리지 않음. 다 쓰면 바로 free")
            elif pool_slots.has_lease(slot, args.who):
                lease.renew(lock, lease.minutes(root))
            say(f"[풀] {args.who}는 이미 {slot}을 잡고 있습니다. 거기서 테스트: {tree} (끝나면 crew.py pool free --who {args.who})")
            return 0, slot
    slots = wanted_slots(root, args)
    # take: 줄 앞사람이 먼저
    # 대기 줄은 공용 자리를 기다리는 줄. 메인 자리만 기다리는 이름이 줄에 있으면 빈 풀 자리를 아무도 못 잡는다.
    main_only = slots == [pool_files.MAIN_SLOT]
    if main_only:
        pool_files.leave_queue(root, args.who)
    elif args.first:
        pool_files.join_queue(root, args.who, first=True)
    waiting = [w for w, _ in pool_files.read_queue(root)]
    if waiting and waiting[0] != args.who and not main_only:
        place = pool_files.join_queue(root, args.who)
        say(f"[대기] 앞에 {waiting[0]}가 있습니다. {args.who}는 {place}번째. 코드·문서를 쓰다가 몇 분 뒤 다시 take")
        return 1, ""
    # 빈 자리부터. 하나도 없을 때만 임대가 끝난 자리를 거둬 잡는다.
    # 한 자리에서 분기를 못 꺼내도 다음 자리를 써 본다(깨진 자리 하나가 모두를 세우지 않게, 2026-12-21).
    # 에디터가 꺼진 자리·설정 밖 자리는 고장으로 치지 않고 다른 자리로 간다(2026-12-23).
    broken: dict[str, str] = {}
    off: dict[str, str] = {}
    for slot, idle in itertools.chain(((s, False) for s in slots), ((s, True) for s in slots)):
        if slot in broken or slot in off or (idle and not pool_slots.reclaim(root, slot, args.who)):
            continue
        reason = pool_slots.take_slot(root, slot, args.who, args.branch)
        if pool_slots.skipped(reason):
            if reason:
                off[slot] = reason
            continue
        if reason:
            say(f"[실패] {slot}: {reason}")
            broken[slot] = reason
            continue
        pool_files.leave_queue(root, args.who)
        _, tree = pool_files.pool_paths(root, slot)
        tell_reclaimed(root, args.who)
        lease.forget_reclaimed(root, args.who)
        say(f"[풀] {args.who}가 {slot}을 잡음")
        if pool_slots.has_lease(slot, args.who):
            say(f"임대 {lease.minutes(root)}분. 도구로 쓰면 다시 늘고, pool test가 끝나면 저절로 풀림. 도구 밖에서 더 쓰려면 pool keep --minutes N --why \"이유\"")
        say("시험만 할 거면 자리를 풀고 pool submit(묶음 검증). 직접 잡는 것은 캡처·플레이 확인·측정만")
        say(f"테스트는 열린 에디터에 보낸다(unity test 일괄 실행은 열린 에디터와 충돌): {tree} (끝나면 crew.py pool free --who {args.who})")
        tell.announce(root, f"풀 {slot}: {args.who} 사용 시작" + (f"({args.branch})" if args.branch else ""))
        return 0, slot
    if broken:
        return 1, ""
    reason = why_waiting(root, slots, args.who)
    reason = ", ".join([reason, *(f"{s} {r}" for s, r in off.items() if f"{s} {r}" not in reason)]).strip(", ")
    if off and len(off) == len(slots):
        reason += ". 모든 자리의 에디터가 꺼져 있어 켜질 때까지 기다림(unity open으로 켤 것)"
    if main_only:
        say(f"[대기] {reason}. 메인 자리는 줄이 없으니 pool wait로 기다릴 것")
        return 1, ""
    place = pool_files.join_queue(root, args.who)
    say(f"[대기] 빈 자리가 없습니다({reason}). {args.who}는 대기 줄 {place}번째. 에디터를 새로 켜지 말고 코드·문서를 쓰다가 몇 분 뒤 다시 take")
    return 1, ""


def wait_for_slot(args: argparse.Namespace) -> int:
    """자리가 날 때까지 조용히 기다렸다가 잡는다(백그라운드 실행용).

    세션이 몇 분마다 take를 다시 부르면 그때마다 대화 전체를 다시 읽어 토큰이 샌다(2026-12-13).
    이 명령을 백그라운드로 한 번 걸어 두면, 잡히거나 시간이 다 됐을 때만 세션이 깨어난다.
    """
    deadline = time.monotonic() + args.wait_minutes * 60
    root = Path(args.root).resolve()
    started = time.monotonic()
    told = ""
    while True:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code, _ = take_pool(root, args)
        text = buffer.getvalue()
        if code == 0 or "[실패]" in text:
            sys.stdout.write(text)
            if code == 0:
                pool_log.record(root, "", args.who, "기다림", time.monotonic() - started)
            return code
        slots = wanted_slots(root, args)
        warn_long_holds(root)
        reason = why_waiting(root, slots, args.who)
        if time.monotonic() >= deadline:
            kept = "" if slots == [pool_files.MAIN_SLOT] else " 대기 줄에는 남아 있음."
            say(f"[대기] {args.wait_minutes}분 안에 자리가 나지 않음: {reason}.{kept} 다시 pool wait를 걸 것")
            return 2
        if reason != told:
            say(f"[대기] {reason}")
            told = reason
        time.sleep(args.poll_seconds)


def free_mine(root: Path, who: str, only: str | None) -> int:
    for slot in pool_slots.my_slots(root, who, only)[:1]:
        with pool_slots.use_slot(root, slot, who) as problem:
            reason = problem or pool_slots.release(root, slot, who)
        if reason:
            say(f"[실패] {reason}")
            return 1
        return 0
    say(f"[풀] {who}가 잡은 자리가 없습니다")
    tell_reclaimed(root, who)
    return 0


def keep_mine(root: Path, who: str, only: str | None, minutes: int | None, why: str | None, reason: str | None = None) -> int:
    if not why or not why.strip() or minutes is None or not 1 <= minutes <= lease.MAX_KEEP_MINUTES:
        say(f'[실패] pool keep --minutes <1~{lease.MAX_KEEP_MINUTES}> --why "<무엇을 하는지>"가 필요합니다')
        return 2
    cap = lease.max_minutes(root)
    over = " ".join((reason or "").split())
    for slot in pool_slots.my_slots(root, who, only)[:1]:
        if minutes > cap and not over:
            # 2026-12-23: 한 세션이 60분을 잡아 뒤 묶음 넷이 기다렸다
            say(f'[막음] 상한 {cap}분(설정 editors.leaseMaxMinutes)을 넘는 임대는 --reason "<왜 {cap}분으로 모자란지>"가 있어야 함. '
                "시험만이면 자리를 풀고 pool submit")
            return 2
        if pool_slots.outside(root, slot):
            say(f"[막음] {slot}은 설정 밖 자리라 임대를 늘리지 않음. 다 쓰면 바로 pool free")
            return 1
        with pool_slots.use_slot(root, slot, who) as problem:
            if not problem:
                lease.write(pool_files.pool_paths(root, slot)[0], minutes, " ".join(why.split()), over=over if minutes > cap else "")
        if problem:
            say(f"[실패] {problem}")
            return 1
        say(f"[풀] {slot}: {who}의 임대를 지금부터 {minutes}분으로({why})" + (f", 상한 {cap}분 넘음: {over}" if minutes > cap else "")
            + ". 먼저 끝나면 바로 pool free")
        return 0
    say(f"[실패] {who}가 잡은 자리가 없습니다(먼저 pool take)")
    tell_reclaimed(root, who)
    return 1
