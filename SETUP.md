# dragon-shine-planning 환경 가이드

이 스킬은 **파이썬 스크립트**(`scripts/shine.py`, `scripts/doctor.py`)로 계획을 보여 주고 규칙을 검사한다. 쓰기 전에 아래를 차례로 확인한다. 막히면 해당 장의 "고치는 법"을 따른다.

## 0. 한 번에 점검
| OS | 명령 |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File <이 폴더>\scripts\Test-ShineEnvironment.ps1 -Project <프로젝트 경로>` |
| macOS·Linux·Git Bash | `sh /path/to/dragon-shine/scripts/check-environment.sh <프로젝트 경로>` |
| 파이썬이 이미 있으면 | `python <스킬>/scripts/doctor.py --root <프로젝트 경로>` |

결과가 `실패 0`이면 준비 끝이다. `[실패]`·`[경고]` 줄 아래 `→`에 고치는 방법이 나온다.

## 1. 필수 프로그램
| 프로그램 | 최소 버전 | 왜 필요한가 | 설치 |
|---|---|---|---|
| Python | 3.9 | `shine.py`·`doctor.py` 실행(표준 라이브러리만 사용, pip 설치 없음) | Windows `winget install Python.Python.3.12`(또는 python.org, 설치 화면에서 **Add python.exe to PATH** 체크) · macOS `brew install python` · Ubuntu `sudo apt install python3` |
| Git | 2.x | 상태를 git 기록과 대조, 커밋 | Windows `winget install Git.Git` · macOS `xcode-select --install` · Ubuntu `sudo apt install git` |

설치 후에는 **새 터미널**을 연다(PATH 반영).
확인: `python --version`(Windows는 `py -3 --version`도 됨), `git --version`.

### 자주 막히는 곳
- Windows에서 `python`을 치면 Microsoft Store가 열림 → 설정 > 앱 > 고급 앱 설정 > **앱 실행 별칭**에서 `python.exe`, `python3.exe`를 끈다. 또는 `py -3`을 쓴다.
- 여러 버전이 있을 때 → `py -0`으로 목록을 보고 `py -3.12 …`처럼 버전을 지정한다.

## 2. 한글·이모지 출력
`shine.py`는 스스로 UTF-8로 출력한다. 다른 파이썬 도구까지 깨지지 않게 하려면 환경 변수를 켠다.
- Windows(한 번만): `setx PYTHONUTF8 1` → 새 터미널.
- macOS·Linux: `~/.zshrc`나 `~/.bashrc`에 `export PYTHONUTF8=1`.
증상: `UnicodeEncodeError: 'cp949'` 같은 오류, 이모지가 `?`로 나옴.

## 3. 선택 프로그램 (없어도 shine.py는 동작)
사용자에게 보이는 기본 화면은 html 현황판(`shine.py board html`, 브라우저만 있으면 됨)이다. 아래는 **선택 기능인 패널**을 쓸 때만 필요하다.

| 프로그램 | 쓰는 곳 |
|---|---|
| Claude Code(`claude`) | 채팅 옆 패널(`pane/`) 올리기·검사(`claude plugin validate`) |
| Node.js(`node`, `npx`) | 패널 타입 검사 `npx -p typescript tsc -p <설치된 모드 폴더> --noEmit` |

## 4. 설치하기 (Windows·Mac·Linux 같음)
```
python <이 폴더>/tools/install.py
```
- 모든 스킬이 `~/.claude/skills`에 **링크**로 걸려 모든 프로젝트에서 쓸 수 있다. 원본을 고치거나 `git pull`하면 바로 반영된다. 관리자 권한이 필요 없다.
- 한 프로젝트에만: `--project <경로>`(Codex·Cursor처럼 프로젝트 스킬 폴더를 읽는 AI도 이 방법). 확인 `--status`, 빼기 `--remove`.
- 계획 문서까지 쓰려면 프로젝트에서 `python <이 폴더>/scripts/shine.py init --project "이름"`. 설정·로드맵·M1, 유니티면 `docs/UNITY_PROFILE.md`도 만든다. `.gitignore`에 `/.shine/`을 추가한다.

## 5. 다른 PC에서 받기
```
git clone https://github.com/qhvlq456/dragon-shine.git dragon-shine
```
그다음 0장 점검 → 4장 연결.

## 6. 문제 해결 순서
1. `doctor.py` 결과의 `[실패]` 줄부터 위에서 아래로 고친다.
2. `shine.py check`가 실패하면 출력된 `파일:줄`을 열어 고친다(이유 없는 항목, 잘못된 표기 등).
3. 현황판(html)이 옛 내용이면 브라우저를 새로 고치고, 그래도 다르면 `shine.py board sync` 뒤 `shine.py board html`.
4. (선택 기능) 패널이 안 뜨면: `/shine` 입력 → 그래도 없으면 Claude Code 기록에서 `dragon-shine-planning-pane` 오류 줄을 찾는다.

## 7. 언어 지킴이 (Claude Code, 권장)
규칙 문서에 "한국어로만"이라고 적어도, 도구 호출 사이의 짧은 진행 안내가 영어로 샐 수 있다(2026-12-09, 한 세션에서 영어 문장 181개 측정). 글 대신 훅으로 막는다.
```powershell
python <이 폴더>\guard\install.py --lang ko      # 넣기(여러 번 실행해도 같음, 다른 훅은 유지)
python <이 폴더>\guard\install.py --status       # 확인
python <이 폴더>\guard\install.py --remove       # 빼기
```
- 요청할 때마다(UserPromptSubmit) 언어 규칙을 맥락에 넣는다.
- 도구를 쓸 때마다(PostToolUse) 방금 보인 글에 영어 문장이 있으면 바로 경고해 다음 글부터 고치게 한다.
- 턴이 끝날 때(Stop) 영어 문장이 남아 있으면 한 번 막고 해당 언어로 다시 보고하게 한다.
- 위반은 `~/.claude/.language-guard/violations.log`에 쌓인다. 잠시 끄기: 환경변수 `LANGUAGE_GUARD_OFF=1`. 지난 기록 점검: `python guard/language_guard.py scan --transcript <세션.jsonl>`.

## 8. 프로세스 지킴이 (Claude Code, 윈도우 권장)
끝나지 않는 대기 명령(`tail -f /dev/null`) 하나 때문에 bash·tail이 하루에 750개 넘게 쌓였다(2026-12-11). 글 대신 훅으로 막는다.
```powershell
python <이 폴더>\guard\install_process_guard.py            # 넣기
python <이 폴더>\guard\install_process_guard.py --status   # 확인
python <이 폴더>\guard\install_process_guard.py --remove   # 빼기
python <이 폴더>\guard\process_guard.py clean              # 안 쓰는 bash·tail 지금 종료(--dry-run은 세기만)
```
- 명령·부르는 셸 스크립트·새로 쓰는 셸 스크립트에 `tail -f /dev/null`이나 `sleep infinity`가 있으면 실행 전에 막는다(PreToolUse).
- 턴이 끝날 때(Stop, 10분에 한 번) 안 쓰는 `tail -f /dev/null`(10분 넘음)과 부모 없는 Claude bash(2시간 넘고 자식 없음)를 종료한다. 살아 있는 세션이 부모인 bash와 다른 프로그램은 건드리지 않는다.
- 콘솔 창 호스트(conhost)는 주인인 bash·tail이 끝나면 함께 사라진다. 직접 죽이면 붙어 있는 다른 프로그램까지 꺼질 수 있어 훅이 자동으로 종료하지 않는다.
- 잠시 끄기: 환경변수 `PROCESS_GUARD_OFF=1`.
- CPU가 높을 때 남기는 기록(`process_guard.py cpu`)에 프로젝트가 쓰는 프로그램 수를 더 세려면 프로젝트 설정 `guard.counted`에 적는다(`references/make-it-yours.md`).

## 9. 긴 결과 지킴이 (Claude Code, 권장)
1만 글자 넘는 명령 결과가 하루 107번 나왔고, 그 뒤 모든 요청이 그 글을 다시 읽어 토큰이 샜다(2026-12-21). 결과가 3천 자를 넘으면 다음부터 `| tail`·`grep`으로 줄이라고 한 줄로 알린다(막지는 않는다).
- 넣기: `~/.claude/settings.json`의 `hooks.PostToolUse`에 아래 한 덩어리를 더한다(다른 훅은 그대로 둔다).
```json
{ "matcher": "Bash|PowerShell", "hooks": [ { "type": "command", "command": "python \"<이 폴더>/guard/long_result_guard.py\"" } ] }
```
- 확인: `python <이 폴더>/scripts/doctor.py`가 "긴 결과 지킴이 훅 설치됨"을 보인다. 빼기: 그 덩어리를 지운다.
- 잠시 끄기: 환경변수 `LONG_RESULT_GUARD_OFF=1`. 한도(3천 자)는 `guard/long_result_guard.py`의 `LIMIT`.
