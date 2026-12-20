"""pool submit 사전 점검: 걸리면 시험을 시작하지 않고 한 줄 이유로 끝낸다.
(2026-12-21 측정: 굽기 빼고 올림 → 8개 실패, balance.xlsx가 통합 분기와 겹쳐 시험 전에 반려)"""
from __future__ import annotations

import fnmatch
import re
import subprocess
from pathlib import Path

BAKE_PATHS = ("Assets/Scripts/**/Builders/**", "*SceneBuilder*.cs", "*.prefab", "*.unity")
SERIALIZED = re.compile(r"^[+-]\s*(\[SerializeField\]|\[field:\s*SerializeField\]|public\s+\w)")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8").stdout


def matches(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(Path(path).name, p) for p in patterns)


def names(cwd: Path, a: str, b: str) -> set[str]:
    return {line for line in git(cwd, "diff", "--name-only", f"{a}...{b}").splitlines() if line}


def bake_reason(cwd: Path, base: str, sha: str, bake: bool) -> str | None:
    """씬 빌더·프리팹·직렬화 필드가 바뀌었는데 --bake가 없으면 이유."""
    if bake:
        return None
    files = names(cwd, base, sha)
    hit = sorted(f for f in files if matches(f, BAKE_PATHS))
    if hit:
        return f"씬·프리팹 관련 파일이 바뀜({hit[0]} 등 {len(hit)}개)인데 --bake가 없음. 다시 올릴 때 --bake를 붙일 것"
    for f in sorted(files):
        if f.endswith(".cs") and f.startswith("Assets/") and any(SERIALIZED.match(l) for l in git(cwd, "diff", "-U0", f"{base}...{sha}", "--", f).splitlines()):
            return f"직렬화 필드가 바뀜({f})인데 --bake가 없음. 다시 올릴 때 --bake를 붙일 것"
    return None


def xlsx_reason(cwd: Path, base: str, sha: str) -> str | None:
    """같은 .xlsx를 내 분기와 통합 분기가 둘 다 바꿨으면 이유(이진 파일이라 합쳐지지 않음)."""
    mine = {f for f in names(cwd, base, sha) if f.lower().endswith(".xlsx")}
    if not mine:
        return None
    both = sorted(mine & {f for f in names(cwd, sha, base) if f.lower().endswith(".xlsx")})
    if both:
        return f"{both[0]}이(가) 통합 분기와 겹쳐 바뀜(이진 파일). 통합 분기를 먼저 합치고 표를 다시 넣어라"
    return None


def busy_warning(who: list[str], tickets: list[dict]) -> str | None:
    """같은 워크트리(이름)에서 이미 무거운 시험이 도는 중이면 경고."""
    mine = [t for t in tickets if t.get("who") in who and t.get("running")]
    if not mine:
        return None
    return f"⚠ 이 워크트리({mine[0]['who']})에서 heavy 시험이 도는 중: 끝나기 전에 merge·checkout 하지 말 것"
