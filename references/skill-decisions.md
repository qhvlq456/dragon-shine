# 스킬 판정 기록
새 스킬 요청을 어떻게 처리했는지 한 줄씩 쌓는다(`skill-planning.md` 5장). 내 컴퓨터·프로젝트 이름은 적지 않는다.

| 날짜 | 요청 | 판정 | 근거 | 결과 |
|---|---|---|---|---|
| 2026-12-11 | 부르면 알아서 진행하고 추천·제안을 고르게 | **확장**: 모든 스킬에 공통 규칙 한 줄 | 새 스킬이면 따로 불러야 해서 쓸모없음 | `auto-run.md`, `skill_audit.py` 검사 |
| 2026-12-11 | 어느 유니티 프로젝트에서나 쓰고 공유 | **이동·일반화** | 게임 값이 본문에 박혀 있었음 | `skills/` 5개, `tools/install.py`, `docs/UNITY_PROFILE.md` |
| 2026-12-12 | 세션 목록에서 겹치거나 끝난 세션 정리를 스킬로 | **경계 나누기**: 규칙은 command-center 5-2에 두고 훑는 절차만 새 스킬 `dragon-shine-session-tidy` + `crew.py tidy` | 닫기 규칙은 이미 있었지만 "세션 정리"로 부를 진입점과 에디터 수 점검이 없었음 | `skills/dragon-shine-session-tidy/`, `crew.py tidy`, 테스트 2개 |
| 2026-12-12 | 메인 폴더도 비면 풀 자리로, 줄 서서 차례로 쓰고 다른 세션에 알리는 것을 스킬로 | **새로 추가**: `dragon-shine-editor-pool` + `crew.py pool`(main 자리·대기 줄·leave·패널 알림, 잠금은 `.git/editor-pool`) | 풀 규칙이 command-center와 각 브리핑에 흩어져 세션마다 다르게 써서 자리 가로채기·놀고 있는 자리가 생김 | 스킬 1개, 테스트 3개 |
