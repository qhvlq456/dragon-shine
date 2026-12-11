"""프로세스 지킴이 훅을 ~/.claude/settings.json에 넣거나 뺀다(여러 번 실행해도 같음, 다른 훅은 유지).

사용: python guard/install_process_guard.py [--remove] [--status]
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

GUARD = Path(__file__).resolve().with_name("process_guard.py")
SETTINGS = Path.home() / ".claude" / "settings.json"
HOOKS = (("PreToolUse", "check", "Bash|PowerShell|Write|Edit"), ("Stop", "clean --hook", None))


def is_mine(entry: dict) -> bool:
    return any(GUARD.name in hook.get("command", "") for hook in entry.get("hooks", []))


def installed(settings: dict) -> list:
    hooks = settings.get("hooks", {})
    return [event for event, _, _ in HOOKS if any(is_mine(entry) for entry in hooks.get(event, []))]


def apply(settings: dict, remove: bool) -> dict:
    hooks = settings.setdefault("hooks", {})
    for event, mode, matcher in HOOKS:
        entries = [entry for entry in hooks.get(event, []) if not is_mine(entry)]
        if not remove:
            entry = {"hooks": [{"type": "command", "command": f"python {GUARD.as_posix()} {mode}", "timeout": 30}]}
            if matcher:
                entry["matcher"] = matcher
            entries.append(entry)
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    return settings


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    settings = json.loads(SETTINGS.read_text(encoding="utf-8-sig")) if SETTINGS.is_file() else {}
    if args.status:
        events = installed(settings)
        print(f"설치됨: {', '.join(events)}" if events else "설치 안 됨")
        return 0 if len(events) == len(HOOKS) else 1
    if SETTINGS.is_file():
        shutil.copyfile(SETTINGS, SETTINGS.with_name("settings.json.bak-process-guard"))
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(apply(settings, args.remove), ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print("프로세스 지킴이 훅을 뺐습니다." if args.remove else "프로세스 지킴이 훅 2개를 넣었습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
