"""분기를 묶음 시험에 올리고 결과를 기다린다. 빈 자리가 있으면 기다리는 쪽이 묶음을 돌린다(crew.py pool submit, 묶음 자체는 batch.py)."""

from __future__ import annotations

import argparse
import contextlib
import functools
import io
import shutil
import subprocess
import sys
import time
from pathlib import Path

import batch
import editor_memory
import editor_stall
import heavy
import lock_file
import memory
import pool_files
import pool_health
import pool_slots
import pool_take
import precheck
import pure_test
import settings
import shine_files
import tell
import unity_editor
from gitcmd import git, worktrees
from tell import say

LOCK_GAP_SECONDS = 60
FETCH_TIMEOUT_SECONDS = 120


def why_not_together(root: Path) -> str:
    """묶음이 이미 돌 때 하나 더 시작하지 않을 이유. 도는 묶음이 없거나 메모리가 넉넉하면 빈 글."""
    if not batch.running(root):
        return ""
    try:
        need = settings.count(root, "editors", "minFreeMemoryGb")
    except settings.SettingError as error:
        return str(error)
    free = memory.free_gb()
    if free is None:
        return "이 운영체제에서는 남은 메모리를 알 수 없음"
    return f"남은 메모리 {free:.1f}GB < 설정 {need}GB" if free < need else ""


def open_batch(root: Path, args: argparse.Namespace, base: str) -> str:
    """올라온 것(내 것이든 남의 것이든)을 돌릴 자리를 잡는다. 못 잡으면 빈 글. 진행자 잠금을 쥐고 부른다.
    올린 쪽의 기다림이 꺼져도 살아 있는 아무 기다림이 대신 돌려, 빈 자리가 놀지 않게 한다."""
    batch.recover(root)
    for slot in pool_files.held_slots(root):
        if lock_file.read(pool_files.pool_paths(root, slot)[0])[0] == pool_files.BATCH_WHO and not batch.alive(root, slot):
            say(f"[묶음] {slot}: 돌리던 프로그램이 죽어 자리를 돌려받음")
            pool_slots.free_slot(root, slot)
    if not batch.ready(root):
        return ""
    if why_not_together(root):
        pool_files.leave_queue(root, pool_files.BATCH_WHO)  # 줄 앞에 선 채 쉬면 빈 자리를 아무도 못 잡는다
        return ""
    pool_health.fetch(root, FETCH_TIMEOUT_SECONDS)  # 진행자 잠금을 쥔 채 끝없이 기다리지 않게
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        slot = pool_take.take_pool(root, argparse.Namespace(**{**vars(args), "who": pool_files.BATCH_WHO, "branch": base, "first": False}))[1]
    if "[실패]" in buffer.getvalue():
        say(buffer.getvalue().strip())
    return slot


def lead_batch(root: Path, args: argparse.Namespace, base: str, config: dict) -> bool:
    """빈 자리가 있으면 그때까지 올라온 것을 한 묶음으로 돌린다. 돌렸는지 돌려준다(못 돌렸으면 부른 쪽이 다시 부름)."""
    with contextlib.ExitStack() as held:
        with shine_files.hold(batch.leader_lock(root)) as leading:
            slot = open_batch(root, args, base) if leading else ""
            if not slot:
                return False
            # 앞 묶음은 자리를 푼 뒤에 이 잠금을 놓는다. 그 틈만 기다린다.
            if not held.enter_context(shine_files.hold(batch.run_lock(root, slot), wait=LOCK_GAP_SECONDS)):
                raise RuntimeError(f"{slot}을 잡았는데 앞 묶음이 아직 돌고 있음")
            subs, results = batch.collect(root, slot), {}
        runs, riders = batch.unique(subs)
        stuck = False
        try:
            say(f"[묶음] {slot}에서 {len(runs)}개 시작: {', '.join(s.who for s in runs)}"
                + (" (같은 분기·커밋이라 같이 받음: " + ", ".join(f"{a}←{b}" for a, b in riders.items()) + ")" if riders else ""))
            sys.stdout.flush()
            unity = shutil.which("unity") or "unity"
            editor = unity_editor.UnityEditor(unity, root, slot)
            pure = functools.partial(pure_test.quick_test, root, editor.tree, config=config, who=pool_files.BATCH_WHO, baked=True)
            with unity_editor.watching(editor_stall.for_editor(unity, root, editor.tree)):
                results = batch.run_batch(root, editor.tree, base, runs, editor, config, editor.timer, say, pure)
        except editor_stall.Stalled as stalled:  # 같은 커밋을 또 올리면 또 멈추므로 표시를 남기고, 결과를 넘긴 뒤 무인으로 되살린다
            say(f"[멈춤] {slot} 에디터: {stalled.reason}")
            batch.mark_stalled(root, runs, stalled.reason)
            results = {s.who: batch.Outcome("멈춤", f"에디터 멈춤: {stalled.reason} / 로그 끝:\n{stalled.tail}", stage="멈춤") for s in subs}
            stuck = True
        except Exception as error:  # 한 묶음이 깨져도 자리와 올린 세션을 붙잡아 두지 않는다
            say(f"[실패] 묶음이 멈춤: {error}")
            results = {s.who: batch.Outcome("오류", f"묶음이 멈춤: {error}") for s in subs}
        finally:
            for sub in subs:
                batch.finish(root, slot, sub, results.get(sub.who) or results.get(riders.get(sub.who, "")) or batch.Outcome("오류", "결과가 없음"))
            if stuck:  # 결과는 이미 넘겼다: 자리를 쥔 채 닫았다 다시 켜고 다음 묶음에 넘긴다
                recovered = editor_stall.recover(shutil.which("unity") or "unity", root, pool_files.pool_paths(root, slot)[1])
                for note in recovered:
                    say(f"  [복구] {note}")
                tell.announce(root, f"{slot} 에디터 멈춤 → " + " · ".join(recovered))
            restart_if_big(root, slot)  # 결과는 이미 넘겼다: 자리를 풀기 전에 불어난 에디터를 되돌린다
            with contextlib.redirect_stdout(io.StringIO()):
                pool_take.free_mine(root, pool_files.BATCH_WHO, slot)
    tell.announce(root, "묶음 검증 끝: " + ", ".join(f"{who} {outcome.status}" for who, outcome in results.items()))
    return True


def restart_if_big(root: Path, slot: str) -> None:
    """묶음 사이에 에디터 메모리가 한도(editors.restartAboveGB)를 넘었으면 닫았다 다시 켠다. 실패해도 묶음 결과는 그대로."""
    try:
        limit = editor_memory.limit_gb(root)
        tree = pool_files.pool_paths(root, slot)[1]
        told = editor_memory.Restarter(shutil.which("unity") or "unity", tree, say).check(limit, slot)
    except (settings.SettingError, OSError, subprocess.SubprocessError) as error:
        told = f"⚠ {slot} 에디터 메모리 확인 못 함: {error}"
    if told:
        say(told)


def submit_precheck(root: Path, args: argparse.Namespace, cwd: Path, branch: str, sha: str, config: dict) -> str | None:
    """시험을 올리기 전 점검(precheck.py). 걸리면 한 줄 이유, 경고만이면 출력하고 None."""
    base = f"origin/{settings.integrate(root, config['integrate'])}"
    if not git(cwd, "rev-parse", "-q", "--verify", f"{base}^{{commit}}").stdout.strip():
        return None
    reason = precheck.bake_reason(cwd, base, sha, args.bake) or precheck.xlsx_reason(cwd, base, sha)
    if reason:
        return reason
    with heavy.locked(heavy.folder() / "state"):
        tickets = [info for _, info in heavy.live(heavy.QUEUE)]
    warning = precheck.busy_warning([branch, args.who], tickets)
    if warning:
        say(warning)
    return None


def cmd_submit(root: Path, args: argparse.Namespace) -> int:
    """분기를 묶음에 올리고 결과를 기다린다(백그라운드로 한 번만 부른다)."""
    with pool_health.asking(batch.batch_dir(root, "asking"), Path(pool_files.file_of(args.who)).stem, args.branch or "지금 분기"):
        return submit(root, args)


def submit(root: Path, args: argparse.Namespace) -> int:
    cwd = Path.cwd()
    branch = args.branch or git(cwd, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    sha = git(cwd, "rev-parse", "-q", "--verify", f"{branch}^{{commit}}").stdout.strip()
    if not sha:
        say(f"[실패] 분기를 찾지 못함: {branch}")
        return 1
    config = settings.batch(cwd, sha) or settings.batch(cwd, "HEAD")
    cwd = next((tree for tree, name in worktrees(cwd) if name == branch), cwd)  # 다른 세션의 분기를 대신 올릴 때는 그 분기를 꺼내 둔 워크트리에서
    if not config.get("integrate"):
        say('[실패] shine.config.json에 "batch": {"integrate": "<통합 분기>"}가 없음(이 분기에 최신 통합 분기를 합칠 것)')
        return 1
    done = batch.take_result(root, args.who, sha)
    if done is None:
        pool_take.wanted_slots(root, args)  # 설정이 잘못됐으면 시험을 돌리기 전에 멈춘다
        problem = submit_precheck(root, args, cwd, branch, sha, config)
        if problem:
            say(f"[막음] {problem}")
            return 1
        reason = pure_test.quick_test(root, cwd, sha, config, args.who)
        if reason:
            say(f"[실패] {reason}")
            return 1
        put, said = batch.put(root, batch.Submission(args.who, branch, sha, pool_files.split_names(args.filter), pool_files.split_names(args.playmode), args.bake),
                              getattr(args, "stalled_ok", False))
        if not put:
            say(f"[막음] {said}")
            return 1
        if said:
            say(f"[바꿈] {said}")
        say(f"[묶음] {args.who} 올림: {branch} {sha[:8]}")
        sys.stdout.flush()
        if args.no_wait:
            return 0
        # 올린 분기의 설정은 옛 통합 분기 이름일 수 있다: 지금 있는 통합 분기로 고른다(settings.integrate)
        base = f"origin/{settings.integrate(root, config['integrate'])}"
        # 묶음은 통합 분기 위에서 돈다: 시험 직전 코드(beforeTests)·생성물 규칙은 올린 분기가 아니라 통합 분기의 설정을 쓴다.
        # (올린 분기가 옛 설정이면 beforeTests가 안 돌아 낡은 생성 자산으로 시험이 깨졌다 2026-12-19)
        try:
            done = wait_result(root, args, sha, base, settings.batch(cwd, base) or config)
        except pool_health.Stalled as stalled:
            say(f"[멈춤] {stalled} 올려 둔 것은 그대로이니 메인에 바로 알리고, 풀리면 같은 명령을 다시 부를 것")
            return 3
    if done is None:
        say(f"[대기] {args.wait_minutes:.0f}분 안에 끝나지 않음. 올려 둔 것은 그대로이니 같은 명령을 다시 부를 것")
        return 2
    say(batch.describe(done))
    if done.status != "통과":
        say(f"  지난 결과 기록(실패 문구 전체): {batch.history_path(root, args.who)}")
    say(tell.run_shine(root, "board", "sync"))
    return 0 if done.status == "통과" else 1


def editors_off(root: Path) -> str:
    """설정 자리 가운데 비었는데 에디터가 꺼진 자리와 이유. 없으면 빈 글."""
    off = []
    for slot in settings.pool_slots(root):
        lock, tree = pool_files.pool_paths(root, slot)
        if tree.exists() and not lock.exists() and (why := unity_editor.editor_off(tree)):
            off.append(f"{slot} {why}")
    return ", ".join(off)


def say_off(root: Path, who: str, told: str) -> str:
    """꺼진 에디터가 바뀌었으면 알린다. 이번에 본 것을 돌려준다."""
    off = editors_off(root)
    if off and off != told:
        say(f"[대기] 에디터가 꺼진 자리에는 묶음을 보내지 않음: {off}. 켜면(unity open) 이어서 돎")
        tell.announce(root, f"⚠ 풀: {who}의 묶음이 기다림 — {off}")
    return off


def busy_minutes(root: Path) -> dict[str, float]:
    """묶음이 도는 자리마다 몇 분째인지."""
    return {slot: lock_file.age_minutes(lock_file.read(pool_files.pool_paths(root, slot)[0])[1]) or 0 for slot in batch.running(root)}


def wait_result(root: Path, args: argparse.Namespace, sha: str, base: str, config: dict) -> batch.Outcome | None:
    """결과를 기다린다. 내 것이 아직 안 돌고 빈 자리가 있으면 내가 묶음을 돌린다."""
    deadline = time.monotonic() + args.wait_minutes * 60
    watch = pool_health.StallWatch()
    told = ""
    while time.monotonic() < deadline:
        done = batch.take_result(root, args.who, sha)
        if done:
            return done
        if lead_batch(root, args, base, config):
            watch.reset()
        else:
            told = say_off(root, args.who, told)
            # 에디터가 꺼진 자리는 놀고 있는 것이 아니다(묶음을 보내지 않으니 멈춤으로 치지 않는다)
            idle = [] if batch.running(root) else [s for s in settings.pool_slots(root) if not pool_files.pool_paths(root, s)[0].exists()
                                                   and not unity_editor.editor_off(pool_files.pool_paths(root, s)[1])]
            stalled = watch.check(idle, time.monotonic()) or pool_health.too_long(busy_minutes(root))
            if stalled:
                tell.announce(root, f"⚠⚠ {args.who}: {stalled}")
                raise pool_health.Stalled(stalled)
            pool_take.warn_long_holds(root)
            time.sleep(args.poll_seconds)
    return None


def run_queue(root: Path, args: argparse.Namespace) -> int:
    """줄(inbox)에 남은 것을 이어받아 줄이 빌 때까지 돌린다(crew.py pool run).
    올린 pool submit이 끊겨도(앱 재시작 등) 올린 것은 줄 파일에 남는다. 그것을 돌릴 기다림이 없을 때 부른다.
    2026-12-23: 앱이 다시 켜지며 submit 다섯이 끊겨 각자 손으로 다시 올렸다."""
    config = settings.batch(root, settings.source(root))
    if not config.get("integrate"):
        say('[실패] 통합 분기 설정에 "batch": {"integrate": "<통합 분기>"}가 없음')
        return 1
    base = f"origin/{settings.integrate(root, config['integrate'])}"
    config = settings.batch(root, base) or config
    deadline = time.monotonic() + args.wait_minutes * 60
    ran, told = 0, ""
    while True:
        if not batch.ready(root):
            say(f"[묶음] 줄에 남은 것을 {ran}번에 나눠 돌림" if ran else "[묶음] 이어 돌릴 것이 없음(줄이 비었거나 모두 도는 중)")
            return 0
        if lead_batch(root, args, base, config):
            ran += 1
            continue
        if time.monotonic() >= deadline:
            say(f"[대기] {args.wait_minutes:.0f}분 안에 자리가 나지 않음. 올린 것은 줄에 그대로 남음")
            return 2
        why = editors_off(root) or why_not_together(root) or "빈 자리가 없음"
        if why != told:
            say(f"[대기] {why}")
            told = why
        time.sleep(args.poll_seconds)
