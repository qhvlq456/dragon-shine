# 토큰 사실 요약 (공식 문서, 조사 2026-12-10)
| 사실 | 출처 |
|---|---|
| 캐시는 접두사(시스템·도구 → CLAUDE.md·메모리 → 대화)가 같아야 적중 | code.claude.com/docs/en/prompt-caching.md |
| 메인 대화 TTL 1시간(구독 한도 안), 서브에이전트·압축 요청은 5분 | 같은 문서 "Which TTL each request gets" |
| 캐시 깨짐: 모델 전환, fast mode, opusplan 토글, MCP 연결·해제, 이미지 누적, 업그레이드 | 같은 문서 |
| 안 깨짐: CLAUDE.md 수정(재로드 전 미반영), 파일 편집, 권한 모드, 스킬 호출, /rewind | 같은 문서 "Actions that keep the cache" |
| 긴 세션은 매 요청마다 전체 대화를 다시 읽음 → 무관한 작업 사이 /clear(무료) | code.claude.com/docs/en/costs.md |
| /compact는 요약 요청 자체가 큼. 캐시 따뜻할 때(끊김 지점) 수동 압축이 쌈, 오래 쉰 뒤가 가장 비쌈 | costs.md |
| CLAUDE.md·메모리·스킬 설명·MCP 도구 이름은 매 요청에 붙음. 절차는 스킬로, CLAUDE.md ≤200줄 | context-window.md, costs.md |
| MCP 도구 정의는 지연 로딩. CLI(gh 등)는 목록 비용 없음 | mcp.md |
| 서브에이전트도 같은 한도에 합산, 자기 컨텍스트로 시작. 긴 출력·독립 조사에만 이득 | sub-agents.md |
| 서브에이전트 모델: 정의의 model, CLAUDE_CODE_SUBAGENT_MODEL / effort 필드 | sub-agents.md, model-config.md |
| 이 세대 모델은 thinking 끌 수 없음 → 노력 수준(/effort)으로 조절 | model-config.md |
| 자동 압축 창: /autocompact, autoCompactWindow(최소 100k) | model-config.md |
| 유휴 세션도 샘: /loop, 다른 세션 메시지(새 턴), recap·유휴 압축 | costs.md "Background token usage" |
| 같은 머신·같은 폴더 병렬 세션끼리만 캐시 공유 | prompt-caching.md "Cache scope" |
| 측정: /usage(캐시 줄·기여도·추천), /context | costs.md |

## 규칙 근거와 표 (SKILL.md에서 옮김)
- 캐시: 앞부분이 같아야 적중, 읽기 ≈0.1배. 메인 대화 TTL 1시간(구독), 서브에이전트 5분. CLAUDE.md 수정은 다음 `/clear`·`/compact`까지 반영 안 됨.
- 새 세션은 히스토리를 잊어 다시 읽는 비용이 든다(재시작 ≈ 수천 토큰). 그래서 압축이 먼저이고, 열쇠는 짧고 최신인 상태 파일이다. 작업 중 자동 압축보다 끊김 지점 수동 압축이 싸고 정확하다.

### 모델·노력 수준
| 일 | 모델 / 노력 |
|---|---|
| 메인 지휘, 설계 결정 | 지금 모델, medium |
| 읽기 전용 조사·검색 서브에이전트 | `model: sonnet`(가벼우면 haiku), 답 길이 상한을 프롬프트에 적음 |
| 단순 반복 수정 | low |
- 서브에이전트 결과 원문이 메인 컨텍스트로 들어오므로 프롬프트에 "한국어 N줄 이내, 출처 경로만"을 넣는다.

### 항상 실리는 것 줄이기
- CLAUDE.md(헌법)·메모리·스킬 설명은 모든 세션의 모든 요청에 붙는다. 세션 5개면 5배다.
- 헌법에는 규칙만, 절차는 스킬로(공식 권장 CLAUDE.md 200줄 이하). 안 쓰는 MCP 서버는 끈다. 스킬 설명은 한두 줄, 스킬 본문은 짧게 하고 세부는 references로.
- 측정: `/context`(항목별 점유), `/usage`(캐시 적중·기여도·추천). 줄이기 전에 먼저 잰다.

### 한도에 닿았을 때
1. 각 세션은 마지막 상태를 상태 파일·HANDOFF에 남기고 멈춘다(긴 보고 금지).
2. 메인은 풀린 뒤 할 순서를 자식에게 미리 한 번에 보내 둔다(메시지는 대기열에서 기다림).
3. 풀리면 자식은 그 순서대로 진행한다. 메인을 거쳐 다시 확인받지 않는다.
