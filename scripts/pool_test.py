"""잡은 에디터 자리에서 시험하고 자리를 푼다(crew.py pool test)."""

from __future__ import annotations

import contextlib
import re
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import batch
import editor_stall
import heavy
import lease
import pool_files
import pool_log
import pool_slots
import pool_take
import pure_test
import quick
import settings
import unity_editor
from gitcmd import git
from tell import say

PLAYMODE_NAMES = {"play": "playmode", "playmode": "playmode", "all": "all"}


def playmode_args(test_args: str) -> tuple[list[str], bool]:
    """PlayMode(play·playmode·all)면 이름을 맞추고 --async-tests true를 붙인다. (인자, 비동기인지).
    2026-12-14: PlayMode는 도메인 다시 읽기로 HTTP 요청이 끊겨 동기 실행이 거부됐다."""
    args = shlex.split(test_args)
    playmode = False
    for i, arg in enumerate(args[:-1]):
        if arg == "--mode" and args[i + 1] in PLAYMODE_NAMES:
            args[i + 1] = PLAYMODE_NAMES[args[i + 1]]
            playmode = True
    if playmode and "--async-tests" not in args:
        args += ["--async-tests", "true"]
    return args, playmode


def split_filters(args: list[str]) -> list[list[str]]:
    """`--filter A,B,C`를 필터 하나씩의 인자 묶음으로 나눈다. 에디터 명령은 필터를 하나만 받는다.
    2026-12-24: `;`·`|`로 이으면 이름 하나로 넘어가 0개가 돌았다 — 쉼표처럼 나눈다."""
    for i, arg in enumerate(args[:-1]):
        if arg == "--filter":
            names = [name.strip() for name in re.split(r"[,;|]", args[i + 1]) if name.strip()]
            return [[*args[:i + 1], name, *args[i + 2:]] for name in names] or [args]
    return [args]


def run_pool_test(root: Path, who: str, only: str | None, test_args: str, branch: str | None, keep: bool, rest: bool = False) -> int:
    """잡은 자리에서 시험하고 끝나면 푼다. 시험하는 동안은 임대가 끝나지 않는다."""
    for slot in pool_slots.my_slots(root, who, only)[:1]:
        lock = pool_files.pool_paths(root, slot)[0]
        with pool_slots.use_slot(root, slot, who) as problem:
            if problem:
                say(f"[실패] {problem}")
                return 1
            if pool_slots.has_lease(slot, who):
                lease.renew(lock, lease.minutes(root))
            code = watched_test(root, slot, who, test_args, branch, rest)
            after_test(root, slot, who, code, keep)
        return code
    say(f"[실패] {who}가 잡은 자리가 없습니다(먼저 pool take. 시험이 끝나면 저절로 풀리니 이어서 쓰려면 pool test --keep)")
    pool_take.tell_reclaimed(root, who)
    return 1


def watched_test(root: Path, slot: str, who: str, test_args: str, branch: str | None, rest: bool) -> int:
    """멈춤 지킴이를 걸고 시험한다. 에디터가 멈추면 로그 끝을 보이고 무인으로 닫았다 다시 켠 뒤 3(멈춤)."""
    unity = shutil.which("unity") or "unity"
    tree = pool_files.pool_paths(root, slot)[1]
    try:
        with unity_editor.watching(editor_stall.for_editor(unity, root, tree)):
            return test_slot(root, slot, who, test_args, branch, rest)
    except editor_stall.Stalled as stalled:
        say(f"[멈춤] {slot} 에디터: {stalled.reason}\n  로그 끝:\n{stalled.tail}")
        for note in editor_stall.recover(unity, root, tree):
            say(f"  [복구] {note}")
        return 3


def failed_args(root: Path, who: str) -> list[str]:
    """그 이름의 마지막 묶음 결과가 실패면, 실패한 시험만 다시 돌 --test-args(EditMode·PlayMode 따로). 아니면 빈 목록."""
    rows = batch.history(root, who)
    if not rows or rows[-1].get("status") == "통과":
        return []
    last = rows[-1]
    edit, play = [], []
    for name, _ in last.get("failures", []):
        if name.startswith("[PlayMode] "):
            play.append(name[len("[PlayMode] "):])
        elif name != "컴파일·굽기":
            (play if last.get("stage") == "PlayMode" else edit).append(name)
    return [f"--mode {mode} --filter {shlex.quote(','.join(dict.fromkeys(names)))}" for mode, names in (("editmode", edit), ("playmode", play)) if names]


def after_test(root: Path, slot: str, who: str, code: int, keep: bool) -> None:
    """시험을 마친 자리를 푼다. 옮길 생성물이 있으면 풀지 않고 임대를 짧게 줄인다."""
    lock, tree = pool_files.pool_paths(root, slot)
    held = lease.read(lock)
    if keep or (held and held.kept):
        if pool_slots.has_lease(slot, who):
            held = lease.renew(lock, lease.minutes(root))
            say(f"[풀] {slot}을 계속 잡음(남은 임대 {held.left:.0f}분). 끝나면 바로 pool free")
        else:
            say(f"[풀] {slot}을 계속 잡음. 끝나면 바로 pool free")
        return
    reason = unity_editor.editor_busy(tree) if code else ""  # 시간이 넘어 돌아온 시험은 에디터에서 아직 돌 수 있다
    if not reason and slot != pool_files.MAIN_SLOT:
        try:
            files = pool_slots.unsaved(root, tree)
        except RuntimeError as error:
            files, reason = [], f"남은 변경을 확인하지 못함: {error}"
        if files:
            reason = f"커밋 안 한 생성물 {len(files)}개({', '.join(files[:3])}{' …' if len(files) > 3 else ''})"
    reason = reason or pool_slots.release(root, slot, who)
    if not reason:
        return
    short = ""
    if pool_slots.has_lease(slot, who):
        short = f" {lease.write(lock, lease.after_test_minutes(root), note=reason).left:.0f}분 뒤부터 다른 쪽이 거둘 수 있음."
    say(f"[풀] {slot}을 풀지 않음: {reason}.{short} 내 워크트리로 옮기고 바로 pool free --who {who}")


def test_slot(root: Path, slot: str, who: str, test_args: str, branch: str | None = None, rest: bool = False) -> int:
    """빈 씬을 저장 없이 연 뒤 unity test를 돌린다.
    2026-12-13: 빌드가 중간에 실패해 저장 안 된 Untitled 씬이 남으면, 테스트 시작 때 에디터가
    "Scene(s) Have Been Modified" 창을 띄워 멈췄다(사용자가 매번 눌러야 했음). 테스트 직전에 항상 버린다."""
    lock, tree = pool_files.pool_paths(root, slot)
    taken = lock.with_suffix(".branch")
    branch = branch or (taken.read_text(encoding="utf-8") if taken.exists() else None)
    wrong = pool_slots.head_mismatch(tree, branch) if branch else None
    if wrong:
        say(f"[실패] {wrong}. `pool take --branch {branch}`로 다시 꺼낸 뒤 시험할 것")
        return 1
    if not rest:
        return run_slot(root, slot, who, test_args, None)
    config = settings.batch(tree, "HEAD")
    # 순수 시험(dotnet)은 에디터 밖에서 돈다: 에디터가 새로 고침·컴파일하는 동안 같이 돌리고 EditMode 직전에 기다린다(2026-12-18)
    with ThreadPoolExecutor(max_workers=1) as side:
        return run_slot(root, slot, who, test_args, (config, side.submit(quick_first, root, tree, who, config)))


def run_slot(root: Path, slot: str, who: str, test_args: str, rest: tuple[dict, Future] | None) -> int:
    lock, tree = pool_files.pool_paths(root, slot)
    timer = pool_log.Timer(root, slot, who)
    unity = shutil.which("unity")
    if not unity:
        say("[실패] unity 명령을 찾지 못함")
        return 1
    resolve = unity_editor.packages_changed(tree, lock.with_suffix(".packages"))
    if resolve:
        say("[풀] 패키지 구성이 바뀜 — 패키지부터 다시 읽음")
    stale = unity_editor.refresh_and_compile(unity, tree, resolve, timer)
    if stale:
        say(f"[실패] 테스트 전 새로 고침·컴파일: {stale}")
        if "컴파일 실패" in stale:  # 곧 자리를 풀므로 오류를 지금 보여 준다
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run([unity, "command", "console", "get", "--level", "error", "--tail", "20", "--project-path", str(tree)], timeout=120)
        return 1
    # 빈 씬은 새로 고침 뒤에 연다. 새로 고침·씬 빌드가 씬을 다시 더럽히면 테스트 시작 때
    # "Scene(s) Have Been Modified" 창이 떠 에디터가 멈췄다(2026-12-13 메인 자리).
    blocked = unity_editor.blank_editor_scene(tree)
    if blocked:
        say(f"[실패] 테스트 전 빈 씬 열기: {blocked}")
        return 1
    if rest:
        config, pending = rest
        reason = pending.result()
        with timer("시험"):
            return run_rest(root, tree, unity_editor.UnityEditor(unity, root, slot), config, reason)
    # 열린 에디터에 보낸다. `unity test`는 새 에디터를 띄우려다 "이미 열려 있음"으로 실패한다(2026-12-13).
    # 전체 EditMode는 10분을 넘는다: 기본 600초 제한에 걸려 결과를 못 받았다(2026-12-13).
    args, playmode = playmode_args(test_args)
    extra = [] if "--timeout" in args or playmode else ["--timeout", str(unity_editor.TEST_TIMEOUT_SECONDS)]
    if not playmode:
        # 새로 고침은 위에서 한 번만. 묶음마다 이 명령을 다시 부르면 매번 40초쯤 버린다(2026-12-15: 28묶음에 20분 넘음).
        codes = []
        for one in split_filters(args):
            say(f"[테스트] {' '.join(one)}")
            sys.stdout.flush()
            with timer("시험"):
                codes.append(unity_editor.watched_run([unity, "command", "test", "run", *one, *extra, "--project-path", str(tree)]))
        return 1 if any(codes) else 0
    cmd = [unity, "command", "test", "run", *args, *extra, "--project-path", str(tree)]
    with heavy.playing(who):
        started = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if started.returncode != 0:
            say(f"[실패] PlayMode 시작: {(started.stdout + started.stderr).strip()[:300]}")
            return 1
        with timer("시험"):
            return unity_editor.wait_test_status(unity, tree)


def quick_first(root: Path, tree: Path, who: str, config: dict) -> str | None:
    """자리에 꺼낸 내용으로 유니티 없는 시험을 먼저 돌린다. 실패면 이유."""
    reason = pure_test.quick_test(root, tree, git(tree, "rev-parse", "HEAD").stdout.strip(), config, who, baked=True)
    if reason:
        say(f"[테스트] {reason}\n[테스트] 에디터가 전부 돌림")
    return reason


def run_rest(root: Path, tree: Path, editor: unity_editor.UnityEditor, config: dict, reason: str | None) -> int:
    """유니티 없는 시험이 통과한 것만 빼고 EditMode를 돌린다. 목록을 믿을 수 없으면 전부."""
    skip = None if reason else quick.covered(root, tree, "HEAD", config)
    rows = editor.run_tests(None, skip)
    if not rows:
        say("[실패] 시험이 돌지 않음")
        return 1
    left = sum((skip or {}).values())
    failed = [row for row in rows if row.status == "Failed"]
    say(f"[테스트] 에디터 {len(rows)} + 뺀 것 {left} = {len(rows) + left} · 실패 {len(failed)}" + ("" if skip else " (뺄 목록이 없어 전부 돌림)"))
    for row in failed:
        say(f"  실패: {row.name} — {row.message[:400]}")
    if failed or reason:
        return 1
    remember_full(root, tree, config, len(rows) + left)
    return 0


def remember_full(root: Path, tree: Path, config: dict, total: int) -> None:
    """에디터가 본 파일이 커밋과 같을 때만 그 커밋의 전체 통과로 남긴다(main push 훅이 이 기록을 본다)."""
    dirty = quick.changed(tree, "HEAD", {**config, "quickPaths": config.get("testedPaths", [])})
    if dirty:
        say(f"[테스트] 커밋 안 한 변경 {len(dirty)}개({', '.join(dirty[:3])})가 있어 전체 통과로 남기지 않음")
        return
    batch.remember_full(root, tree, "HEAD", config, total)
