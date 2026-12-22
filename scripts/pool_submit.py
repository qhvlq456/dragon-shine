"""분기를 묶음 시험에 올리고 결과를 기다린다. 빈 자리가 있으면 기다리는 쪽이 묶음을 돌린다(crew.py pool submit, 묶음 자체는 batch.py)."""

from __future__ import annotations

import argparse
import contextlib
import functools
import io
import shutil
import sys
import time
from pathlib import Path

import batch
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
        try:
            say(f"[묶음] {slot}에서 {len(subs)}개 시작: {', '.join(s.who for s in subs)}")
            sys.stdout.flush()
            editor = unity_editor.UnityEditor(shutil.which("unity") or "unity", root, slot)
            pure = functools.partial(pure_test.quick_test, root, editor.tree, config=config, who=pool_files.BATCH_WHO, baked=True)
            results = batch.run_batch(root, editor.tree, base, subs, editor, config, editor.timer, say, pure)
        except Exception as error:  # 한 묶음이 깨져도 자리와 올린 세션을 붙잡아 두지 않는다
            say(f"[실패] 묶음이 멈춤: {error}")
            results = {s.who: batch.Outcome("오류", f"묶음이 멈춤: {error}") for s in subs}
        finally:
            for sub in subs:
                batch.finish(root, slot, sub, results.get(sub.who) or batch.Outcome("오류", "결과가 없음"))
            with contextlib.redirect_stdout(io.StringIO()):
                pool_take.free_mine(root, pool_files.BATCH_WHO, slot)
    tell.announce(root, "묶음 검증 끝: " + ", ".join(f"{who} {outcome.status}" for who, outcome in results.items()))
    return True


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
        put, said = batch.put(root, batch.Submission(args.who, branch, sha, pool_files.split_names(args.filter), pool_files.split_names(args.playmode), args.bake))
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
        # (올린 분기가 옛 설정이면 beforeTests가 안 돌아 낡은 UiTheme 자산으로 시험이 깨졌다 2026-12-19)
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


def busy_minutes(root: Path) -> dict[str, float]:
    """묶음이 도는 자리마다 몇 분째인지."""
    return {slot: lock_file.age_minutes(lock_file.read(pool_files.pool_paths(root, slot)[0])[1]) or 0 for slot in batch.running(root)}


def wait_result(root: Path, args: argparse.Namespace, sha: str, base: str, config: dict) -> batch.Outcome | None:
    """결과를 기다린다. 내 것이 아직 안 돌고 빈 자리가 있으면 내가 묶음을 돌린다."""
    deadline = time.monotonic() + args.wait_minutes * 60
    watch = pool_health.StallWatch()
    while time.monotonic() < deadline:
        done = batch.take_result(root, args.who, sha)
        if done:
            return done
        if lead_batch(root, args, base, config):
            watch.reset()
        else:
            idle = [] if batch.running(root) else [s for s in settings.pool_slots(root) if not pool_files.pool_paths(root, s)[0].exists()]
            stalled = watch.check(idle, time.monotonic()) or pool_health.too_long(busy_minutes(root))
            if stalled:
                tell.announce(root, f"⚠⚠ {args.who}: {stalled}")
                raise pool_health.Stalled(stalled)
            pool_take.warn_long_holds(root)
            time.sleep(args.poll_seconds)
    return None
