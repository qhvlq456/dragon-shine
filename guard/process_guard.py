"""프로세스 지킴이 훅. 끝나지 않는 대기 명령을 막고, 남은 bash·tail을 정리한다.

사용: python guard/process_guard.py check         # PreToolUse 훅(표준 입력 JSON)
      python guard/process_guard.py clean         # 지금 정리(--dry-run이면 세기만)
      python guard/process_guard.py clean --hook  # Stop 훅(10분에 한 번만, CPU가 높으면 기록도)
      python guard/process_guard.py cpu           # CPU 높았던 때 기록 보기(~/.claude/.process-guard/cpu_high.csv)
끄기: 환경변수 PROCESS_GUARD_OFF=1
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# 명령 자리에 온 것만 잡는다(따옴표 속 검색어·커밋 메시지는 통과, timeout으로 감싼 것도 통과).
COMMAND_START = r"(?:^|[;&|({]|\b(?:do|then|else|exec|nohup)\b|-c\s*[\"'])\s*"
ENDLESS = re.compile(COMMAND_START + r"(?:tail\b[^;&|\n]*\s(?:-\w*[fF]\w*|--follow\S*)\s[^;&|\n]*/dev/null|sleep\s+inf(?:inity)?\b)",
                     re.MULTILINE)
SCRIPT_PATH = re.compile(r"[^\s\"';&|()<>]+\.(?:sh|bash)\b")
SCRIPT_SUFFIXES = {".sh", ".bash"}
SCRIPT_MAX_BYTES = 200_000
REASON = ("끝나지 않는 대기 명령(tail -f /dev/null, sleep infinity)은 bash·tail·콘솔 창 호스트가 계속 쌓여 금지입니다. "
          "유니티 컴파일·테스트는 `unity status --until-ready`나 상태 조회 명령에 `timeout 초`를 붙여 기다리고, "
          "몇 초 쉬기는 `python -c \"import time; time.sleep(5)\"`처럼 스스로 끝나는 명령을 씁니다.")
TAIL_AGE_MINUTES = 10
BASH_AGE_MINUTES = 120
HOOK_INTERVAL_SECONDS = 600
STAMP = Path.home() / ".claude" / ".process-guard" / "last-clean"
QUERY = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;$n=Get-Date;"
         "ConvertTo-Json -Compress @(Get-CimInstance Win32_Process|ForEach-Object{[pscustomobject]@{"
         "id=$_.ProcessId;parent=$_.ParentProcessId;name=$_.Name;command=$_.CommandLine;"
         "age=($n-$_.CreationDate).TotalMinutes}})")
CLEANABLE = {"bash.exe", "tail.exe"}
# CPU가 이 값을 넘으면 누가 썼는지 남긴다(사용자 2026-12-20 "CPU 100%가 빈번"). 예전 원인은 세션마다 뜬 유니티 MCP.
CPU_HIGH_PERCENT = 85
CPU_TOP = 8
CPU_LOG = STAMP.parent / "cpu_high.csv"
CPU_QUERY = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
             "$t=(Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter \"Name='_Total'\").PercentProcessorTime;"
             "$p=Get-CimInstance Win32_PerfFormattedData_PerfProc_Process|Where-Object{$_.Name -notin '_Total','Idle'}|"
             "Sort-Object PercentProcessorTime -Descending|Select-Object -First %d|ForEach-Object{\"$($_.Name)=$($_.PercentProcessorTime)\"};"
             "ConvertTo-Json -Compress @{total=$t;top=@($p)}" % CPU_TOP)
# 세션마다 늘어나는 것들(셸 명령 글자에 걸리지 않게 프로그램 이름까지 본다). 수가 기록에 남으면 원인을 바로 안다.
COUNTED = (("unity_mcp", lambda p: p["name"].lower() == "unity.exe" and " mcp" in (p.get("command") or "")),
           ("unity_editor", lambda p: p["name"] == "Unity.exe" and "AssetImportWorker" not in (p.get("command") or "")),
           ("import_worker", lambda p: p["name"] == "Unity.exe" and "AssetImportWorker" in (p.get("command") or "")),
           ("claude_code", lambda p: p["name"].lower() == "claude.exe" and "claude-code" in (p.get("command") or "")),
           ("dotnet", lambda p: p["name"].lower() == "dotnet.exe"),
           ("python", lambda p: p["name"].lower() == "python.exe"))
# 프로젝트마다 다른 프로그램은 여기 적지 않고 그 프로젝트 설정의 "guard": {"counted": {...}}에서 읽는다(SETUP.md 8장).
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def project_counted(cwd: Path) -> tuple:
    """프로젝트 설정이 더 세라고 한 프로그램. 형식: {"이름": {"names": ["실행 파일"], "command": "명령줄에 든 글자"}}.
    설정이 없거나 읽지 못하면 빈 목록(기록만 줄고, 막는 일에는 쓰이지 않는다)."""
    try:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import settings
        folder = next((f for f in (cwd, *cwd.parents) if settings.config_file(f)), None)
        wanted = (settings.read_file(folder).get("guard") or {}).get("counted") or {} if folder else {}
        return tuple((str(name), counted_test(rule)) for name, rule in wanted.items() if isinstance(rule, dict))
    except (ImportError, OSError, ValueError, AttributeError, TypeError):
        return ()


def counted_test(rule: dict):
    names = {str(name).lower() for name in rule.get("names") or []}
    word = str(rule.get("command") or "")
    return lambda p: (not names or p["name"].lower() in names) and word in (p.get("command") or "")


def to_native(path: str, cwd: str) -> Path:
    match = re.match(r"^/([a-zA-Z])/(.*)$", path)
    native = Path(f"{match.group(1)}:/{match.group(2)}") if match else Path(os.path.expanduser(path))
    return native if native.is_absolute() else Path(cwd or ".") / native


def scripts_in(command: str, cwd: str):
    for found in SCRIPT_PATH.findall(command):
        path = to_native(found, cwd)
        try:
            if path.is_file() and path.stat().st_size <= SCRIPT_MAX_BYTES:
                yield path, path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue


def violation(event: dict) -> str:
    """막아야 하면 어디서 걸렸는지, 아니면 빈 문자열."""
    tool, data = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool in ("Write", "Edit"):
        path = data.get("file_path", "")
        text = data.get("content") or data.get("new_string") or ""
        return path if Path(path).suffix in SCRIPT_SUFFIXES and ENDLESS.search(text) else ""
    command = data.get("command", "")
    if ENDLESS.search(command):
        return "명령"
    for path, text in scripts_in(command, event.get("cwd", "")):
        if ENDLESS.search(text):
            return str(path)
    return ""


def check() -> int:
    if os.environ.get("PROCESS_GUARD_OFF") == "1":
        return 0
    try:
        where = violation(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except (ValueError, AttributeError, TypeError):
        return 0
    if where:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"{REASON} (걸린 곳: {where})"}}, ensure_ascii=False))
    return 0


def targets(processes: list) -> list:
    """정리할 프로세스. 부모가 살아 있는 bash와 다른 프로그램은 절대 넣지 않는다."""
    by_id = {p["id"]: p for p in processes}
    parents = {p["parent"] for p in processes}
    result = []
    for p in processes:
        if p["name"] not in CLEANABLE:
            continue
        command = p.get("command") or ""
        if p["name"] == "tail.exe":
            if re.search(r"-f\s+/dev/null\s*$", command) and p["age"] >= TAIL_AGE_MINUTES:
                result.append(p)
            continue
        parent = by_id.get(p["parent"])
        orphan = parent is None or parent["age"] < p["age"]
        if orphan and p["id"] not in parents and p["age"] >= BASH_AGE_MINUTES and "CLAUDE" in command.upper():
            result.append(p)
    return result


def clean(dry_run: bool, from_hook: bool) -> int:
    if os.name != "nt" or os.environ.get("PROCESS_GUARD_OFF") == "1":
        return 0
    if from_hook:
        if STAMP.is_file() and time.time() - STAMP.stat().st_mtime < HOOK_INTERVAL_SECONDS:
            return 0
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.touch()
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", QUERY],
                             capture_output=True, timeout=15).stdout
        processes = json.loads(out.decode("utf-8-sig"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0
    if from_hook:
        record_cpu(processes)
    found = targets(processes)
    if not dry_run:
        for start in range(0, len(found), 100):
            ids = [arg for p in found[start:start + 100] for arg in ("/PID", str(p["id"]))]
            subprocess.run(["taskkill", "/F", *ids], capture_output=True, timeout=30)
    if not from_hook:
        print(f"{'정리 대상' if dry_run else '정리함'}: bash {sum(p['name'] == 'bash.exe' for p in found)}개, "
              f"tail {sum(p['name'] == 'tail.exe' for p in found)}개")
    return 0


def record_cpu(processes: list) -> None:
    """CPU가 높을 때만 한 줄: 시각, 전체 %, 많이 쓴 프로세스, 세션마다 늘어나는 것들의 수."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", CPU_QUERY],
                             capture_output=True, timeout=20).stdout
        load = json.loads(out.decode("utf-8-sig"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return
    if int(load.get("total") or 0) < CPU_HIGH_PERCENT:
        return
    counts = count_text(processes, (*COUNTED, *project_counted(Path.cwd())))
    fresh = not CPU_LOG.is_file()
    with CPU_LOG.open("a", encoding="utf-8") as log:
        if fresh:
            log.write("time,total,top,counts\n")
        log.write(f"{time.strftime('%Y-%m-%d %H:%M')},{load['total']},{' '.join(load.get('top') or [])},{counts}\n")


def count_text(processes: list, counted: tuple) -> str:
    return " ".join(f"{name}={sum(1 for p in processes if test(p))}" for name, test in counted)


def show_cpu() -> int:
    if not CPU_LOG.is_file():
        print("CPU가 높았던 기록 없음")
        return 0
    print("\n".join(CPU_LOG.read_text(encoding="utf-8").splitlines()[-20:]))
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "clean", "cpu"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--hook", action="store_true")
    args = parser.parse_args()
    if args.mode == "cpu":
        return show_cpu()
    return check() if args.mode == "check" else clean(args.dry_run, args.hook)


if __name__ == "__main__":
    sys.exit(main())
