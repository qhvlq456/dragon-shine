"""에디터를 쓰지 않는 시험: 무거운 명령의 차례 서기와 유니티 없는 순수 시험(crew.py heavy, pure-test)."""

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
import shine_files
from gitcmd import git, tracked_changes
from tell import say

PURE_TIMEOUT_SECONDS = 1200  # 유니티 없는 시험 326번 중 가장 긴 것이 8분(2026-12-21)


def heavy_limit(root: Path) -> heavy.Limit:
    limit = heavy.Limit(settings.count(root, "heavy", "slots"), settings.count(root, "heavy", "threads"))
    available = heavy.my_threads().bit_count()
    if limit.slots * limit.threads > available:
        raise settings.SettingError(f"무거운 시험 {limit.slots}개 × 스레드 {limit.threads}개가 이 컴퓨터의 스레드 {available}개보다 많음. "
                                    'shine.config.json의 "heavy" 칸에서 slots나 threads를 줄일 것')
    return limit


def caller(args: argparse.Namespace) -> tuple[Path, Path, str]:
    """부른 폴더, 기록을 둘 저장소, 줄에 보일 이름."""
    cwd = Path.cwd()
    root = Path(args.root).resolve() if args.root else shine_files.shared_root(cwd)
    return cwd, root, args.who or git(cwd, "branch", "--show-current").stdout.strip() or cwd.name


def cmd_heavy(args: argparse.Namespace) -> int:
    if not args.run:
        say("[실패] 돌릴 명령이 없음: crew.py heavy -- <명령>")
        return 2
    cwd, root, who = caller(args)
    with heavy.seat(who, shlex.join(args.run), lambda: heavy_limit(root), say) as seat:
        return seat.run(args.run, cwd)


def quick_test(root: Path, cwd: Path, sha: str, config: dict, who: str, baked: bool = False) -> str | None:
    """유니티 없이 되는 시험을 먼저 통과해야 올릴 수 있다. 같은 내용이 통과했으면 건너뛴다. 실패면 이유.
    baked = 그 시험이 보지 않는 파일(구운 씬 등)은 바뀌어 있어도 된다."""
    command = config.get("quickTest")
    if not command:
        return None
    content = quick.key(cwd, sha, config)
    key = "quick:" + content
    results = cwd / config["quickResults"] if config.get("quickResults") else None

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
    with heavy.seat(who, command, lambda: heavy_limit(root), say) as seat, tempfile.TemporaryFile() as out:
        if seat.waited:
            pool_log.record(root, "", who, pool_log.HEAVY_WAIT, seat.waited)
            # 기다리는 사이 같은 내용이 통과했거나 폴더가 바뀌었을 수 있다
            if done():
                return None
            if reason := changed():
                return reason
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
    cwd, root, who = caller(args)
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
