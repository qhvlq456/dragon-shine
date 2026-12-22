# AI별 사용법 — 같은 문서, 같은 규칙, 보는 방법만 다르다

문서(로드맵·마일스톤·상태 파일)와 `scripts/shine.py`는 어느 AI에서나 같다. 스킬 원본은 `<이 저장소>`이고, 각 프로젝트의 스킬 폴더(`.agents/skills`·`.claude/skills` 등)에는 링크가 있다. 처음이면 `SETUP.md`로 환경을 점검한다.

| AI | 스킬을 읽는 법 | 계획 보기 | 상태 고치기 |
|---|---|---|---|
| Claude Code(데스크톱·CLI) | 스킬 `dragon-shine-planning` | html 현황판(`shine.py board html`) + `shine.py show`. 선택: 채팅 옆 패널(`pane/` 모드, `/shine`) | `shine.py now/log/session/board` |
| Codex | `.codex/skills/dragon-shine-planning/SKILL.md` | `python <스킬 폴더>/scripts/shine.py show` | 같음 |
| Cursor | `.cursor/skills/…` 또는 규칙에서 이 파일을 가리킴 | 같음(터미널) | 같음 |
| Gemini·기타 | 이 SKILL.md를 직접 읽음 | 같음 | 같음 |

## 공통 약속
- 사용자에게 보고할 때는 `shine.py show`가 보여 주는 내용을 그대로 요약한다: 마일스톤 진행률, 지금 Phase, 남은 항목과 막힌 이유, 사용자가 볼 것, 자식 세션.
- 일을 마치면 `shine.py check`가 통과해야 한다(종료 코드 0). 실패하면 고치고 커밋한다.
- `now`·`session`은 메인만 쓴다. 할 일은 맡은 대장이 `shine.py board`로 고친다(여러 세션이 함께 써도 잠금으로 안전). `.shine/` 파일은 손으로 고치지 않는다.
- 자식 세션을 띄울 수 없는 AI는 `sessions`를 비워 둔다.

## 선택 기능: Claude Code 패널 올리기
기본 화면은 html 현황판이라 이 절은 건너뛰어도 된다. 채팅 옆에 같은 내용을 띄우고 싶을 때만 한다.
- 개발 중: `pane/`을 `~/.claude/dev-mods/<세션 id>/dragon-shine-planning-pane/`에 **연결**한다(복사 금지, `plugin-authoring` 개발 모드). Windows: `New-Item -ItemType Junction -Path <설치 자리> -Target <이 저장소>\pane`, Mac·Linux: `ln -s`. 복사본이 있으면 `doctor.py`가 실패로 알린다.
- 고정: `claude --plugin-dir <이 저장소>\pane`.
- 검사: `claude plugin validate <이 저장소>\pane`.
- 패널은 `shine.config.json`(루트·`docs/`·`Docs/`, 없으면 기본값)을 읽어 경로를 정한다. 4초마다 다시 읽는다.
