---
name: dragon-shine-game-qa
description: 유니티 게임을 직접 플레이해 버그·성능·밸런스를 찾고 고친다. "QA 해줘", "게임 테스트", "버그 찾아줘", "출시 전 점검".
---

# Game QA

> **알아서 진행:** 부르면 묻지 말고 추천안으로 끝까지 한다. 끝에 추천·제안을 고르게 한다. 돈·삭제·게임 방향처럼 되돌리기 어려운 것만 먼저 묻는다(dragon-shine-planning의 `references/auto-run.md`).
> **프로젝트 값:** 경로·예산·시나리오·아트 규격은 프로젝트의 `docs/UNITY_PROFILE.md`(설정 `unityProfile`로 변경)와 규칙 문서(`CLAUDE.md`·`AGENTS.md`)가 이 스킬보다 우선한다. 없으면 아래 기본값으로 진행하고, 코드에서 알아낸 값으로 프로필을 만들어 둔다.

테스트 → 버그 발견 → 수정 → 재검증 → 보고서를 **Unity 에디터와 실제 기기**로 한다. 도구는 `dragon-shine-unity-verify` 0장 순서(Unity CLI → MCP → 배치)로 고른다.

## 0. 모드 (말하지 않으면 quick)
| 모드 | 언제 | 범위 |
|---|---|---|
| `quick` | 기능 하나 끝났을 때 | 1·2·3단계 + 해당 기능 시나리오 |
| `full` | 마일스톤·출시 전 | 1~8단계 전부 |
| `report-only` | 수정 없이 현황만 | 1~7단계, 9단계 생략 |

## 1. 사전 점검
```bash
unity status --until-ready --project-path <프로젝트>
unity command editor set_auto_tick --enabled true
unity command console status          # 커서 저장, compilationFailed=false, consoleErrors=0 이어야 진행
```
사용자의 실제 세이브로 테스트하지 않는다(따로 복사하거나 새 세이브).

## 2. 자동 테스트 (기준선)
`dragon-shine-unity-verify`로 EditMode 전체 + PlayMode 스모크. 실패가 있으면 QA 전에 먼저 보고.

## 3. 플레이 시나리오
1. 대상 씬을 열고 `unity command editor.playmode start`.
2. 필요하면 시간 가속: `unity command script eval "UnityEngine.Time.timeScale = 10f; return 0;"`(고정 틱 게임만 결과가 같다).
3. 프로필의 "QA 시나리오"를 따라가며 상태를 `script eval`로 읽는다. 프로필이 없으면 기본: 첫 실행 → 핵심 루프 한 바퀴 → 실패·패배 → 저장 후 재시작 → 메뉴·설정 왕복.
4. 핵심 순간마다 캡처: `unity command capture game_view --output-path QA/<날짜>/<장면>.png`
5. 매 단계 뒤 `unity command console get -- --since <커서> --level warning`으로 예외·경고 수집.
6. 종료: `unity command editor.playmode stop`.

## 4. 엣지 케이스 (게임에 있는 것만)
- [ ] **앱 수명**: 일시정지·복귀(OnApplicationPause), 강제 종료 뒤 재시작, 씬 전환 중 입력
- [ ] **세이브**: 진행 도중 종료, 손상된 파일, 구버전 세이브
- [ ] **시간**: 기기 시계를 앞·뒤로 돌림, 오프라인 보상 상한, 자정·시간대 넘김
- [ ] **숫자**: 매우 큰 값·0·음수, 오버플로·NaN, 표시 자릿수
- [ ] **네트워크**: 끊김·느림·재접속, 중복 요청
- [ ] **광고·결제**: 광고 없음(No Fill), 광고 중 앱 전환, 결제 취소·실패, 중복 지급
- [ ] **입력**: 연타, 여러 버튼 동시, 연출 중 터치, 뒤로 가기
- [ ] **화면**: 지원 화면비 양 끝, 노치·세이프 에어리어, 글자 깨짐(□), 터치 크기
- [ ] **그래픽**: 정렬 오류, 필터 번짐, 이펙트 위치 어긋남, 블룸 누수
- [ ] 프로필의 "게임 전용 점검"

## 5. 성능
- 대표 구간 30초의 GC(`System.GC.CollectionCount(0)` 전후), 드로우콜(`UnityEditor.UnityStats.batches`), 프레임 시간을 프로필 예산과 비교. 예산이 없으면 목표 fps의 프레임 시간과 "반복 경로 GC 0"을 기준으로 한다.
- 수치를 보고하기 전에 측정이 유효한지 확인한다: 에디터인지 기기인지 적기(예산 판정은 기기 개발 빌드), 3번 재기, 그 일이 실제로 돌았는지 확인, 병목(CPU·GPU·GC) 한 줄.

## 6. 밸런스
프로필에 목표 수치가 있을 때만 시뮬레이션 테스트(고정 시드)로 확인한다. 벗어나면 숫자와 변경안을 보고하고 직접 고치지 않는다.

## 7. 실제 기기 (full, 빌드가 될 때)
- Android: 개발 빌드 설치 → `adb logcat -s Unity`. iOS: Xcode 콘솔. PC·콘솔: 플레이어 로그.
- 10분 방치 후 발열·메모리, 백그라운드 30분 뒤 복귀.

## 8. 건강 점수
100점에서 감점: 치명(크래시·진행 불가·재화 손실) −25, 높음(루프 깨짐·세이브) −10, 중간(연출·예산 초과) −5, 낮음(표시·문구) −2.

## 9. 수정 루프 (report-only가 아닐 때)
버그 하나씩: `dragon-shine-sdd-tdd` 공통 "버그" 절차로 재현 먼저 → 최소 수정 → 테스트 통과 → 시나리오 재실행. 증거 없는 수정 금지. 범위 밖 버그는 기록만.

## 10. 보고서
`docs/qa/YYYY-MM-DD-<topic>.md`. 캡처는 `QA/YYYY-MM-DD/`(Assets 밖, git 제외. 보고서에 필요한 것만 `docs/qa/img/`).
```markdown
# QA 보고서 — <대상> (<모드>)
- 날짜 / 커밋 / 유니티 버전
- 건강 점수: 82 / 100
## 버그
| ID | 심각도 | 재현 단계 | 기대 / 실제 | 증거(캡처·로그) | 상태(수정됨·회귀테스트 이름 / 보류) |
## 성능·밸런스 측정값
## 체크리스트 결과 (4장)
```
