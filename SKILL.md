---
name: dragon-shine-planning
description: 유니티 게임 계획·진행 관리 모드(어느 AI든). 마일스톤 로드맵, Phase 계획, 항목 상태(⬜/🟡/✅)와 이유, 계획 변경, 자식 세션 현황을 문서로 관리하고 현황판(html)·shine.py show로 보여 준다. "다음 뭐 해?", "이어서", "계획 세워", "로드맵", "이건 나중에", 자식 세션 보고, "메인이 지휘해", "스킬 만들어줘·정리해줘"에 사용. 코드는 쓰지 않는다. 구현은 이어서 설정의 `implementSkill`(기본 dragon-shine-sdd-tdd)로 넘긴다.
---

# dragon-shine-planning — 계획 + 진행 관리

> **알아서 진행:** 부르면 묻지 말고 추천안으로 끝까지 한다. 끝에 추천·제안을 고르게 한다. 돈·삭제·게임 방향처럼 되돌리기 어려운 것만 먼저 묻는다(`references/auto-run.md`).

**목적: 사용자가 언제든 상황을 보고 대처하게 한다.** 끝난 것·남은 것·지금 하는 일과 이유·막힌 것을 문서에 남기고 현황판(html)·스크립트로 보여 준다. 프로젝트 이름·경로는 `shine.config.json` 하나에만 있다. 처음이면 `SETUP.md`.

## 구성
| 파일 | 언제 읽나 |
|---|---|
| `scripts/shine.py` | `show`·`check`·`now`·`log`·`session`·`board`(현황판, `board html`이 사용자에게 보이는 기본 화면, 점검 `board audit`·`board where N`)·`init`. 표준 라이브러리만 |
| `references/main-checklist.md` | 메인 세션: 사용자 말을 받은 턴마다, 턴 끝 전에(점검 순서 한 장) |
| `scripts/doctor.py`, `SETUP.md` | 세션 첫 시작, 환경 점검 |
| `scripts/crew.py` | 세션 운영(이름 검사·에디터 풀 `pool`·순수 시험 `pure-test`·무거운 시험 차례 `heavy`·워크트리·정리 `tidy`) |
| `scripts/*.py`(그 밖) | 각 파일 맨 위 주석이 쓰임의 원본. 설정 읽기는 `settings.py`, git 부르기는 `gitcmd.py` 한 곳 |
| `scripts/effect.py` | 일하는 방식을 바꾼 효과 재기(자리 시간·토큰·합쳐진 커밋) |
| `references/auto-run.md` | 우리 스킬 공통: 알아서 진행, 추천·제안 고르기 |
| `references/milestone-close.md` | 마일스톤이 main에 들어간 직후 정리 체크리스트(git·세션·찌꺼기·로그·기억·환경 측정) |
| `references/flows.md` | 아래 흐름 이름에 해당할 때 |
| `references/board.md` | 진행 중 마일스톤의 할 일을 넣고·고치고·뺄 때, 중간 단계, 마일스톤 열고 닫기 |
| `references/build-management.md` | 항목 상태를 바꾸기 전, 계획 변경·범위 이탈 |
| `references/command-center.md` | 일을 나눌 때(3장), 자식 세션을 만들고 닫고 비울 때(5·6장) |
| `references/skill-planning.md`, `skill-anatomy.md`, `skill-decisions.md`, `ai-dev-method.md` | 스킬 추가·정리·고치기 |
| `references/agents.md`, `make-it-yours.md` | AI별 사용법, 다른 프로젝트로 옮기기 |
| `lean/` | `dragon-shine-lean` 스킬(토큰 아끼기·세션 사이 메시지 규칙) |
| `skills/` | 나머지 `dragon-shine-*` 스킬(한 폴더에 하나, 목록은 `USAGE.md` 1장) |
| `tools/` | 설치 도구(`install.py`: 스킬 폴더에 링크 걸기) |
| `guard/` | 언어·프로세스·긴 결과 지킴이 훅(SETUP.md 7~9장) |
| `pane/` | 선택: Claude Code 채팅 옆 패널(SETUP.md 3장). 기본 화면은 html 현황판 |

`shine.py`는 `python <스킬 폴더>/scripts/shine.py`의 줄임이다.

## 시작할 때 (모든 요청 공통)
0. 세션에서 처음이면 `doctor.py --root <프로젝트>`. `[실패]`는 `SETUP.md`의 해당 장으로 안내.
1. `shine.config.json`을 찾는다(없으면 새 프로젝트). `rules`(있으면) → `handoff` → `shine.py show`를 읽는다. 지난 대화는 추측하지 않는다.
2. `shine.py check`를 돌려 위반부터 고친다.

## 순서: 계획 → 구현 → 계획 (사용자 확인 2026-12-11)
1. **이 스킬**이 할 일을 고른다(항목 🟡). 2. **`implementSkill`**로 만든다. 3. **이 스킬**로 돌아와 증거를 보고 ✅, 다음 항목으로.
- 새 마일스톤 계획을 막 세웠으면 구현 시작을 한 번 묻는다. "이어서"·"M1 진행"처럼 이미 정한 계획이면 묻지 않고 2로 간다.
- 작은 수정·버그는 2만 한다. 계획에 없는 큰 기능은 1에서 항목부터 추가한다. 세부는 `references/flows.md` "계획에서 구현으로".

## 흐름 (세부는 `references/flows.md`의 같은 이름 절)
- 재개 ("이어서", "다음 뭐 해?") · 새 프로젝트 · 새 마일스톤 · 스킬 요청 · 지휘 · 자식 세션 보고 → `references/flows.md`
- "이건 나중에" / 계획 변경 → `references/build-management.md` "계획 변경"
- 스킬 자체를 고칠 때 → `references/flows.md` "스킬 자체를 고칠 때"

## 상태 규칙 (자세히는 board.md, build-management.md)
- **사용자에게 보일 때는 html 현황판**(사용자 2026-12-18 "html로 하니깐 더보기좋네"): `shine.py board html`이 `<프로젝트>/.shine/board.html`을 쓰고, 현황판이 바뀔 때마다 저절로 다시 쓴다. 오른쪽 브라우저 창에 `file:///.../.shine/board.html`로 띄우고, 다시 볼 땐 새로고침만. 패널(`pane/`)은 앱 모드 설치가 필요해 기본으로 쓰지 않는다.
- 진행 중 마일스톤의 할 일은 **개발 현황판**(`shine.py board`) 하나가 원본이다. 따로 목록·순서 문서를 만들지 않는다(순서는 항목의 순서 칸: 병합 → 요구 → 마일스톤). 단계는 `board sync`가 올리고 끝남은 사용자 승인으로만. 아래 표기는 현황판을 열지 않은 마일스톤 문서의 것이다.
- **"됐어?"류 물음에는 `board where N`·`board audit` 결과로 답한다**(`references/board.md` 8장).
- 표기는 `⬜`·`🟡`·`✅` 셋만. 만든 순간 🟡, 테스트 증거를 확인한 순간 ✅.
- 남은 항목(⬜·🟡)에는 반드시 `— 왜:`. AI가 판정 못 하는 것(손맛·그림·기기·결제)은 ✅로 올리지 않는다.
- 말없이 미루지 않는다. 진행 중 마일스톤은 항상 하나.

## 하지 않는 것
- 코드·씬·에셋을 고치지 않는다(구현은 `implementSkill`). 개발 기간을 약속하지 않는다. 상태 표기를 새로 만들지 않는다.
