#!/usr/bin/env python3
"""dragon-shine-planning 환경 점검 — 이 스킬을 쓰기 전에 환경이 갖춰졌는지 확인한다.

사용법:  python doctor.py [--root 프로젝트_루트]
각 항목을 [통과]·[경고]·[실패]로 보여 주고, 실패가 하나라도 있으면 종료 코드 1.
실패 항목마다 고치는 방법을 함께 출력한다(자세한 설치는 SETUP.md).
파이썬 자체가 없으면 이 파일을 실행할 수 없으므로 먼저 Test-ShineEnvironment.ps1(Windows)이나
check-environment.sh(macOS·Linux)를 돌린다.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings  # noqa: E402

MIN_PYTHON = (3, 9)
SKILL_ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = (
    "SKILL.md",
    "scripts/shine.py",
    "scripts/board.py",
    "scripts/shine_files.py",
    "references/build-management.md",
    "references/templates/ROADMAP.md",
    "references/templates/M1.md",
    "pane/.claude-plugin/plugin.json",
    "pane/hooks/register.tsx",
)


class Report:
    def __init__(self) -> None:
        self.failed = 0
        self.warned = 0

    def ok(self, text: str) -> None:
        print(f"[통과] {text}")

    def warn(self, text: str, fix: str) -> None:
        self.warned += 1
        print(f"[경고] {text}\n       → {fix}")

    def fail(self, text: str, fix: str) -> None:
        self.failed += 1
        print(f"[실패] {text}\n       → {fix}")


def check_python(report: Report) -> None:
    version = sys.version_info
    label = f"파이썬 {version.major}.{version.minor}.{version.micro} ({sys.executable})"
    if version < MIN_PYTHON:
        report.fail(label, f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상을 설치한다(SETUP.md 1장).")
        return
    report.ok(label)


def check_encoding(report: Report) -> None:
    try:
        "🐉✅🟡⬜".encode(sys.stdout.encoding or "ascii")
        report.ok(f"출력 인코딩 {sys.stdout.encoding}(이모지·한글 출력 가능)")
    except (UnicodeEncodeError, LookupError):
        report.warn(
            f"출력 인코딩 {sys.stdout.encoding}에서 이모지가 깨질 수 있음",
            "shine.py는 스스로 UTF-8로 바꾸지만, 다른 스크립트를 위해 환경 변수 PYTHONUTF8=1을 권장(SETUP.md 2장).",
        )


def check_tool(report: Report, name: str, required: bool, fix: str) -> None:
    path = shutil.which(name)
    if path is None:
        (report.fail if required else report.warn)(f"{name} 없음", fix)
        return
    try:
        out = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=20)
        version = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "버전 알 수 없음"
    except (OSError, subprocess.SubprocessError):
        version = "버전 확인 실패"
    report.ok(f"{name}: {version}")


def check_skill_files(report: Report) -> None:
    missing = [f for f in REQUIRED_FILES if not (SKILL_ROOT / f).is_file()]
    if missing:
        report.fail(f"스킬 파일 없음: {', '.join(missing)}", f"{SKILL_ROOT}를 저장소에서 다시 받는다(git pull 또는 git clone).")
        return
    report.ok(f"스킬 파일 {len(REQUIRED_FILES)}개 ({SKILL_ROOT})")


def check_project(report: Report, root: Path) -> None:
    config_path = settings.config_file(root)
    if config_path is None:
        report.warn(
            f"프로젝트 설정 없음({root})",
            f'새 프로젝트면: python "{SKILL_ROOT / "scripts" / "shine.py"}" init --project "이름"',
        )
        return
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        report.fail(f"설정 형식 오류 {config_path}: {error}", "JSON 문법을 고친다(쉼표·따옴표).")
        return
    report.ok(f"프로젝트 설정 {config_path.relative_to(root)} (이름: {config.get('project', '?')})")
    roadmap = root / config.get("roadmap", "docs/ROADMAP.md")
    if roadmap.is_file():
        report.ok(f"로드맵 {roadmap.relative_to(root)}")
    else:
        report.fail(f"로드맵 없음: {roadmap}", "shine.py init 으로 뼈대를 만들거나 설정의 roadmap 경로를 고친다.")
    status_dir = config.get("status", ".shine/status.json").split("/")[0]
    ignore = root / ".gitignore"
    if ignore.is_file() and status_dir not in ignore.read_text(encoding="utf-8"):
        report.warn(f"상태 폴더 {status_dir}가 .gitignore에 없음", f".gitignore에 /{status_dir}/ 한 줄 추가(상태 파일은 세션마다 바뀜).")


def check_session_programs(report: Report, root: Path) -> None:
    """command로 여는 연결은 세션마다 프로그램을 하나씩 띄워 CPU를 쓴다. 키가 들어 있을 수 있어 이름만 보여 준다."""
    path = root / ".mcp.json"
    if not path.is_file():
        return
    try:
        servers = json.loads(path.read_text(encoding="utf-8-sig")).get("mcpServers", {})
        starting = [name for name, server in servers.items() if "command" in server.keys()]
    except (ValueError, AttributeError):
        report.fail(f"연결 설정을 읽지 못함: {path}", 'JSON 문법과 모양을 고친다: {"mcpServers": {"이름": {"type": "http", "url": "주소"}}}')
        return
    if starting:
        report.fail(f".mcp.json에 세션마다 프로그램을 띄우는 연결(command): {', '.join(starting)}",
                    "주소 연결(url)로 바꾸거나 지우고 명령줄 도구를 쓴다. 꼭 필요하면 하나만 띄워 여러 세션이 나눠 쓴다(dragon-shine-editor-pool 2-3장).")
        return
    report.ok(f".mcp.json 연결 {len(servers)}개에 세션마다 뜨는 프로그램 없음")


def check_link(report: Report, root: Path) -> None:
    personal = Path.home() / ".claude" / "skills" / "dragon-shine-planning"
    if personal.exists():
        report.ok(f"스킬 연결 {personal} (모든 프로젝트)")
        return
    for skills in (".agents/skills", ".claude/skills", ".codex/skills", ".cursor/skills"):
        candidate = root / skills / "dragon-shine-planning"
        if candidate.exists():
            report.ok(f"스킬 연결 {skills}/dragon-shine-planning → {os.path.realpath(candidate)}")
            return
    report.warn(
        "dragon-shine 스킬 연결이 없음",
        f'python "{SKILL_ROOT / "tools" / "install.py"}"  (SETUP.md 4장)',
    )


def linked_to_a_checkout(path: Path, original: str) -> bool:
    """이 폴더의 pane이거나, 같은 도구의 다른 작업 폴더(워크트리)의 pane으로 걸린 연결인가."""
    real = os.path.normcase(os.path.realpath(path))
    if real == original:
        return True
    linked = real != os.path.normcase(os.path.abspath(path))
    return linked and (Path(real).parent / "scripts" / "shine.py").is_file()


def check_pane_copies(report: Report, mods: Path | None = None) -> None:
    """패널 설치본은 원본 폴더 연결이어야 한다. 복사본이면 원본을 고쳐도 옛 패널이 돈다."""
    mods = mods or Path.home() / ".claude" / "dev-mods"
    original = os.path.normcase(os.path.realpath(SKILL_ROOT / "pane"))
    installed = sorted(mods.glob("*/dragon-shine-planning-pane")) if mods.is_dir() else []
    copies = [path for path in installed if not linked_to_a_checkout(path, original)]
    for path in copies:
        report.fail(f"패널 설치본이 원본 연결이 아닌 복사본: {path}",
                    f'복사본을 지우고 연결한다: New-Item -ItemType Junction -Path "{path}" -Target "{SKILL_ROOT / "pane"}"')
    if installed and not copies:
        report.ok(f"패널 설치본 {len(installed)}개 모두 원본 연결")


def user_settings_text() -> str:
    """사용자 설정(~/.claude/settings.json)의 글. 없으면 빈 글."""
    path = Path.home() / ".claude" / "settings.json"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def check_language_guard(report: Report) -> None:
    text = user_settings_text()
    if "language_guard.py" in text:
        report.ok("언어 지킴이 훅 설치됨(~/.claude/settings.json)")
        return
    report.warn("언어 지킴이 훅 없음 — Claude Code가 진행 안내를 영어로 흘려도 막지 못함",
                f'python "{SKILL_ROOT / "guard" / "install.py"}" --lang ko  (SETUP.md 7장)')


def check_process_guard(report: Report) -> None:
    text = user_settings_text()
    if "process_guard.py" in text:
        report.ok("프로세스 지킴이 훅 설치됨(~/.claude/settings.json)")
        return
    report.warn("프로세스 지킴이 훅 없음 — 끝나지 않는 bash·tail이 쌓여도 막지 못함",
                f'python "{SKILL_ROOT / "guard" / "install_process_guard.py"}"  (SETUP.md 8장)')


def check_long_result_guard(report: Report, root: Path) -> None:
    """사용자 설정이나 프로젝트 설정(.claude/settings.json) 어느 쪽에 넣어도 된다."""
    project = root / ".claude" / "settings.json"
    in_project = project.is_file() and "long_result_guard.py" in project.read_text(encoding="utf-8", errors="replace")
    if in_project or "long_result_guard.py" in user_settings_text():
        report.ok(f"긴 결과 지킴이 훅 설치됨({'프로젝트 .claude/settings.json' if in_project else '~/.claude/settings.json'})")
        return
    report.warn("긴 결과 지킴이 훅 없음 — 긴 명령 결과가 그대로 쌓여 그 뒤 모든 요청이 다시 읽음",
                f'settings.json의 hooks.PostToolUse에 "{SKILL_ROOT / "guard" / "long_result_guard.py"}"를 더한다(SETUP.md 9장)')


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="dragon-shine-planning 환경 점검")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="점검할 프로젝트 루트(기본: 현재 폴더)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    report = Report()
    print(f"dragon-shine-planning 환경 점검 — 스킬 {SKILL_ROOT} / 프로젝트 {root}\n")
    check_python(report)
    check_encoding(report)
    check_tool(report, "git", True, "git을 설치한다(SETUP.md 1장). 상태 확인과 커밋에 필요.")
    check_tool(report, "node", False, "Claude Code 패널 타입 검사(tsc)에만 필요. 없어도 shine.py는 동작.")
    check_tool(report, "claude", False, "Claude Code 패널을 쓸 때만 필요. 다른 AI는 shine.py show로 본다.")
    check_skill_files(report)
    check_project(report, root)
    check_session_programs(report, root)
    check_language_guard(report)
    check_process_guard(report)
    check_long_result_guard(report, root)
    check_link(report, root)
    check_pane_copies(report)
    print(f"\n결과: 실패 {report.failed} · 경고 {report.warned}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
