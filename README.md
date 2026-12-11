# dragon-shine — 유니티 클라이언트 개발자를 위한 AI 스킬 모음

부르면 **알아서 끝까지 진행하고, 다음 방향은 추천·제안 중에 고르게** 하는 스킬 7개. Claude Code가 기본이고 Codex·Cursor·Gemini에서도 같은 문서와 스크립트를 쓴다.

## 설치 (Windows·Mac·Linux)
필요한 것: Git, Python 3. 유니티 스킬은 Unity CLI가 있으면 더 빠르지만 없어도 된다.
```
git clone https://github.com/qhvlq456/dragon-shine.git dragon-shine
python dragon-shine/tools/install.py
```
새 세션부터 모든 프로젝트에서 보인다. 업데이트는 `git pull`, 빼기는 `python dragon-shine/tools/install.py --remove`.

## 스킬
| 스킬 | 이렇게 말하면 | 하는 일 |
|---|---|---|
| `dragon-shine-planning` | "다음 뭐 해?", "계획 세워" | 마일스톤·할 일·이유를 문서로 관리하고 패널로 보여 줌 |
| `dragon-shine-sdd-tdd` | "만들어줘", "고쳐줘" | 로직은 테스트로, 연출·UI는 화면 캡처로 개발 |
| `dragon-shine-unity-verify` | "테스트 돌려" | 컴파일·테스트 실행과 증거 |
| `dragon-shine-unity-code-review` | "리뷰해줘" | GC·수명 주기·비동기·직렬화를 새 눈으로 검사 |
| `dragon-shine-game-qa` | "QA 해줘" | 직접 플레이하며 버그·성능 점검 |
| `dragon-shine-hd2d-asset-pipeline` | 도트·이펙트 작업 | 2D 도트 그림과 이펙트 규격 |
| `dragon-shine-lean` | "토큰 아껴줘" | 토큰 절약 |

## 내 프로젝트에 맞추기 (선택)
스킬에는 특정 게임의 값을 적지 않는다. 프로젝트에서 아래를 한 번 실행하면 `docs/UNITY_PROFILE.md`(성능 예산·아트 규격·QA 시나리오)와 계획 문서 뼈대가 생긴다. 비워 두면 기본값으로 동작한다.
```
python dragon-shine/scripts/shine.py init --project "게임 이름"
```

## 더 보기
- 전체 사용법 [USAGE.md](USAGE.md) · 환경과 문제 해결 [SETUP.md](SETUP.md) · AI별 사용법 [agents.md](references/agents.md) · 설정 [make-it-yours.md](references/make-it-yours.md)
- `pane/` Claude Code 패널, `guard/` 사용자 언어 지킴이 훅(선택 설치)

## 고칠 때
- `python -m unittest discover -s tests`가 통과해야 한다. 새 스킬은 [skill-planning.md](references/skill-planning.md)를 따른다.
- 문서 형식(⬜/🟡/✅, `— 왜:`, `완료 조건:`)을 바꾸면 `scripts/shine.py`와 `pane/hooks/register.tsx`를 함께 고친다.
- 출처: 자체 제작. 방식은 pstack(MIT)·gstack·msw-planning을 참고했고 원문은 복사하지 않았다.
- 라이선스: [MIT](LICENSE)
