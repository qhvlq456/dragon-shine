"""유니티 없는 순수 시험(crew.py pure-test). 무거운 명령의 차례 서기는 heavy.py."""

from __future__ import annotations

import argparse
import shlex
import tempfile
from pathlib import Path

import batch
import heavy
import pool_log
import quick
import settings
from gitcmd import git, tracked_changes
from tell import say

PURE_TIMEOUT_SECONDS = 1200  # 유니티 없는 시험 326번 중 가장 긴 것이 8분(2026-12-21)


def compile_commands(config: dict) -> list[str]:
    """설정 batch.quickCompile: 에디터 없이 유니티 쪽 코드를 컴파일해 보는 명령(글 하나 또는 목록, 차례로)."""
    steps = config.get("quickCompile") or []
    return [steps] if isinstance(steps, str) else [s for s in steps if isinstance(s, str) and s.strip()]


def compile_errors(text: str) -> str:
    """컴파일 출력에서 오류 줄만(같은 줄 되풀이는 하나로). 오류 줄이 없으면 끝부분."""
    lines = list(dict.fromkeys(line.strip() for line in text.splitlines() if " error " in line or ": error" in line))
    return ("\n".join(lines) if lines else text.strip())[-3000:]


def quick_test(root: Path, cwd: Path, sha: str, config: dict, who: str, baked: bool = False) -> str | None:
    """유니티 없이 되는 시험을 먼저 통과해야 올릴 수 있다. 같은 내용이 통과했으면 건너뛴다. 실패면 이유.
    baked = 그 시험이 보지 않는 파일(구운 씬 등)은 바뀌어 있어도 된다."""
    command = config.get("quickTest")
    compiles = compile_commands(config)
    if not command and not compiles:
        return None
    content = quick.key(cwd, sha, config)
    key = "quick:" + content
    results = cwd / config["quickResults"] if command and config.get("quickResults") else None

    def done() -> bool:
        return key in batch.read_passed(root) and (results is None or quick.has(root, content))

    def changed() -> str | None:
        if baked:  # 구운 파일만 커밋됐을 수 있어 HEAD는 보지 않고, 순수 시험이 읽는 파일만 견준다
            return "순수 시험이 읽는 파일이 올릴 커밋과 다름" if quick.changed(cwd, sha, config) else None
        if git(cwd, "rev-parse", "HEAD").stdout.strip() != sha or tracked_changes(cwd):
            return f"{cwd}의 커밋이 올릴 커밋과 다르거나 커밋 안 한 변경이 있음. 그 분기의 워크트리에서 부를 것"
        return None

    if done():
        return None
    if reason := changed():
        return reason
    with heavy.seat(who, command, lambda: heavy.limit_of(root), say) as seat, tempfile.TemporaryFile() as out:
        if seat.waited:
            pool_log.record(root, "", who, pool_log.HEAVY_WAIT, seat.waited)
            # 기다리는 사이 같은 내용이 통과했거나 폴더가 바뀌었을 수 있다
            if done():
                return None
            if reason := changed():
                return reason
        for step in compiles:  # 유니티에서만 컴파일되는 코드의 오류를 줄에 서기 전에 잡는다(순수 시험은 그 파일을 안 읽음)
            say(f"[묶음] 에디터 없는 컴파일 먼저: {step}")
            with pool_log.Timer(root, "", who)("에디터 없는 컴파일"):
                code = seat.run(shlex.split(step), cwd, out, PURE_TIMEOUT_SECONDS)
            if code != 0:
                out.seek(0)
                return "에디터 없는 컴파일 실패(줄에 세우지 않음):\n" + compile_errors(out.read().decode("utf-8", errors="replace"))
            out.seek(0)
            out.truncate()
        if not command:
            batch.remember_passed(root, key, 0)
            return None
        say(f"[묶음] 유니티 없는 시험 먼저: {command}")
        if results:
            results.unlink(missing_ok=True)  # 이번 실행이 쓴 것만 믿는다
        with pool_log.Timer(root, "", who)("유니티 없는 시험"):
            code = seat.run(shlex.split(command), cwd, out, PURE_TIMEOUT_SECONDS)
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace")
    if code != 0:
        return "유니티 없는 시험 실패:\n" + text.strip()[-3000:]
    methods = quick.read(results) if results else None
    if methods:
        quick.keep(root, content, methods)
    batch.remember_passed(root, key, 0)
    return None


def cmd_pure_test(args: argparse.Namespace) -> int:
    """지금 커밋으로 순수 시험을 돌리고 기록한다. 에디터·풀 자리를 쓰지 않는다."""
    cwd, root, who = heavy.caller(args)
    sha = git(cwd, "rev-parse", "HEAD").stdout.strip()
    config = settings.batch(cwd, sha)
    if not config.get("quickTest"):
        say('[실패] shine.config.json의 "batch"에 "quickTest"(유니티 없는 시험 명령)가 없음')
        return 2
    reason = quick_test(root, cwd, sha, config, who)
    if reason:
        say(f"[실패] {reason}")
        return 1
    listed = quick.covered(root, cwd, sha, config) or {}
    say(f"[순수] {sha[:8]} 통과 · 에디터에서 뺄 시험 {sum(listed.values())}개(메서드 {len(listed)}). "
        "같은 내용의 pool submit·pool test --rest는 이것을 다시 돌리지 않고 에디터에서 뺀다")
    return 0
