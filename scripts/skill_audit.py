#!/usr/bin/env python3
"""스킬 점검 — 새 스킬을 만들기 전에 이미 있는 스킬과 겹치는지, 정리할 것이 있는지 본다.

사용법:
  python skill_audit.py [스킬 폴더 ...]            기본: 현재 프로젝트의 .agents/skills, .claude/skills
  python skill_audit.py --propose "만들 스킬 설명"   설명과 겹치는 기존 스킬을 유사도 순으로 보여 줌
  python skill_audit.py --catalog                   모든 스킬의 이름·출처·설명 한 줄 목록
  python skill_audit.py --markdown                  보고서를 마크다운 표로 출력(문서에 붙여 넣기용)

보고 항목:
  - 출처: 내 스킬 / gstack / 외부 팩(pstack 등) / 외부(링크) — 출처별로 고칠 수 있는 범위가 다르다.
    "내 스킬"은 프로젝트 shine.config.json의 "ownSkills"(fnmatch 패턴 목록)로 정한다. 글자로 추측하지 않는다.
  - 빈 폴더: SKILL.md가 없는 폴더(설치 잔여물). 점으로 시작하는 폴더와 앱이 스킬을 모아 두는 폴더는 뺀다
  - 이름 불일치: 폴더 이름 ≠ SKILL.md의 name
  - 중복: 같은 name을 가진 스킬, 내용이 같은 스킬
  - 겹침: 설명(description) 단어가 많이 겹치는 쌍(병합 후보)
표준 라이브러리만 쓴다. 종료 코드는 항상 0(보고 도구). 판단은 사람이 한다.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings  # noqa: E402

DEFAULT_DIRS = (".agents/skills", ".claude/skills")
OVERLAP_THRESHOLD = 0.34
APP_FOLDERS = ("synced",)  # AI 앱이 받아 온 스킬을 넣어 두는 폴더: 그 안은 앱이 관리한다
PROPOSE_LIMIT = 8
STOP_WORDS = {
    "use", "for", "the", "a", "an", "and", "or", "to", "of", "in", "on", "when", "with", "this", "that", "is", "are",
    "it", "as", "by", "be", "from", "your", "you", "into", "before", "after", "not", "only", "any", "like", "e.g",
    "사용", "때", "및", "한다", "하는", "있다", "것", "수", "등", "또는", "그", "이", "를", "을", "에", "의", "는", "가",
}


@dataclass
class Skill:
    folder: Path
    name: str
    description: str
    source: str
    digest: str

    @property
    def label(self) -> str:
        return self.folder.name


def read_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    block = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not block:
        return "", ""
    name = re.search(r"^name:\s*(.+)$", block.group(1), re.M)
    description = re.search(r"^description:\s*(.*)$", block.group(1), re.M)
    clean = lambda m: m.group(1).strip().strip('"').strip("'") if m else ""  # noqa: E731
    text = clean(description)
    if description and text in ("|", ">", "|-", ">-", ""):
        # YAML 여러 줄 값: 다음 줄부터 들여쓴 줄을 이어 붙인다
        rest = block.group(1)[description.end():].splitlines()[1:]
        lines = []
        for line in rest:
            if line and not line.startswith((" ", "	")):
                break
            lines.append(line.strip())
        text = " ".join(l for l in lines if l)
    return clean(name), text


def own_patterns(root: Path) -> list[str]:
    return list(settings.read_file(root).get("ownSkills", []))


def source_of(folder: Path, name: str, own: list[str]) -> str:
    """내 스킬 패턴을 링크보다 먼저 본다: 내 스킬을 원본 폴더에 연결해 설치하면 전부 링크다(2026-12-22: 내 스킬이 0개로 나왔다)."""
    if any(fnmatch.fnmatch(folder.name, pattern) for pattern in own):
        return "내 스킬"
    if folder.is_symlink() or is_junction(folder):
        return "외부(링크)"
    if (folder / ".gstack-owned").exists() or "gstack" in name or "gstack" in folder.name:
        return "gstack"
    return "외부 팩"


def is_junction(folder: Path) -> bool:
    is_junction_fn = getattr(os.path, "isjunction", None)
    return bool(is_junction_fn and is_junction_fn(folder))


def tokens(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{2,}|[가-힣]{2,}", text.lower())
    return {w.strip(".") for w in words if w not in STOP_WORDS}


def similarity(a: str, b: str) -> float:
    left, right = tokens(a), tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def is_leftover(folder: Path) -> bool:
    """SKILL.md 없는 폴더가 설치 잔여물인가. 점으로 시작하는 폴더(휴지통 등)와 앱이 스킬을 모아 두는 폴더는 아니다."""
    if folder.name.startswith(".") or folder.name in APP_FOLDERS:
        return False
    return not any(folder.glob("*/SKILL.md")) and not any(folder.glob("*/*/SKILL.md"))


def scan(dirs: list[Path], own: list[str]) -> tuple[list[Skill], list[Path], list[Path]]:
    skills: list[Skill] = []
    empty: list[Path] = []
    seen: set[str] = set()
    for base in dirs:
        if not base.is_dir():
            continue
        real = os.path.realpath(base)
        if real in seen:
            continue
        seen.add(real)
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            skill_file = folder / "SKILL.md"
            if not skill_file.is_file():
                if is_leftover(folder):
                    empty.append(folder)
                continue
            name, description = read_frontmatter(skill_file)
            digest = hashlib.sha1(skill_file.read_bytes()).hexdigest()
            skills.append(Skill(folder, name or folder.name, description, source_of(folder, name, own), digest))
    return skills, empty, [b for b in dirs if not b.is_dir()]


def report(skills: list[Skill], empty: list[Path], markdown: bool) -> None:
    by_source: dict[str, list[Skill]] = {}
    for skill in skills:
        by_source.setdefault(skill.source, []).append(skill)
    print("## 출처별 스킬 수" if markdown else "[출처별 스킬 수]")
    for source, items in sorted(by_source.items()):
        print(f"- {source}: {len(items)}개" + (f" ({', '.join(s.label for s in items)})" if source in ("내 스킬", "외부(링크)", "gstack") else ""))

    print("\n## 빈 폴더(SKILL.md 없음)" if markdown else "\n[빈 폴더(SKILL.md 없음) — 설치 잔여물 후보]")
    for folder in empty:
        print(f"- {folder.name}: {', '.join(sorted(p.name for p in folder.iterdir()))[:80]}")
    if not empty:
        print("- 없음")

    mismatched = [s for s in skills if s.name != s.label]
    print("\n## 이름 불일치(폴더 ≠ name)" if markdown else "\n[이름 불일치(폴더 ≠ name)]")
    for skill in mismatched:
        print(f"- 폴더 {skill.label} → name {skill.name}")
    if not mismatched:
        print("- 없음")

    print("\n## 중복(같은 name 또는 같은 내용)" if markdown else "\n[중복(같은 name 또는 같은 내용)]")
    duplicates = 0
    for a, b in combinations(skills, 2):
        if a.name == b.name or a.digest == b.digest:
            duplicates += 1
            reason = "같은 name" if a.name == b.name else "같은 내용"
            print(f"- {a.label} ↔ {b.label} ({reason})")
    if not duplicates:
        print("- 없음")

    print(f"\n## 겹침(설명 유사도 ≥ {OVERLAP_THRESHOLD:.2f}, 병합 후보)" if markdown else f"\n[겹침(설명 유사도 ≥ {OVERLAP_THRESHOLD:.2f}) — 병합 후보]")
    pairs = sorted(
        ((similarity(a.description, b.description), a, b) for a, b in combinations(skills, 2) if a.digest != b.digest),
        key=lambda item: item[0],
        reverse=True,
    )
    shown = [p for p in pairs if p[0] >= OVERLAP_THRESHOLD]
    for score, a, b in shown:
        print(f"- {score:.2f}  {a.label}({a.source}) ↔ {b.label}({b.source})")
    if not shown:
        print("- 없음")


def missing_auto_run(skills: list[Skill], own: list[str]) -> list[str]:
    """내 스킬(링크 포함) 중 '알아서 진행' 공통 규칙(auto-run.md)을 가리키지 않는 것."""
    return [
        s.label for s in skills
        if any(fnmatch.fnmatch(s.label, p) for p in own)
        and "auto-run.md" not in (s.folder / "SKILL.md").read_text(encoding="utf-8")
    ]


def report_auto_run(skills: list[Skill], own: list[str], markdown: bool) -> None:
    print("\n## 알아서 진행 규칙 없음" if markdown else "\n[알아서 진행 규칙(auto-run.md) 없음]")
    for label in missing_auto_run(skills, own) or ["없음"]:
        print(f"- {label}")


def propose(skills: list[Skill], text: str) -> None:
    ranked = sorted(((similarity(text, f"{s.name} {s.description}"), s) for s in skills), key=lambda x: x[0], reverse=True)
    print(f"[새 스킬 설명과 겹치는 기존 스킬 — 상위 {PROPOSE_LIMIT}]")
    for score, skill in ranked[:PROPOSE_LIMIT]:
        print(f"- {score:.2f}  {skill.label}({skill.source}): {skill.description[:90]}")
    top = ranked[0][0] if ranked else 0.0
    if top >= 0.5:
        verdict = "기존 스킬을 고치거나 확장(새로 만들지 않음)"
    elif top >= OVERLAP_THRESHOLD:
        verdict = "겹치는 부분이 있음 — 병합 또는 경계를 문서로 나눈 뒤 추가"
    else:
        verdict = "단어 점수로는 겹침이 안 보임 — 설명 언어가 다르면 점수가 0에 가깝다. 아래 목록을 읽고 의미로 판단할 것"
    print(f"판정 제안: {verdict} (최고 유사도 {top:.2f}). 최종 판단은 references/skill-planning.md 절차로.")
    print()
    print("[전체 목록 — 의미로 겹침을 판단할 때 읽는다]")
    catalog(skills)


def catalog(skills: list[Skill]) -> None:
    for skill in sorted(skills, key=lambda s: (s.source, s.label)):
        print(f"- [{skill.source}] {skill.label}: {skill.description[:110]}")


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="스킬 중복·겹침 점검")
    parser.add_argument("dirs", nargs="*", type=Path)
    parser.add_argument("--propose", default="")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--catalog", action="store_true")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="프로젝트 루트(shine.config.json의 ownSkills를 읽음)")
    args = parser.parse_args(argv)
    dirs = args.dirs or [d for d in (*(args.root / d for d in DEFAULT_DIRS), Path.home() / ".claude" / "skills") if d.is_dir()]
    own = own_patterns(args.root)
    if not own:
        print('(shine.config.json에 "ownSkills"가 없어 내 스킬을 구분하지 않습니다)')
    skills, empty, missing = scan(dirs, own)
    for base in missing:
        print(f"(폴더 없음: {base})")
    print(f"스킬 {len(skills)}개, 빈 폴더 {len(empty)}개 — {', '.join(str(d) for d in dirs)}\n")
    if args.catalog:
        catalog(skills)
        return 0
    if args.propose:
        propose(skills, args.propose)
        return 0
    report(skills, empty, args.markdown)
    report_auto_run(skills, own, args.markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
