# dragon-shine 사용법

내 스킬(`dragon-shine-*`)을 언제, 어떻게 쓰는지 한 장으로 정리한 문서다. 설치·환경 문제는 [SETUP.md](SETUP.md), 스킬 내부 규칙은 각 `SKILL.md`를 본다.

## 1. 스킬 한눈에 보기
| 스킬 | 하는 일 | 부르는 법 | 원본 위치 |
|---|---|---|---|
| `dragon-shine-planning` | 마일스톤·개발 현황판(대·중·소 분류), 자식 세션 현황을 문서로 관리하고 현황판(html)으로 보여 줌 | "다음 뭐 해?", "어디까지 했어?", "계획 세워", "이건 나중에", `/dragon-shine-planning` | 이 저장소 루트 |
| `dragon-shine-lean` | 토큰을 아끼는 작업 규칙 | "토큰 아껴", `/dragon-shine-lean` | `lean/` |
| `dragon-shine-sdd-tdd` | 기능 개발·버그 수정: 로직은 테스트로, 표현은 화면 캡처로 | "만들어줘", "구현해줘", "고쳐줘" | `skills/` |
| `dragon-shine-unity-verify` | 컴파일·테스트 실행과 증거 | "테스트 돌려", "검증해" | `skills/` |
| `dragon-shine-unity-code-review` | 새 눈으로 C# 리뷰 | "리뷰해줘" | `skills/` |
| `dragon-shine-game-qa` | 직접 플레이하며 버그·성능 점검 | "QA 해줘", "출시 전 점검" | `skills/` |
| `dragon-shine-hd2d-asset-pipeline` | 2D 도트·이펙트 제작 규격 | 도트·이펙트 작업, "스킬 연출 만들어줘" | `skills/` |
| `dragon-shine-approved-assets` | 확정본을 한 폴더에 한 벌만 두고 탈락안·옛 그림을 치움 | "합격", "이걸로 하자", "옛날 그림 지워" | `skills/` |
| `dragon-shine-editor-pool` | 켜 둔 유니티 에디터 몇 개를 차례로 나눠 씀 | "에디터 자리", "풀 비었어?" | `skills/` |
| `dragon-shine-merge` | 여러 분기를 합칠 때 충돌을 미리 보고 종류별로 풂 | "병합해", "충돌 났어" | `skills/` |
| `dragon-shine-scene-structure` | 씬은 뼈대만 남기고 부품은 프리팹과 풀로 | "하이어라키 정리", "풀링해" | `skills/` |
| `dragon-shine-session-tidy` | 겹치거나 끝난 세션·워크트리·분기·문서 정리 | "세션 정리", "git 정리", "문서 중복" | `skills/` |
| `dragon-shine-unattended` | 자리를 비운 동안 이어서 진행 | "무인으로 진행해", "자는 동안 해줘" | `skills/` |
| 현황판(html) | 진행 중 마일스톤의 할 일·단계·막힘을 html 한 장으로 | "현황판 보여줘", `shine.py board html` | `scripts/` |
| 마일스톤 패널(선택) | 채팅 오른쪽에 로드맵·Phase·자식 세션 표시 | 채팅 입력창에 `/shine` | `pane/` |
| 긴 결과 지킴이 | 명령 결과가 3천 자를 넘으면 다음부터 줄이라고 알림 | 설치 후 자동 | `guard/` |
| 언어 지킴이 | 사용자에게 보이는 글에 영어 문장이 섞이면 경고·차단 | 설치 후 자동 | `guard/` |
| 프로세스 지킴이 | 끝나지 않는 대기 명령 차단, 안 쓰는 bash·tail 종료 | 설치 후 자동 | `guard/` |

모든 스킬은 부르면 알아서 진행하고, 끝에 추천·제안을 고르게 한다(`references/auto-run.md`).

이름 규칙: 내 스킬은 모두 `dragon-shine-`로 시작한다.

## 2. 하루 흐름
1. **새 세션을 열면:** "dragon-shine-planning 켜줘"라고 말한다. AI가 환경 점검(`doctor.py`), 규칙 검사(`shine.py check`)를 하고 현황판(`shine.py board html`)을 띄운다.
2. **이어서 일할 때:** "어디까지 했어?" → 진행률, 지금 Phase, 남은 항목과 막힌 이유, 직접 볼 것을 짧게 듣는다.
3. **기능을 만들 때:** "○○ 만들어줘" → `dragon-shine-sdd-tdd`가 짧은 스펙을 쓰고 바로 만든다.
4. **자식 세션이 끝나면(자동):** 메인이 git으로 결과를 확인하고 세션 표(`shine.py session`)를, 대장이 현황판을 고친다.
5. **대화가 길어지면:** 기능 하나가 끝난 때에 `/compact 다음 할 일·결정·세션·커밋만 남겨`로 직접 압축한다(lean 1장).

## 3. 말로 부르는 법
| 이렇게 말하면 | 결과 |
|---|---|
| "다음 뭐 해?", "이어서 해" | 문서와 git 기록을 맞춰 보고 다음 항목을 진행 |
| "마일스톤 보여줘", "현황판 보여줘" | html 현황판(`.shine/board.html`) 또는 `shine.py show` 표 |
| "그거 됐어?", "#12 어디까지 했어?" | `shine.py board where 12`의 판정 줄, 여럿이면 `board audit` |
| "M2 계획 세워" | 대안 2~3개 비교 → 방향 확인 → `docs/milestones/M2-*.md` |
| "이건 나중에" | 로드맵 "나중에 할 일"에 이유와 함께 기록 |
| "분야별 세션으로 나눠", "메인이 지휘해" | 지휘 모드(`references/command-center.md`) |
| "스킬 만들어줘", "스킬 정리해줘" | 겹침 점검 → 확장·병합·새로 추가 판정을 먼저 보여 줌 |
| "토큰 아껴" | lean 규칙 적용 |
| "세션 정리", "세션 너무 많아" | `dragon-shine-session-tidy`가 겹치거나 끝난 것을 합치고 보관 |
| "패널 열어줘" | (선택 기능을 설치했을 때) AI가 `open_pane` 도구로 오른쪽 패널을 엶 |

## 4. 명령어 (`shine.py`)
`python <스킬 폴더>/scripts/shine.py <명령>`. 설치했으면 `<스킬 폴더>` = `~/.claude/skills/dragon-shine-planning`.

| 명령 | 용도 | 예 |
|---|---|---|
| `show [대상]` | 로드맵·마일스톤 보기 | `show`, `show M1` |
| `check` | 문서 형식 규칙 검사(위반 0이어야 함) | `check` |
| `now "일" --why "이유"` | 지금 하는 한 가지 | `now "041 Red" --why "045 반영됨"` |
| `log "변화"` | 최근 변화 한 줄 추가 | `log "인벤토리 목업 확정"` |
| `board show [대분류 또는 번호] [--owner 대장]` | 개발 현황판 보기 | `board show 화면` |
| `board add 대 중 "소" [--branch …] [--detail …] [--file 그림.png] [--feedback] [--order 병합\|요구\|마일스톤] [--draft 대기 --draft-path 시안]` | 할 일 넣기. `--feedback`은 중간 단계에서 나온 피드백, `--order`는 일 순서 묶음, `--draft`는 시안 칸(합격은 확정본 하나), `--piece`는 조각(다 끝나야 합쳐짐, 끝내기는 `set N --piece-done k`), `--match`는 실제 화면 대조 근거 | `board add 화면 상점 "묶음 상품 표시" --branch feature/shop` |
| `board set 번호[,번호] …` | 단계·막힘 고치기. 끝남은 `--approved "사용자 말"` 필요 | `board set 12 --blocked "그림 기다림"` |
| `board drop 번호 --reason "이유"` | 빼기(기록이 남음) | `board drop 14 --reason "사용자가 빼기로 함"` |
| `board sync` | 분기를 보고 단계를 저절로 올림(`crew.py pool submit` 끝에도 돎) | `board sync` |
| `board html` | 현황판을 html 한 장(`.shine/board.html`)으로 씀. 한 번 만들면 현황판이 바뀔 때마다 저절로 다시 씀 | `board html` |
| `board audit [--days N]` | 현황판과 모든 로컬 분기·통합 분기·결정 문서를 대조(읽기만): 커밋이 있는데 할 일, 근거 없는 합쳐짐, 답이 있는데 결정 기다림, 밀린 분기, 꼬리 없는 커밋, 시안 칸, 같은 일 두 번호 | `board audit` |
| `board where 번호` | 그 번호의 커밋이 있는 분기·통합 분기·main을 한 줄씩과 판정("그거 됐어?"에 답할 때) | `board where 12` |
| `board stage "이름" --step …` · `board start M2` · `board close [--carry]` | 중간 단계 옮기기, 마일스톤 열기·닫기(자세히: `references/board.md`) | `board start M2` |
| `session 이름 --title --state --summary` | 자식 세션 상태 | `session battle --state "working (050)"` |
| `init --project "이름"` | 새 프로젝트 뼈대 | `init --project "MyGame"` |

다른 스크립트: `doctor.py --root <프로젝트>`(환경 점검), `skill_audit.py --root <프로젝트> --propose "설명"`(스킬 겹침 후보), `approved.py --root <확정본 폴더> add·check·is·sweep`(확정본 관리), `merge.py --repo <워크트리> preview·run <분기…>`(병합 미리 보기·풀기), `scene_tree.py <씬>`(씬 계층 세기), `effect.py`(일하는 방식의 효과 재기).

세션 운영(`python <스킬 폴더>/scripts/crew.py <명령>`):
| 명령 | 용도 | 예 |
|---|---|---|
| `name-check 이름` | 이름 규칙 검사(영어 한 단어, 겹치면 `_기능`) | `name-check lead_growth` |
| `lock take/free/show --file F --who 세션` | 풀 없는 프로젝트용: 하나뿐인 에디터를 차례로 쓰기. 테스트 전에 잡고 끝나면 푼다(30분 넘으면 주인에게 물음) | `lock take --file <프로젝트>/Temp/editor.lock --who growth` |
| `worktree check 폴더` | 세션을 닫기 전 점검(커밋 안 한 변경, 앞선 커밋) | `worktree check .claude/worktrees/lead_growth` |
| `worktree rename 폴더 역할` | 브랜치 `claude/역할` + 폴더 이동(커밋 유지) | `worktree rename .claude/worktrees/ui-ux-design-1f0703 uiux` |
| `tidy --root <프로젝트>` | 워크트리 표(안 올린 변경·main에 없는 커밋·에디터 열림·판정)와 열린 에디터 수 | `tidy --root <프로젝트>` |
| `pool submit` | 합치기·자리·굽기·시험·비우기를 한 번에(풀을 쓸 때의 기본) | `pool submit --root <프로젝트> --who lead_ui --branch claude/batch-ui --bake` |
| `pool show·take·wait·test·keep·free·leave` | 자리 보기·직접 잡기·기다리기·시험·임대 늘리기·풀기·줄에서 빠지기. 순서와 임대 규칙은 `dragon-shine-editor-pool` 2장 | `pool test --root <프로젝트> --who growth --test-args "--mode editor --filter Bag"` |
| `pool setup·stats` | 설정보다 모자란 자리 만들기 · 단계별로 걸린 시간의 하루 합 | `pool setup --root <프로젝트>` |
| `pure-test` | 유니티 없는 순수 시험(설정 `batch.quickTest`)을 지금 커밋으로 돌리고 기록. 에디터·풀 자리를 쓰지 않고, 같은 내용의 `pool submit`은 통과한 것을 에디터에서 뺀다 | `pure-test --who lead_battle` |
| `heavy -- 명령` | 순수 시험이 아닌 무거운 명령(빌드·시뮬레이터 등)을 컴퓨터 전체에서 정한 개수(설정 `heavy.slots`)만, 낮은 우선순위와 정한 스레드 수(설정 `heavy.threads`)로 돌림. `pool submit`은 알아서 거치므로 감싸지 않는다 | `heavy -- dotnet build Tools/Sim` |

## 5. 지휘 구조 (메인 + 자식)
- 메인 1(지휘·병합 관문) + 분야 자식(예: 전투·성장·UI/UX·밸런스). 수는 프로젝트 규칙이 정한다. 일은 새 세션보다 기존 세션에 먼저 보낸다.
- 분야 대장을 두는 프로젝트(명단은 설정 `board.leads`가 가리키는 표)는 대장이 자식의 일을 묶어 시험하고 메인에 보고한다(`references/command-center.md` 6-5장). 합치기와 기본 브랜치 올리기는 메인이 한다. 시험 범위는 dragon-shine-unity-verify 5장.
- 세션 사이 메시지의 모양과 길이는 `dragon-shine-lean` 5장이 원본이다.
- 한 세션에서 권한이 거부된 작업을 다른 세션이 대신 하지 않는다. 사용자에게 넘긴다.
- 유니티 에디터는 세션마다 켜지 않고 `dragon-shine-editor-pool` 스킬대로 나눠 쓴다.
- 이름: 워크트리는 대장만 갖고 `lead_<분야>`로 짓는다(대장이 없는 프로젝트는 역할 영어 한 단어, 겹치면 `_기능`). 브랜치는 `claude/<이름>`. 대장 수와 분야는 프로젝트 설정(`board.leads`)이 정한다.
- 세션 갈아 끼우기(폴더 이름 바꾸기·재시작): 재개 메모 → `worktree check` → 보관 → `worktree rename` → 새 세션(`cwd`는 역슬래시 실제 경로). 새 세션 시작은 사용자가 채팅에서 말한 턴에서만 된다. 자세히는 `references/command-center.md` 6장.

## 6. 현황판 (html이 기본)
- **열기:** AI에게 "현황판 보여줘"라고 하거나 `shine.py board html`. `<프로젝트>/.shine/board.html` 한 장이 생기고, 현황판이 바뀔 때마다 저절로 다시 쓴다. 브라우저 창에 `file:///…/.shine/board.html`로 띄우고 다시 볼 땐 새로 고친다.
- **보는 법:** 순서 묶음(병합 → 요구 → 마일스톤) 안에서 대분류 → 중분류 → 소분류로 펼친다. 시안 칸은 노랑 대기·초록 합격·빨강 반려. 보기만 하는 화면이다(`references/board.md` 3장). 글로 볼 땐 `shine.py show`·`board show`.
- **읽는 파일:** 현황판 자료(`.shine/board.json`, git 제외)와 마일스톤 문서. 통합 분기의 설정·문서를 먼저 읽는다.

### 패널 (선택)
Claude Code 채팅 옆에 같은 내용을 띄우는 모드(`pane/`)다. 없어도 모든 기능이 동작한다. 설치는 `references/agents.md`.
- **열기:** 채팅 입력창(터미널이 아님)에 `/shine`. 또는 AI에게 "패널 열어줘".
- **보는 법:** 탭(M1~Mn·나중에 할 일)을 눌러 전환한다. 진행 중 마일스톤은 현황판이 나온다: 대분류를 누르면 중·소분류가 펼쳐지고, 항목을 누르면 설명·그림·열기가 나온다. 보기만 하는 화면이라 확인하거나 표시할 것은 없다. 끝난 마일스톤은 Phase 제목을 눌러 펼친다. 결정 기록과 지난 변화도 눌러서 펼친다.
- **읽는 파일:** 로드맵·마일스톤 문서(커밋됨) + 상태 파일·현황판(git 제외). 4초마다 다시 읽는다.

## 7. 문제 해결
| 증상 | 원인 | 해결 |
|---|---|---|
| 현황판(html)이 옛 내용 | 브라우저가 옛 장을 보여 줌, 또는 통합 분기가 안 받아짐 | 새로 고침. 그래도 다르면 `shine.py board sync` 뒤 `board html` |
| (패널) `/shine`이 PowerShell 오류를 냄 | 터미널에 입력함 | Claude 채팅 입력창에 입력 |
| (패널) 채팅창에서도 `/shine`이 "없는 명령" | 앱을 다시 시작하면 세션의 모드 폴더(`~/.claude/dev-mods/<세션 id>/`)가 바뀌어 패널 모드가 옛 폴더에 남음 | AI에게 "패널 모드 다시 불러와"라고 말한다. AI가 `plugin-authoring` 스킬을 불러 새 폴더에 원본 `pane/`을 연결하고(복사 금지), "모드를 켤까요?" 창이 뜨면 **Turn them on** |
| (패널) 맨 위 빨간 경고 | 상태 JSON 형식이 깨짐 | 메인 세션에 "상태 파일 고쳐"라고 말함 |
| `shine.py check` 위반 | 문서 형식(⬜/🟡/✅, `— 왜:`, `완료 조건:`)이 어긋남 | 위반 줄을 고친 뒤 다시 검사 |
| 사용자 글에 영어 경고 | 언어 지킴이가 잡음 | 다음 줄부터 한국어로. 기록은 `~/.claude/.language-guard/violations.log` |
| 새 세션 시작이 "다른 표기" 오류 | `cwd`에 슬래시 경로를 줌 | `D:\Proj\.claude\worktrees\growth`처럼 역슬래시 실제 경로 |
| 새 세션 시작이 막힘 | 다른 세션 메시지로 시작된 턴 | 사용자가 채팅에서 "시작해"라고 말한 턴에서 다시 시작 |
| 워크트리 옮기기 Permission denied | 그 폴더를 쓰는 프로세스(세션·에디터)가 있음 | 세션을 보관하고 에디터를 닫은 뒤 `crew.py worktree rename` |
| 스킬이 목록에 안 보임 | 링크(junction)가 없음 | `python tools/install.py` |

## 8. 스킬을 고칠 때
- 절차는 `references/flows.md` "스킬 자체를 고칠 때" 한 곳에 있다. 새 스킬 판정은 `references/skill-decisions.md`에 한 줄 남긴다.
