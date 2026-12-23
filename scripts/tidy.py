"""쌓인 워크트리·분기·문서를 훑어 정리할 것을 알린다. 읽기만 한다(crew.py tidy)."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path

import board_data
import settings
import worktree
from gitcmd import git, worktrees
from tell import say

SPARE_BRANCHES = 3  # main·통합 분기·곧 합칠 것. 워크트리 수에 이만큼 더한 것을 넘으면 정리한다
DATED_REPORT = re.compile(r"^\d{4}-\d{2}-\d{2}")


def branch_report(root: Path, trees: int, base: str) -> list[str]:
    """이름이 알아보기 어려운 분기, 지워도 잃을 것이 없는 분기, 너무 많은 분기를 알린다(읽기만)."""
    def listed(*args: str) -> list[str]:
        return git(root, "for-each-ref", "--format=%(refname:short)", *args, "refs/heads").stdout.split()

    names = listed()
    used = {branch for _, branch in worktrees(root)}
    unclear = [name for name in names if not name.startswith("batch/") and not worktree.branch_ok(name)]
    merged = [name for name in listed(f"--merged={base}") if name not in used and name != base.removeprefix("origin/")]
    inside = []
    for name in names:
        if name in used or name in merged:
            continue
        owner = next((other for other in listed(f"--contains={name}") if other != name), None)
        if owner:
            inside.append(f"{name} ⊂ {owner}")
    lines = [f"[분기] 로컬 {len(names)}개" + (f" — 많음(워크트리 {trees} + {SPARE_BRANCHES}까지), 정리할 때" if len(names) > trees + SPARE_BRANCHES else "")]
    for title, rows in (("이름을 바꿀 것", unclear), ("합쳐져서 지울 것", merged), ("다른 분기에 다 들어 있어 지울 것", inside)):
        if rows:
            lines.append(f"  {title} {len(rows)}개: " + ", ".join(rows[:10]) + (" …" if len(rows) > 10 else ""))
    return lines


def shown_at(root: Path, ref: str, path: str) -> str | None:
    done = git(root, "show", f"{ref}:{path}")
    return done.stdout if done.returncode == 0 else None


def tidy_signals(root: Path, ref: str) -> list[str]:
    """다시 쌓이는 것(워크트리·합친 원격 분기·결정 문서·날짜 보고)을 기준 커밋의 설정 한도와 견준다. 설정이 없는 줄은 뺀다."""
    _, config = settings.read(root, ref)
    integrate = config.get("batch", {}).get("integrate", "")
    lines = [f"[정리 신호] 기준 {ref.removeprefix('refs/remotes/').removeprefix('refs/heads/')}"]

    def over(now: int, limit: int) -> str:
        return " — 넘음, dragon-shine-session-tidy로 정리" if now > limit else ""

    pool = config.get("editors", {}).get("pool")
    if type(pool) is int and pool >= 1:
        leads_doc = config.get("board", {}).get("leads", "")
        leads = {lead["owner"] for lead in board_data.parse_leads(shown_at(root, ref, leads_doc) or "")} if leads_doc else set()
        keep = leads | set(settings.slot_names(pool))
        entries = worktrees(root)
        extra = [path.name for path, branch in entries[1:] if path.name not in keep and not (integrate and branch == integrate)]
        trees = len(entries)
        limit = 1 + len(leads) + (1 if integrate else 0) + pool
        lines.append(f"  워크트리 {trees}개 / {limit}개(본체 1 + 대장 {len(leads)} + 통합 {1 if integrate else 0} + 풀 {pool})"
                     + over(trees, limit) + (f": 설정 밖 {', '.join(extra[:10])}" if trees > limit and extra else ""))

    remote_base = {"origin/HEAD", "origin", "origin/main", f"origin/{integrate}"}
    merged = [name for name in git(root, "for-each-ref", "--format=%(refname:short)", f"--merged={ref}", "refs/remotes/origin").stdout.split()
              if name not in remote_base]
    if merged:
        named = [name for name in merged if git(root, "grep", "-q", "-F", name.removeprefix("origin/"), ref, "--").returncode == 0]
        free = [name for name in merged if name not in named]
        lines.append(f"  원격 분기 중 기준에 다 들어간 것 {len(free)}개" + (": " + ", ".join(free[:10]) + (" …" if len(free) > 10 else "") if free else "")
                     + (f" (저장소에 이름이 적혀 남길 것: {', '.join(named[:5])})" if named else ""))

    tidy = config.get("tidy", {})
    decisions, decisions_max = tidy.get("decisions"), tidy.get("decisionsMaxLines")
    if decisions and type(decisions_max) is int:
        count = len((shown_at(root, ref, decisions) or "").splitlines())
        lines.append(f"  결정 문서 {decisions} {count}줄 / {decisions_max}줄" + over(count, decisions_max))
    reports, reports_max = tidy.get("reports"), tidy.get("reportsMax")
    if reports and type(reports_max) is int:
        names = git(root, "ls-tree", "--name-only", f"{ref}:{reports}").stdout.split()
        count = sum(1 for name in names if DATED_REPORT.match(name))
        lines.append(f"  날짜 보고 {reports} {count}개 / {reports_max}개" + over(count, reports_max))
    return lines if len(lines) > 1 else []


def classify(dirty: int, ahead: int | None, editor_open: bool) -> str:
    """정리 판정(순수 함수). 보관해도 되는지는 남은 작업이 0일 때만."""
    if dirty:
        return "커밋 안 한 변경 있음 — 그 세션이 커밋"
    if ahead is None:
        return "비교 불가 — 직접 확인"
    if ahead:
        return "main에 없는 커밋 있음 — 병합 대기"
    if editor_open:
        return "남은 작업 없음 — 에디터 닫고 보관 가능"
    return "남은 작업 없음 — 보관 가능"


def open_editor_projects() -> list[str]:
    """열린 유니티 에디터의 -projectPath 목록(Windows만, 다른 OS는 빈 목록)."""
    if os.name != "nt":
        return []
    script = ("Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | "
              "ForEach-Object { $_.CommandLine }")
    run = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    paths = []
    for line in run.stdout.splitlines():
        found = re.search(r'-projectpath\s+"?([^"]+?)"?(\s+-|$)', line, re.IGNORECASE)
        if found:
            paths.append(found.group(1).strip())
    return paths


def same_path(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(str(b)))


def cmd_tidy(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if not (root / ".git").exists():
        say(f"[실패] 저장소가 아닙니다: {root}")
        return 1
    editors = args.editor if args.editor is not None else open_editor_projects()
    say("| 워크트리 | 브랜치 | 안 올린 변경 | main에 없는 커밋 | 에디터 | 판정 |")
    say("|---|---|---|---|---|---|")
    trees = [folder for folder, _ in worktrees(root)]
    for folder in trees:
        if not folder.exists():
            say(f"| {folder.name} | - | - | - | - | 폴더 없음 — `git worktree prune` 대상(사용자 승인) |")
            continue
        branch, dirty, ahead = worktree.worktree_state(folder, args.base)
        opened = any(same_path(e, folder) for e in editors)
        ahead_text = "?" if ahead is None else str(ahead)
        say(f"| {folder.name} | {branch} | {dirty} | {ahead_text} | {'열림' if opened else '-'} | {classify(dirty, ahead, opened)} |")
    say(f"[에디터] 열린 유니티 {len(editors)}개")
    for line in branch_report(root, len(trees), args.base):
        say(line)
    for line in tidy_signals(root, args.ref or settings.source(root)):
        say(line)
    return 0
