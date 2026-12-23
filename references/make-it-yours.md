# 다른 프로젝트에서 쓰기 (나만의 스킬로)

이 스킬은 프로젝트 이름·문서 경로를 코드에 박지 않는다. 프로젝트마다 다른 것은 설정 파일 하나에만 있다.

## 1. 옮기기
0. 환경 점검: `SETUP.md` 0장.
1. 복사하지 말고 링크로 연결한다: `python tools/install.py`(SETUP.md 4장). 원본을 고치면 모든 프로젝트에 반영된다.
2. `python <스킬>/scripts/shine.py init --project "게임 이름"` → `shine.config.json`, 로드맵, M1 문서 뼈대가 생긴다. 이미 있는 파일은 건드리지 않는다.
3. `.gitignore`에 상태 파일 폴더(`/.shine/`)를 추가한다.
4. `doctor.py --root <프로젝트>`와 `shine.py check`가 통과하는지 본다.

## 2. 설정(`shine.config.json` — 루트, `docs/`, `Docs/` 중 한 곳)
| 키 | 뜻 | 기본값 |
|---|---|---|
| `project` | 현황판·보기 맨 위 이름 | My Game |
| `roadmap` | 로드맵 문서 | docs/ROADMAP.md |
| `milestonesDir` | 마일스톤 문서 폴더 | docs/milestones |
| `status` | 지금 할 일·변화·세션(git 제외) | .shine/status.json |
| `board` | 개발 현황판: 대장 표 문서(`leads`), 중간 단계 표 제목(`stages`), 대장 없는 대분류(`extraAreas`). `board.md` 5장 | (없음 — 아무 대분류나 받음) |
| `handoff` | 세션 인계 문서 | HANDOFF.md |
| `rules` | 프로젝트 규칙 문서(있으면 먼저 읽음) | (없음) |
| `implementSkill` | 구현을 맡기는 스킬 | dragon-shine-sdd-tdd |
| `ownSkills` | 내 스킬 이름 패턴 | dragon-shine-* |
| `editors` | 에디터 풀 자리 수 `{"pool": 개수}`. `crew.py pool`을 쓰면 꼭 적는다(통합 분기의 값을 읽음). 임대 시간은 `leaseMinutes`(20)·`leaseAfterTestMinutes`(5)로, `pool keep`으로 늘릴 수 있는 상한은 `leaseMaxMinutes`(20, 넘기면 `--reason`)로 바꾼다. 설정에서 뺀 자리와 에디터가 꺼진 자리는 새 묶음을 받지 않는다. `minFreeMemoryGb`(1 이상 정수): 묶음이 이미 도는 동안 남은 메모리가 이보다 적으면 둘째 묶음을 같이 시작하지 않는다(안 적으면 같이 돌리지 않음). `restartAboveGB`(12, 0이면 끔): 묶음이 끝난 뒤 그 자리 에디터의 메모리가 이보다 크면 자리를 풀기 전에 닫았다 다시 켠다 | 없음 |
| `batch` | `pool submit` 설정. `integrate`(통합 분기, 꼭 적음), `quickTest`(올리기 전에 통과할 유니티 없는 시험 명령), `quickCompile`(그보다 먼저 돌릴 에디터 없는 컴파일 명령 목록. 예: csproj를 만들고 `dotnet build`. 실패하면 오류 줄만 보이고 줄에 세우지 않음 — 유니티에서만 컴파일되는 파일의 오류를 순수 시험은 못 잡는다)와 `quickPaths`(그 시험이 보는 폴더), `quickResults`(그 시험이 쓰는 trx 결과 파일, 적으면 통과한 것을 에디터에서 뺌), `bake`(굽기 C# 코드 목록), `beforeTests`(시험 직전에 돌릴 C# 코드 목록), `generated`(구운 파일 무늬, 부딪히면 다시 구움), `generatedIgnore`(커밋하지 않을 생성물), `testedPaths`(이 폴더 내용이 같으면 이미 통과한 시험을 생략), `playmodeAll`(PlayMode 전체를 가리키는 시험 이름. 적으면 화면·코드가 바뀐 묶음은 이름을 안 올려도 이것을 돈다)과 `playmodePaths`(이 폴더가 바뀌었을 때만 `playmodeAll`을 돎, 기본 `["Assets"]`), `areaMode`(`"changed"`면 풀 하나로 빨리: 바뀐 파일이 닿은 분야와 공통만 돎. 없거나 `"all"`이면 늘 전체)와 `areas`(분야 표: `{"분야 이름": {"paths": ["폴더/", "파일 무늬"], "playmode": ["PlayMode 시험 이름"], "editmode": ["EditMode 이름 필터"]}}`. 바뀐 파일(통합 분기와의 차이)이 모두 어느 분야에 속하면 그 분야들의 합과 `playmodeCommon`만 PlayMode로 돌고, 고른 분야가 모두 `editmode` 칸을 가지면 EditMode도 그것과 `editmodeCommon`·분기 필터만(칸이 없는 분야가 끼면 EditMode 전체). 한 파일이라도 어느 분야에도 안 속하면 전체이고 그 파일을 결과에 적음. 분야만 돈 통과는 전체 통과 기록으로 남기지 않는다. 굽는 묶음에서는 `generated` 파일을 보지 않는다), `playmodeCommon`·`editmodeCommon`(분야만 돌 때 늘 같이 도는 시험), `fullWho`(늘 전체로 돌 통합 검증 이름, 기본 `["main"]`. 통합 분기 자체를 올린 묶음도 전체) | 없음 |
| `guard` | 위험 명령 지킴이 훅(`scripts/danger_guard.py`, 프로젝트 `.claude/settings.json` PreToolUse Bash·PowerShell). `branchFiles`(이 git 경로 무늬에 이름이 적힌 분기는 원격에서 못 지움), `neverTouch`(읽기 말고 어떤 명령에도 못 쓰는 폴더), `bigFolderFiles`(이만큼 파일이 든 폴더는 `rm -r` 못 함, 기본 1000). 강제 push·`branch -D`·`worktree remove --force`·저장소 밖 지우기·전체 통과 기록 없는 기본 분기 push는 설정 없이도 막음. `counted`는 프로세스 지킴이(`guard/process_guard.py`)가 CPU 높을 때 수를 세어 남길 프로그램: `{"이름": {"names": ["실행 파일 이름"], "command": "명령줄에 든 글자"}}`(유니티·dotnet·python 등 공용은 이미 셈) | 없음 |
| `tidy` | `crew.py tidy` 끝의 [정리 신호] 한도. `decisions`(결정 문서 경로)와 `decisionsMaxLines`(그 문서의 줄 수 한도), `reports`(날짜 보고 폴더)와 `reportsMax`(날짜 이름 보고 개수 한도). 짝이 다 있는 줄만 견준다. 워크트리 한도는 따로 적지 않고 본체 1 + 대장 수 + 통합 분기 + `editors.pool`로 센다 | 없음(그 줄을 안 보임) |
| `approved` | 확정본 도구 설정. `gameCheck`(확정본을 바꾼 뒤 돌릴 게임 대조 명령, 프로젝트 뿌리에서 셸로 실행 — 실패하면 "남의 push가 막힘" 경고, 없으면 순서 안내만) | `{"gameCheck": "python tools/check_confirmed.py"}` |
| `drift` | `pool show`가 통합 분기에서 밀렸다고 경고할 한도 `{"maxDays": 하루 수, "maxCommits": 커밋 수}` | 1일·30커밋 |
| `heavy` | 동시에 돌 무거운 시험 수와 하나가 쓸 스레드 수 `{"slots": 개수, "threads": 개수}`. `crew.py heavy`를 쓰면 꼭 적는다 | 없음 |
| `unityProfile` | 유니티 프로젝트만의 값(예산·아트·QA 시나리오). 유니티 프로젝트면 `init`이 만든다 | docs/UNITY_PROFILE.md |

## 3. 문서 형식(현황판·스크립트가 읽는 최소 약속)
- 로드맵 표 한 줄: `| M1 | ▶ 진행 중 | 주제 | \`docs/milestones/M1-x.md\` |`
- 로드맵 `## 나중에 할 일` 아래 `- 항목`
- 마일스톤: `- **한 줄 개념**: …`, `## Phase k — 제목`, `완료 조건: …`, `- ⬜ 항목 — 왜: 이유`
- 대장 표·중간 단계 표(현황판을 쓸 때): `board.md` 4·5장
그 밖의 문장은 자유롭게 써도 된다.

## 4. 바꾸지 말 것
상태 표기 세 개(⬜/🟡/✅), `— 왜:` 구분자, `완료 조건:` 머리. 현황판·스크립트·검사(선택 기능인 패널도)가 이것으로 읽는다. 바꾸는 법은 `flows.md` "스킬 자체를 고칠 때".
