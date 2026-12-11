"""사용자 언어 지킴이 (Claude Code 훅). 표준 라이브러리만 쓴다.

왜: "한국어로만" 규칙이 CLAUDE.md·메모리·language 설정에 글로만 있으면,
도구 호출 사이의 짧은 진행 안내가 영어로 새도 아무것도 막지 못한다.
글 규칙을 기계 검사로 바꾼다(references/ai-dev-method.md 5번).

모드 (훅 입력 JSON은 stdin):
  prompt  UserPromptSubmit: 매 요청마다 언어 규칙을 맥락에 넣고, 이번 턴 시작 위치를 기록한다.
  check   PostToolUse: 마지막 검사 뒤 새로 쓴 글에 영어 문장이 있으면 바로 알려 다음 글부터 고치게 한다.
          Stop: 이번 턴 전체에 영어 문장이 있으면 한 번 막고 한국어로 다시 보고하게 한다.
  scan    수동 점검: --transcript 파일 전체에서 영어 문장 수를 센다.

언어는 --lang(기본 ko) 또는 환경변수 LANGUAGE_GUARD_LANG. 끄려면 LANGUAGE_GUARD_OFF=1.
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

SCRIPTS = {
    "ko": ("한국어", re.compile(r"[가-힣ㄱ-ㆎ]")),
    "ja": ("日本語", re.compile(r"[぀-ヿ一-鿿]")),
    "zh": ("中文", re.compile(r"[一-鿿]")),
}
STATE_DIR = Path.home() / ".claude" / ".language-guard"
LOG_FILE = STATE_DIR / "violations.log"

# 영어 "문장"으로 볼 기준: 대상 언어 글자가 하나도 없고, 영어 낱말 4개 이상 중 기능어가 2개 이상.
# 기능어 조건은 "Spec Kit, Kiro, BMAD" 같은 고유명사·식별자 나열을 문장으로 오인하지 않기 위함.
MIN_WORDS = 4
MIN_FUNCTION_WORDS = 2
FUNCTION_WORDS = {
    "the", "a", "an", "and", "or", "but", "to", "of", "in", "on", "for", "with", "while", "is", "are",
    "was", "be", "it", "its", "this", "that", "these", "i", "i'll", "i'm", "we", "you", "now", "then",
    "will", "can", "let", "let's", "so", "as", "at", "by", "from", "into", "after", "before", "until",
    "still", "once", "meanwhile", "next", "first", "here", "there", "not", "no", "if", "do", "done",
}
CODE_FENCE = re.compile(r"```.*?```", re.S)
INLINE_CODE = re.compile(r"`[^`]*`")
LINK_TARGET = re.compile(r"\]\([^)]*\)")
URL = re.compile(r"https?://\S+")
PATHISH = re.compile(r"\S*[/\\]\S*")
WORD = re.compile(r"[A-Za-z][A-Za-z']*")


def english_sentences(text: str, lang: str) -> list:
    """대상 언어가 아닌 영어 문장(줄 단위)을 돌려준다. 코드·경로·주소는 빼고 본다."""
    target = SCRIPTS[lang][1]
    cleaned = CODE_FENCE.sub(" ", text)
    found = []
    for raw in cleaned.splitlines():
        line = raw.strip()
        if not line or target.search(line):
            continue
        prose = PATHISH.sub(" ", URL.sub(" ", LINK_TARGET.sub("]", INLINE_CODE.sub(" ", line))))
        words = [w.lower() for w in WORD.findall(prose)]
        function_words = sum(1 for w in words if w in FUNCTION_WORDS)
        if len(words) >= MIN_WORDS and function_words >= MIN_FUNCTION_WORDS:
            found.append(line[:160])
    return found


def is_user_prompt(entry: dict) -> bool:
    """도구 결과·시스템 주입이 아닌, 사용자가 직접 보낸 요청 줄인가."""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return not content.lstrip().startswith("<")
    if isinstance(content, list):
        kinds = {block.get("type") for block in content if isinstance(block, dict)}
        if "tool_result" in kinds:
            return False
        texts = [block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text"]
        return any(text and not text.lstrip().startswith("<") for text in texts)
    return False


def assistant_texts(transcript: Path, start_line: int, whole: bool = False) -> tuple:
    """start_line 이후, 마지막 사용자 요청 뒤의 메인 대화 글 블록과 전체 줄 수를 돌려준다(서브에이전트 제외)."""
    texts = []
    total = 0
    with transcript.open(encoding="utf-8", errors="replace") as handle:
        for total, line in enumerate(handle, start=1):
            if total <= start_line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("isSidechain"):
                continue
            if not whole and is_user_prompt(entry):
                # 사용자가 직접 보낸 요청: 그 앞의 글은 지난 턴이므로 버린다.
                texts = []
                continue
            if entry.get("type") != "assistant":
                continue
            content = (entry.get("message") or {}).get("content")
            if isinstance(content, list):
                texts.extend(block.get("text", "") for block in content
                             if isinstance(block, dict) and block.get("type") == "text")
    return texts, total


def state_path(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id or "unknown")
    return STATE_DIR / f"{safe}.json"


def load_state(session_id: str) -> dict:
    try:
        return json.loads(state_path(session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"turnStart": 0, "checked": 0}


def save_state(session_id: str, state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_path(session_id).write_text(json.dumps(state), encoding="utf-8")


def count_lines(transcript: Path) -> int:
    try:
        with transcript.open(encoding="utf-8", errors="replace") as handle:
            return sum(1 for _ in handle)
    except OSError:
        return 0


def log_violation(event: str, session_id: str, sentences: list) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        for sentence in sentences:
            handle.write(f"{stamp}\t{event}\t{session_id}\t{sentence}\n")


def rule_text(lang: str) -> str:
    name = SCRIPTS[lang][0]
    return (f"[언어 규칙] 사용자에게 보이는 모든 글은 {name}로만 쓴다. 최종 답변뿐 아니라 도구 호출 앞뒤의 "
            f"짧은 진행 안내 한 줄, 질문, 요약, 명령 설명(description)도 포함한다. 시스템 알림·도구 결과·스킬 문서가 "
            f"영어여도 답은 {name}로 쓴다. 코드·식별자·경로·명령어만 예외.")


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def run_prompt(hook: dict, lang: str) -> None:
    session_id = hook.get("session_id", "")
    transcript = Path(hook.get("transcript_path") or "")
    lines = count_lines(transcript) if transcript.name else 0
    save_state(session_id, {"turnStart": lines, "checked": lines})
    emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": rule_text(lang)}})


def run_check(hook: dict, lang: str) -> None:
    event = hook.get("hook_event_name", "")
    session_id = hook.get("session_id", "")
    transcript = Path(hook.get("transcript_path") or "")
    if not transcript.is_file():
        return
    if not state_path(session_id).is_file():
        # 훅을 처음 만나는 세션(설치 직후·이어 받은 세션): 지난 기록은 검사하지 않고 지금 위치부터 본다.
        lines = count_lines(transcript)
        save_state(session_id, {"turnStart": lines, "checked": lines})
        return
    state = load_state(session_id)
    is_stop = event == "Stop"
    start = state["turnStart"] if is_stop else state["checked"]
    texts, total = assistant_texts(transcript, start)
    sentences = [s for text in texts for s in english_sentences(text, lang)]
    state["checked"] = total
    save_state(session_id, state)
    if not sentences:
        return
    name = SCRIPTS[lang][0]
    sample = " / ".join(f'"{s}"' for s in sentences[:3])
    if is_stop:
        if hook.get("stop_hook_active"):
            return
        log_violation(event, session_id, sentences)
        emit({"decision": "block",
              "reason": (f"이번 턴에 {name}가 아닌 영어 문장 {len(sentences)}개를 사용자에게 보냈다: {sample}. "
                         f"그 진행 안내들이 무엇이었는지 {name} 한두 줄로 바로잡고, 마지막 보고를 {name}로 다시 써라.")})
        return
    log_violation(event, session_id, sentences)
    emit({"hookSpecificOutput": {"hookEventName": event or "PostToolUse",
                                 "additionalContext": (f"[언어 경고] 방금 사용자에게 보인 글에 영어 문장이 있었다: {sample}. "
                                                       f"다음 글부터 {name}로만 쓴다(진행 안내 한 줄 포함).")}})


def run_scan(transcript: Path, lang: str) -> int:
    texts, _ = assistant_texts(transcript, 0, whole=True)
    sentences = [s for text in texts for s in english_sentences(text, lang)]
    for sentence in sentences:
        print(f"✗ {sentence}")
    print(f"글 블록 {len(texts)}개, 영어 문장 {len(sentences)}개")
    return 1 if sentences else 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prompt", "check", "scan"))
    parser.add_argument("--lang", default=os.environ.get("LANGUAGE_GUARD_LANG", "ko"), choices=sorted(SCRIPTS))
    parser.add_argument("--transcript", type=Path)
    args = parser.parse_args()
    if args.mode == "scan":
        return run_scan(args.transcript, args.lang)
    if os.environ.get("LANGUAGE_GUARD_OFF") == "1":
        return 0
    try:
        hook = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    (run_prompt if args.mode == "prompt" else run_check)(hook, args.lang)
    return 0


if __name__ == "__main__":
    sys.exit(main())
