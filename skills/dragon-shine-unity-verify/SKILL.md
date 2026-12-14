---
name: dragon-shine-unity-verify
description: 컴파일과 유니티 테스트를 돌리고 증거를 남긴다. "테스트 돌려", "검증해", 완료 보고 직전.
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
- 작업 중에는 바꾼 기능의 EditMode만, 전체(EditMode+PlayMode)는 일을 모두 묶어 올리기 직전 한 번(dragon-shine-sdd-tdd "확인 예산").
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
