#!/usr/bin/env python3
"""dragon-shine 스킬을 링크로 설치한다(복사하지 않음 → 원본을 고치면 바로 반영). Windows·Mac·Linux 공통.

  python tools/install.py                      내 컴퓨터 전체(~/.claude/skills): 모든 프로젝트에서 쓴다
  python tools/install.py --project <경로>     그 프로젝트에만(.agents/skills 또는 .claude/skills)
  python tools/install.py --status | --remove  확인 | 빼기(우리 링크만 지우고 원본은 그대로)

관리자 권한이 필요 없고, 여러 번 실행해도 결과가 같다. 링크가 아닌 같은 이름의 폴더는 건드리지 않는다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT_SKILL_DIRS = (".agents/skills", ".claude/skills")


def skill_sources() -> dict[str, Path]:
    sources = {"dragon-shine-planning": ROOT, "dragon-shine-lean": ROOT / "lean"}
    for folder in sorted((ROOT / "skills").iterdir()):
        if (folder / "SKILL.md").is_file():
            sources[folder.name] = folder
    return sources


def project_target(project: Path) -> Path:
    for candidate in PROJECT_SKILL_DIRS:
        if (project / candidate).is_dir():
            return project / candidate
    return project / PROJECT_SKILL_DIRS[-1]


def is_ours(link: Path, source: Path) -> bool:
    """link가 source를 가리키는 링크인가(source 자신이면 아님)."""
    def norm(path):
        return os.path.normcase(os.path.realpath(path))
    return norm(link) == norm(source) and Path(norm(link.parent)) / os.path.normcase(link.name) != Path(norm(source))


def make_link(link: Path, source: Path) -> None:
    if os.name == "nt":  # 정션은 심볼릭 링크와 달리 관리자 권한이 필요 없다
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(source)], check=True, capture_output=True)
    else:
        link.symlink_to(source, target_is_directory=True)


def remove_link(link: Path) -> None:
    if os.name == "nt":
        os.rmdir(link)  # 정션만 지운다. 진짜 폴더면 비어 있지 않아 실패한다
    else:
        link.unlink()


def exclude_from_git(project: Path, target: Path, names: list[str]) -> None:
    exclude = project / ".git" / "info" / "exclude"
    if not exclude.parent.is_dir():
        return
    text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    prefix = "/" + target.relative_to(project).as_posix() + "/"
    lines = [prefix + name for name in names if prefix + name not in text.splitlines()]
    if lines:
        joiner = "" if not text or text.endswith("\n") else "\n"
        exclude.write_text(text + joiner + "\n".join(lines) + "\n", encoding="utf-8")


def apply(target: Path, mode: str) -> int:
    """연결·빼기·확인. 막힌 개수를 돌려준다."""
    blocked = 0
    if mode == "install":
        target.mkdir(parents=True, exist_ok=True)
    for name, source in skill_sources().items():
        link = target / name
        exists = os.path.lexists(link)
        ours = exists and is_ours(link, source)
        if mode == "remove":
            if ours:
                remove_link(link)
                print(f"[뺌] {name}")
        elif ours:
            print(f"[있음] {name}")
        elif exists:
            blocked += 1
            print(f"[막힘] {link}: 같은 이름의 다른 폴더가 있어 건드리지 않음")
        elif mode == "status":
            blocked += 1
            print(f"[없음] {name}")
        else:
            make_link(link, source)
            print(f"[연결] {name} → {source}")
    return blocked


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="dragon-shine 스킬 설치")
    parser.add_argument("--project", type=Path, help="이 프로젝트에만 설치(생략하면 내 컴퓨터 전체)")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args(argv)
    mode = "remove" if args.remove else "status" if args.status else "install"
    project = args.project.resolve() if args.project else None
    if project and not project.is_dir():
        print(f"[막힘] 프로젝트 폴더가 없음: {project}")
        return 1
    target = project_target(project) if project else Path.home() / ".claude" / "skills"
    print(f"위치: {target}")
    blocked = apply(target, mode)
    if project and mode == "install":
        exclude_from_git(project, target, list(skill_sources()))
    if mode == "install" and not blocked:
        print("끝. AI를 새 세션으로 열면 스킬이 보입니다.")
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
