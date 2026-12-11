"""언어 지킴이 훅을 Claude Code 전역 설정(~/.claude/settings.json)에 넣거나 뺀다.

여러 번 실행해도 결과가 같다(이 도구가 넣은 항목만 _source 표시로 찾아 바꾼다).
다른 훅(gstack 등)은 건드리지 않는다. 바꾸기 전 settings.json.bak-language-guard로 백업한다.

사용: python guard/install.py [--lang ko] [--remove] [--status]
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

SOURCE = "dragon-shine-language-guard"
GUARD = Path(__file__).resolve().with_name("language_guard.py")
SETTINGS = Path.home() / ".claude" / "settings.json"
HOOKS = (("UserPromptSubmit", "prompt", None), ("PostToolUse", "check", "*"), ("Stop", "check", None))


def load() -> dict:
    if not SETTINGS.is_file():
        return {}
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


def installed(settings: dict) -> list:
    hooks = settings.get("hooks", {})
    return [event for event, _, _ in HOOKS
            if any(entry.get("_source") == SOURCE for entry in hooks.get(event, []))]


def apply(settings: dict, lang: str, remove: bool) -> dict:
    hooks = settings.setdefault("hooks", {})
    command = f"python {GUARD.as_posix()}"
    for event, mode, matcher in HOOKS:
        entries = [entry for entry in hooks.get(event, []) if entry.get("_source") != SOURCE]
        if not remove:
            entry = {"_source": SOURCE,
                     "hooks": [{"type": "command", "command": f"{command} {mode} --lang {lang}", "timeout": 10}]}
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
    parser.add_argument("--lang", default="ko")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    settings = load()
    if args.status:
        events = installed(settings)
        print(f"설치됨: {', '.join(events)}" if events else "설치 안 됨")
        return 0 if len(events) == len(HOOKS) else 1
    if SETTINGS.is_file():
        shutil.copyfile(SETTINGS, SETTINGS.with_name("settings.json.bak-language-guard"))
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(apply(settings, args.lang, args.remove), ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print("언어 지킴이 훅을 뺐습니다." if args.remove else f"언어 지킴이 훅 3개를 넣었습니다(언어 {args.lang}). 새 세션부터 확실히 적용됩니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
