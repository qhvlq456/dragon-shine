---
name: dragon-shine-unity-verify
description: 컴파일과 유니티 테스트를 돌리고 증거를 남긴다. 세션이 맡은 분야만 돌리기, 마일스톤 끝 전체 검사. "테스트 돌려", "검증해", "전체 검사", "시험을 분야별로 나눠", 완료 보고 직전.
---

# Unity 검증 (실행 증거)

> **알아서 진행:** 부르면 묻지 말고 추천안으로 끝까지 한다. 끝에 추천·제안을 고르게 한다. 돈·삭제·게임 방향처럼 되돌리기 어려운 것만 먼저 묻는다(dragon-shine-planning의 `references/auto-run.md`).
> **프로젝트 값:** 경로·예산·시나리오·아트 규격은 프로젝트의 `docs/UNITY_PROFILE.md`(설정 `unityProfile`로 변경)와 규칙 문서(`CLAUDE.md`·`AGENTS.md`)가 이 스킬보다 우선한다. 없으면 아래 기본값으로 진행하고, 코드에서 알아낸 값으로 프로필을 만들어 둔다.

## 0. 도구 고르기 (위에서부터 되는 것)
1. 에디터가 열려 있고 `unity` CLI가 있다 → 1장. 2. CLI가 없고 유니티 MCP가 있다 → 같은 순서를 MCP 도구로. 3. 에디터를 열 수 없다(CI 등) → 2장.
- 유니티 버전은 `ProjectSettings/ProjectVersion.txt`, 프로젝트 루트는 `Assets`와 `ProjectSettings`가 있는 폴더다.
- 테스트가 하나도 없는 프로젝트면 컴파일 오류 0만 확인하고 "테스트 없음"이라고 적는다(통과라고 쓰지 않는다).

## 1. 에디터가 열려 있을 때 (권장) — Unity CLI + Pipeline
```bash
unity status --until-ready --project-path <프로젝트>
unity command editor set_auto_tick --enabled true --caller plugin --skill dragon-shine-unity-verify   # 창이 비활성이어도 컴파일 진행
unity command console status --caller plugin --skill dragon-shine-unity-verify                       # 커서 저장
unity command script recompile --caller plugin --skill dragon-shine-unity-verify
unity command script recompile_status --caller plugin --skill dragon-shine-unity-verify              # completed/up_to_date 될 때까지
unity command test run --mode editor --caller plugin --skill dragon-shine-unity-verify               # 필요 시 --filter Fixture.Test
unity command console get --caller plugin --skill dragon-shine-unity-verify -- --since <커서> --level error
```
- 종료 코드 2 = 인자 오류(고쳐서 재시도), 6 = 실행 실패 또는 에디터 연결 안 됨.
- `STATUS_PIPELINE_LOAD_PENDING`이면 사용자에게 유니티 창을 한 번 클릭해 달라고 한다.
- 무엇을 어디까지 돌릴지는 5장.
- **기다리기:** `tail -f /dev/null`·`sleep infinity` 금지(bash·tail·콘솔 창 호스트가 쌓임, 훅이 막음). `unity status --until-ready`나 `timeout 초 unity …` 상태 조회를 쓰고, 몇 초 쉬기는 `python -c "import time; time.sleep(5)"`.
- **자주 틀리는 명령(2026-12-15 하루에 다 겪음):**
  - 에디터가 열려 있으면 `unity test`(배치)는 "이미 열려 있음"으로 끝난다(종료 6). 열린 에디터에는 `unity command test run ... --project-path <경로>`를 쓴다.
  - `--filter`는 테스트 이름과 정확히 같아야 한다. 묶음은 `Namespace.Fixture`처럼 쓴다. `A|B` 정규식은 "No tests matched"(종료 2)로 끝난다.
  - 메뉴 실행 명령(`editor.menu`)은 없다. `unity command script eval --code 'return UnityEditor.EditorApplication.ExecuteMenuItem("메뉴 경로").ToString();'`를 쓴다.
  - 여는 명령은 `unity open <경로> --until-ready --timeout <초>`다(`--wait-until-ready`는 없다).
  - 결과 표는 텍스트다. 수는 `awk '$2=="Passed"'`·`awk '$2=="Failed"'`로 센다.
- **끝나면 정리:** 안 쓰는 bash·tail·콘솔 창 호스트를 남기지 않는다. `python <dragon-shine-planning 폴더>/guard/process_guard.py clean`(훅이 자동으로도 함).

## 1-1. 워크트리로 나눠 일할 때
배치 모드는 매번 유니티를 새로 띄워 느리다(큰 프로젝트는 10분 이상). 각 세션이 **자기 워크트리로 에디터를 한 번 열어 두고**(`unity open --project-path <워크트리>` 또는 Unity Hub) 1장 방법을 쓴다.

## 2. 배치 모드 (CI 또는 에디터를 열 수 없을 때만)
같은 프로젝트를 연 에디터가 있으면 잠금 때문에 실패한다.
```powershell
& "<유니티 실행 파일>" -batchmode -nographics -projectPath <프로젝트> -runTests -testPlatform EditMode `
  -testResults <프로젝트>\Logs\TestResults\editmode.xml -logFile <프로젝트>\Logs\TestResults\editmode.log
# 종료 코드: 0 = 전부 통과, 2 = 실패한 테스트 있음, 그 외 = 실행 오류(log 확인)
```
- 실행 파일: `unity editors list`. 기본 위치는 Windows `C:\Program Files\Unity\Hub\Editor\<버전>\Editor\Unity.exe`, Mac `/Applications/Unity/Hub/Editor/<버전>/Unity.app/Contents/MacOS/Unity`.
- `-quit`를 함께 쓰지 않는다(테스트가 끝나기 전에 꺼진다). PlayMode는 `-testPlatform PlayMode`.

## 3. 결과 읽기
- XML의 `<test-run total="" passed="" failed="">` 값을 그대로 보고한다.
- 실패하면 `<message>`와 `<stack-trace>`로 원인부터 고친다. 테스트를 약하게 바꿔 통과시키지 않는다.

## 4. 증거 형식
```
EditMode 42/42 통과 — Logs/TestResults/editmode.xml (2026-12-08 21:10)
```

## 5. 어디까지 돌리나 (시험 범위의 원본)
프로젝트에 시험 분야 문서가 있으면(프로필 "시험 분야" 칸) 그 표를 따른다. 다른 스킬은 이 장을 가리키기만 한다.

| 때 | 누가 | 범위 |
|---|---|---|
| 작업 중 | 그 세션 | 순수 C# 시험 + 바꾼 기능의 EditMode. PlayMode는 씬·화면 흐름을 고칠 때 그 시험만 |
| 맡은 일을 마칠 때 | 그 세션, 분야 대장이 있으면 대장이 묶어서 한 번 | 바꾼 기능의 EditMode + **자기 분야 + 공통** PlayMode. 다른 분야 코드를 고쳤으면 그 분야도 |
| 여러 분기를 합친 뒤 | 메인 | 합친 커밋 그대로 EditMode·PlayMode 전체 한 번. 통과해야 올린다 |
| 마일스톤 마지막 | 메인 | **전체 검사**: 컴파일 → 순수·서버 → EditMode → PlayMode 모든 분야, 보고서 하나 |

- 분야가 아직 나뉘지 않은 프로젝트(PlayMode가 한 파일에 섞임)나 혼자 일하는 프로젝트는 맡은 일을 마칠 때 전체를 한 번 돌린다.
- 합친 뒤 떨어진 시험은 그 분야를 맡은 세션이 고친다.
- 실패가 있거나 안 돌린 분야가 있으면 "통과"라고 적지 않는다. 안 돌린 것을 이름으로 적는다.

### 5-1. PlayMode를 분야로 나누는 법
1. **분야마다 클래스(파일) 하나.** 전투 / 연출 / UI / 저장·보상 / 공통. 클래스 이름으로 골라 돌릴 수 있다. 공통은 켜짐·오류 0 같은 2~3개만 둔다.
2. 분야는 "무엇이 틀렸을 때 떨어져야 하나"로 고른다. 둘에 걸치면 시험을 둘로 나눈다.
3. UI 시험은 게임 진행을 멈추고 본다. 진행이 있어야 하는 것만 예외(이유 한 줄).
4. 시험하는 동안 화면에 분야와 지금 보는 것을 띄운다. 보는 사람이 무슨 시험인지 안다. 게임 코드·빌드에는 넣지 않는다.
5. 캐릭터·스킬·적은 데이터 표를 읽어 모두 돈다. 새 게임 상태로만 시작하면 첫 캐릭터만 시험된다. 하나가 실패해도 끝까지 돌고 이름과 함께 모아 알린다.
6. 실제 시간 안의 프레임 수를 요구하지 않는다(PC가 바쁘면 흔들린다). 조건이 될 때까지 기다리고 상한만 둔다.
7. 나눌 때 시험 수를 앞뒤로 세어 빠진 것이 없는지 확인하고, 검사 줄과 기대값은 그대로 옮긴다.
