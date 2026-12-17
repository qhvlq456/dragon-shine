# 토큰 사실 요약 (공식 문서, 조사 2026-12-10)
| 사실 | 출처 |
|---|---|
| 캐시는 접두사(시스템·도구 → CLAUDE.md·메모리 → 대화)가 같아야 적중, 읽기 ≈0.1배 | code.claude.com/docs/en/prompt-caching.md |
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

새 세션은 히스토리를 잊어 다시 읽는 비용이 든다(재시작 ≈ 수천 토큰). 그래서 압축이 먼저이고, 열쇠는 짧고 최신인 상태 파일이다. 모델·노력 표와 한도에 닿았을 때의 순서는 `lean/SKILL.md` 3·6장.

## 실제로 잰 값 (2026-12-17, 하루)
| 잰 것 | 값 |
|---|---|
| 새 세션 첫 요청 | 7.6만~8.8만 |
| 오래된 지휘 세션의 압축 직후 | 약 18만 |
| 다른 오래된 세션의 압축 직후 | 12만~14만 |
| 요청 하나의 평균 크기 | 거의 모든 세션이 약 20만 |
| 가장 많이 쓴 두 세션의 몫 | 42%(요청 1,585번·1,895번) |
