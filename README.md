# dragon-shine — 유니티 클라이언트 개발자를 위한 AI 스킬 모음

부르면 **알아서 끝까지 진행하고, 다음 방향은 추천·제안 중에 고르게** 하는 스킬 모음. Claude Code가 기본이고 Codex·Cursor·Gemini에서도 같은 문서와 스크립트를 쓴다.

## 설치 (Windows·Mac·Linux)
필요한 것: Git, Python 3. 유니티 스킬은 Unity CLI가 있으면 더 빠르지만 없어도 된다.
```
git clone https://github.com/qhvlq456/dragon-shine.git dragon-shine
python dragon-shine/tools/install.py
```
새 세션부터 모든 프로젝트에서 보인다. 업데이트는 `git pull`, 빼기는 `python dragon-shine/tools/install.py --remove`.

## 스킬
"다음 뭐 해?"(계획), "만들어줘"(개발), "테스트 돌려"(검증), "리뷰해줘", "QA 해줘"처럼 말로 부른다. 전체 스킬 표와 부르는 말은 [USAGE.md](USAGE.md) 1장.

## 내 프로젝트에 맞추기 (선택)
스킬에는 특정 게임의 값을 적지 않는다. 프로젝트에서 아래를 한 번 실행하면 `docs/UNITY_PROFILE.md`(성능 예산·아트 규격·QA 시나리오)와 계획 문서 뼈대가 생긴다. 비워 두면 기본값으로 동작한다.
```
python dragon-shine/scripts/shine.py init --project "게임 이름"
```

## 더 보기
- 환경과 문제 해결 [SETUP.md](SETUP.md) · AI별 사용법 [agents.md](references/agents.md) · 설정 [make-it-yours.md](references/make-it-yours.md)
- 진행 상황은 html 현황판(`shine.py board html`)으로 본다. `pane/`은 선택 기능인 Claude Code 패널, `guard/`는 언어·프로세스·긴 결과 지킴이 훅(선택 설치)

## 고칠 때
- `python -m unittest discover -s tests`가 통과해야 한다. 새 스킬은 [skill-planning.md](references/skill-planning.md)를 따른다.
- 문서 형식(⬜/🟡/✅, `— 왜:`, `완료 조건:`)을 바꾸면 `scripts/shine.py`를 고치고, 선택 기능인 패널(`pane/hooks/register.tsx`)도 같은 형식을 읽으므로 함께 고친다.
- 출처: 자체 제작. 방식은 pstack(MIT)·gstack·msw-planning을 참고했고 원문은 복사하지 않았다.
- 라이선스: [MIT](LICENSE)
