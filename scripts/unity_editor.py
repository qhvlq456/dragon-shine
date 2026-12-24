"""켜져 있는 유니티 에디터에 `unity` 명령으로 일을 시킨다: 빈 씬, 새로 고침·컴파일, 굽기, 시험."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import batch
import editor_stall
import pool_files
import pool_log
from gitcmd import clipped
from tell import say

COMPILE_WAIT_SECONDS = 900
SILENT_SECONDS = 90  # 컴파일을 기다리다 에디터가 이만큼 답하지 않으면 에디터가 살아 있는지 본다
EDITOR_OFF = "에디터 꺼짐"
LOCKFILE = Path("Temp") / "UnityLockfile"  # 에디터가 프로젝트를 여는 동안 있는 파일
COMPILE_POLL_SECONDS = 3
COMPILE_START_SECONDS = 5  # 새로 고침 뒤 컴파일이 시작될 틈
RESOLVE_START_SECONDS = 10  # 패키지 목록을 다시 읽을 때
TEST_TIMEOUT_SECONDS = 1800  # 시험 862번 중 가장 긴 것이 22분(2026-12-21)
TEST_STATUS_POLL_SECONDS = 15
BAKE_TIMEOUT_SECONDS = 900
SYNC_TESTS = True
BATCH_TESTS = Path(__file__).resolve().parent / "unity" / "BatchTests.cs"
BLANK_SCENE = ("UnityEditor.SceneManagement.EditorSceneManager.NewScene("
               "UnityEditor.SceneManagement.NewSceneSetup.EmptyScene); return 0;")
BLANK_MARK = "blank-scene-open"
BLANK_CHECK = ("var s = UnityEngine.SceneManagement.SceneManager.GetActiveScene(); "
               f"return s.path == \"\" && s.rootCount == 0 ? \"{BLANK_MARK}\" : \"other\";")
WATCH_POLL_SECONDS = 15  # 오래 걸리는 명령을 기다리는 동안 멈춤 지킴이를 부르는 틈
WATCHES: list = []  # 지금 일하는 동안 부를 멈춤 지킴이(watching으로 건다)
REFRESH = "UnityEditor.AssetDatabase.Refresh(); return 0;"
RESOLVE_AND_REFRESH = "UnityEditor.PackageManager.Client.Resolve(); UnityEditor.AssetDatabase.Refresh(); return 0;"


@contextlib.contextmanager
def watching(watch):
    """이 안에서 에디터를 기다리는 동안 watch()를 부른다. 이유를 돌려주면 editor_stall.Stalled로 멈춘다(2026-12-24)."""
    WATCHES.append(watch)
    try:
        yield
    finally:
        WATCHES.remove(watch)


def check_watch() -> None:
    for watch in list(WATCHES):
        reason = watch()
        if reason:
            log = getattr(watch, "log", None)
            raise editor_stall.Stalled(reason, editor_stall.tail(log) if log else "")


def ask(unity: str, tree: Path, *args: str, timeout: float) -> subprocess.CompletedProcess[str] | None:
    """그 폴더의 에디터에 명령을 보낸다. timeout초 안에 답이 없거나 부르지 못하면 None.
    멈춤 지킴이가 걸려 있으면 기다리는 동안 불러, 멈췄으면 명령을 끊고 editor_stall.Stalled."""
    command = [unity, "command", *args, "--project-path", str(tree)]
    if not WATCHES:
        try:
            return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except (subprocess.TimeoutExpired, OSError):
            return None
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    end = time.monotonic() + timeout
    try:
        while True:
            try:
                out, err = process.communicate(timeout=max(0.1, min(WATCH_POLL_SECONDS, end - time.monotonic())))
                return subprocess.CompletedProcess(command, process.returncode, out, err)
            except subprocess.TimeoutExpired:
                pass
            if time.monotonic() >= end:
                return None
            check_watch()
    finally:
        if process.poll() is None:  # 시간이 넘었거나 멈춤: 기다리던 명령을 끊는다
            process.kill()
            process.communicate()


def watched_run(command: list[str]) -> int:
    """출력을 그대로 보이며 명령을 돌리고, 기다리는 동안 멈춤 지킴이를 부른다. 멈췄으면 끊고 editor_stall.Stalled."""
    process = subprocess.Popen(command)
    try:
        while True:
            try:
                return process.wait(timeout=WATCH_POLL_SECONDS)
            except subprocess.TimeoutExpired:
                check_watch()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def answer(unity: str, tree: Path, *args: str) -> str:
    """상태를 묻고 나온 글. 답이 없으면 빈 글."""
    done = ask(unity, tree, *args, timeout=120)
    return done.stdout if done else ""


def is_blank_scene(unity: str, tree: Path, asking=None) -> bool:
    """지금 열린 씬이 빈 씬(저장 안 된 새 씬, 객체 0개)인가."""
    done = (asking or ask)(unity, tree, "script", "eval", BLANK_CHECK, "--timeout", "60", timeout=90)
    return done is not None and done.returncode == 0 and BLANK_MARK in done.stdout


def open_blank_scene(unity: str, tree: Path, asking=None) -> str | None:
    """켜져 있는 에디터에 빈 씬을 저장 없이 연다. 못 열면 이유.

    명령이 실패로 끝나도 씬은 열린 때가 있다(명령 쪽 텔레메트리 예외 등): 그때는 지금 씬을 물어 빈 씬이면 연 것으로 친다.
    아니면 한 번 더 열어 본다.
    """
    asking = asking or ask
    told = ""
    for _ in range(2):
        done = asking(unity, tree, "script", "eval", BLANK_SCENE, "--timeout", "120", timeout=150)
        if done is None:
            return "에디터가 빈 씬 열기에 답하지 않음(확인 창이 떠 있는지 메인에 알림)"
        if done.returncode == 0 or is_blank_scene(unity, tree, asking):
            return None
        told = (done.stderr or done.stdout).strip()[-200:]
    return f"에디터가 빈 씬을 열지 못함(두 번 시도): {told}"


def unity_project(tree: Path) -> bool:
    return (tree / "ProjectSettings" / "ProjectVersion.txt").is_file()


def editor_off(tree: Path) -> str:
    """유니티 프로젝트 폴더인데 에디터가 붙어 있지 않으면 이유(EDITOR_OFF로 시작). 붙어 있거나 유니티 프로젝트가 아니면 빈 글.
    2026-12-23: 에디터가 안 열린 자리를 '비어 있음'으로 보고 묶음을 세 번 보내 매번 15분 컴파일 시간 초과가 났다."""
    if unity_project(tree) and not (tree / LOCKFILE).exists():
        return f"{EDITOR_OFF}({LOCKFILE.as_posix()} 없음)"
    return ""


def pool_tree(tree: Path) -> bool:
    """풀 자리 폴더인가. 풀 자리는 에디터가 늘 켜져 있어야 한다(메인 자리는 꺼져 있어도 된다)."""
    return re.fullmatch(r"pool_[a-z]", tree.name) is not None


def blank_editor_scene(tree: Path) -> str | None:
    """브랜치를 바꾸기 전에 그 폴더의 에디터에 빈 씬을 연다. 못 열면 이유(그때는 브랜치를 바꾸지 않는다).
    열린 씬 파일이 밖에서 바뀌면 에디터가 확인 창을 띄워 멈추기 때문이다(2026-12-12 pool_a).
    2026-12-13: 에디터가 바빠 30초 안에 답하지 않으면 그냥 넘어가 브랜치를 바꿨고, main·pool_a가 확인 창에 멈췄다.
    그 폴더에 켜진 에디터가 없으면 넘어간다. 풀 자리는 넘어가지 않고 EDITOR_OFF로 시작하는 이유를 준다(2026-12-23).
    2026-12-13: 에디터 셋이 켜져 있으면 unity status가 30초 가까이 걸려 자리 잡기가 실패했다. 90초까지 기다린다.
    2026-12-15: 굽기가 도는 동안 92초 걸려 빈 자리 잡기가 세 번 실패했다. 180초까지 기다린다."""
    unity = shutil.which("unity")
    if not unity:
        return None
    opened = editor_open(unity, tree)
    if opened is None:
        return "unity status가 답하지 않음"
    if not opened and pool_tree(tree) and unity_project(tree):
        return f"{EDITOR_OFF}(unity status에 이 폴더의 에디터가 없음)"
    return open_blank_scene(unity, tree) if opened else None


def editor_open(unity: str, tree: Path) -> bool | None:
    """그 폴더의 에디터가 켜져 있는가. 답이 없으면 None."""
    try:
        listing = subprocess.run([unity, "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    here = os.path.normcase(os.path.normpath(str(tree)))
    return any(os.path.normcase(os.path.normpath(line.split("\t")[2])) == here
               for line in listing.splitlines() if line.count("\t") >= 3)


def editor_busy(tree: Path) -> str:
    """그 폴더의 에디터가 플레이·컴파일·시험 중이면 이유, 쉬고 있거나 꺼져 있으면 빈 글. 모르면 바쁜 것으로 본다."""
    unity = shutil.which("unity")
    if not unity:
        return ""
    opened = editor_open(unity, tree)
    if not opened:
        return "unity status가 답하지 않음" if opened is None else ""
    state = answer(unity, tree, "editor", "status", "--format", "json")
    play = re.search(r'"playMode"\s*:\s*"(\w+)"', state)
    if not play:
        return "에디터가 상태를 답하지 않음(확인 창이 떠 있는지 볼 것)"
    if play.group(1) != "stopped":
        return "에디터가 플레이 중"
    if re.search(r'"(compiling|domainReloadInProgress)"\s*:\s*true', state):
        return "에디터가 컴파일·가져오기 중"
    return "에디터가 시험 중" if test_running(answer(unity, tree, "test", "status")) else ""


def refresh_code(resolve: bool) -> str:
    """새로 고침 코드. resolve면 패키지 목록부터 다시 읽는다."""
    return RESOLVE_AND_REFRESH if resolve else REFRESH


def package_fingerprint(tree: Path) -> str:
    """manifest·lock과 임베디드 패키지(Packages/*/package.json) 내용으로 만든 지문."""
    digest = hashlib.sha256()
    packages = tree / "Packages"
    files = [packages / "manifest.json", packages / "packages-lock.json", *sorted(packages.glob("*/package.json"))]
    for file in files:
        if file.exists():
            digest.update(file.relative_to(tree).as_posix().encode("utf-8"))
            digest.update(file.read_bytes())
    return digest.hexdigest()


def packages_changed(tree: Path, stamp: Path) -> bool:
    """지난번 새로 고침 뒤 패키지 구성이 바뀌었는지 보고 지문을 갱신한다.
    2026-12-14: 새 임베디드 패키지가 든 브랜치를 꺼내면 Refresh만으로는 패키지가 등록되지 않아 CS0246이 났다."""
    now = package_fingerprint(tree)
    before = stamp.read_text(encoding="utf-8").strip() if stamp.exists() else ""
    if now == before:
        return False
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(now, encoding="utf-8")
    return True


def no_timer(step: str) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


def refresh_and_compile(unity: str, tree: Path, resolve: bool = False, timer=no_timer) -> str | None:
    """브랜치를 꺼낸 뒤 에디터가 새 파일을 읽고 컴파일을 끝낼 때까지 기다린다. 실패면 이유.
    2026-12-13: 새로 고침 없이 테스트를 보내 옛 코드로 돌아 1,508개 중 393개가 '실패'로 나왔다(메인 자리).
    2026-12-14: 코드를 --code 없이 넘겨 eval이 도움말만 찍고 새로 고침이 안 됐다."""
    off = editor_off(tree)
    if off:
        return f"에디터에 새로 고침을 보내지 않음: {off}"
    with timer("새로 고침"):
        if ask(unity, tree, "script", "eval", "--code", refresh_code(resolve), "--timeout", "600", timeout=660) is None:
            return "에디터가 새로 고침에 답하지 않음"
    with timer("컴파일"):
        time.sleep(RESOLVE_START_SECONDS if resolve else COMPILE_START_SECONDS)
        return wait_compiled(unity, tree)


def wait_compiled(unity: str, tree: Path) -> str | None:
    """컴파일이 끝날 때까지 기다린다. 실패면 이유.
    에디터가 답하는 동안은(컴파일 중이라도) 끝까지 기다리고, 답이 없을 때 에디터가 꺼졌으면 바로 멈춘다.
    2026-12-23: 에디터가 없는 자리에서 15분을 다 기다린 뒤에야 실패했다."""
    deadline = time.monotonic() + COMPILE_WAIT_SECONDS
    heard = time.monotonic()
    while time.monotonic() < deadline:
        check_watch()
        out = answer(unity, tree, "console", "status")
        if '"compiling"' in out:
            heard = time.monotonic()
            if '"compilationFailed":true' in out and '"compiling":false' in out:
                return "컴파일 실패(console get --level error로 오류 확인)"
            if '"compiling":false' in out:
                return None
        else:
            gone = editor_off(tree)
            if not gone and time.monotonic() - heard >= SILENT_SECONDS:
                opened = editor_open(unity, tree)
                if opened is False:
                    gone = "unity status에 이 폴더의 에디터가 없음(에디터 프로세스 없음)"
                heard = time.monotonic()  # 살아 있거나 모르면 한 번 더 기다린다
            if gone:
                return f"에디터가 답하지 않아 컴파일을 기다리지 않음: {gone}"
        time.sleep(COMPILE_POLL_SECONDS)
    return f"{COMPILE_WAIT_SECONDS // 60}분 안에 컴파일이 끝나지 않음"


def test_running(out: str) -> bool:
    state = re.search(r"^status:\s*(\S+)", out, re.MULTILINE)
    return bool(state) and state.group(1).lower() in ("running", "pending", "starting", "queued")


def parse_test_status(out: str) -> dict | None:
    """`unity command test status` 출력에서 끝난 실행의 요약. 아직 돌면 None."""
    if test_running(out):
        return None
    summary = re.search(r"^summary:\s*(\{.*\})\s*$", out, re.MULTILINE)
    if not summary:
        return None
    try:
        return json.loads(summary.group(1))
    except ValueError:
        return None


def wait_test_status(unity: str, tree: Path) -> int:
    """비동기 테스트가 끝날 때까지 받아 통과·실패 수와 실패 이름만 출력한다."""
    deadline = time.monotonic() + TEST_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(TEST_STATUS_POLL_SECONDS)
        check_watch()
        out = answer(unity, tree, "test", "status")
        summary = parse_test_status(out)
        if summary is None:  # 아직 돌거나, 플레이 모드에 들어가느라 에디터가 잠깐 답하지 않는다
            continue
        failed = summary.get("failed", 0)
        say(f"[테스트] 전체 {summary.get('total', 0)} · 통과 {summary.get('passed', 0)} · 실패 {failed} · 건너뜀 {summary.get('skipped', 0)}")
        for name in re.findall(r'"fullName":"([^"]+)","status":"Failed"', out):
            say(f"  실패: {name}")
        if not summary.get("total", 0):  # 2026-12-24: 거름에 맞는 시험이 없어 0개가 돌았는데 통과로 끝났다
            say("[실패] 돈 시험이 0개 — --filter 이름을 확인(여럿은 쉼표로)")
            return 1
        return 1 if failed else 0
    say(f"[실패] {TEST_TIMEOUT_SECONDS // 60}분 안에 테스트가 끝나지 않음(unity command test status로 확인)")
    return 1


class UnityEditor:
    """켜진 에디터 하나에 묶음 일을 시킨다."""

    def __init__(self, unity: str, root: Path, slot: str) -> None:
        self.unity, self.root = unity, root
        self.lock, self.tree = pool_files.pool_paths(root, slot)
        self.timer = pool_log.Timer(root, slot, pool_files.BATCH_WHO)
        self.result = pool_files.folder(root, f"{slot}.tests.tsv")

    def log_tail(self) -> str:
        return " ⏎ ".join(editor_stall.tail(editor_stall.log_path(self.root), 15).splitlines())[-1500:]

    def call(self, *args: str, timeout: float) -> subprocess.CompletedProcess[str]:
        done = ask(self.unity, self.tree, *args, "--timeout", str(int(timeout)), timeout=timeout + 60)
        return done or subprocess.CompletedProcess(args, 1, "", "에디터가 답하지 않음")

    def prepare(self) -> str | None:
        resolve = packages_changed(self.tree, self.lock.with_suffix(".packages"))
        problem = refresh_and_compile(self.unity, self.tree, resolve, self.timer)
        if problem and "컴파일 실패" not in problem:
            raise RuntimeError(problem)  # 에디터 문제는 분기 탓이 아니다
        if problem:
            return problem + "\n" + self.call("console", "get", "--level", "error", "--tail", "20", timeout=60).stdout[-3000:]
        self.blank()
        return None

    def blank(self) -> None:
        stuck = open_blank_scene(self.unity, self.tree)
        if stuck:
            raise RuntimeError(stuck)

    def bake(self, codes: list[str]) -> str | None:
        with self.timer("굽기"):
            for code in codes:
                done = self.call("script", "eval", "--code", code, timeout=BAKE_TIMEOUT_SECONDS)
                if done.returncode != 0:
                    return f"굽기 실패({code}): {clipped(done.stderr or done.stdout)}"
            problem = wait_compiled(self.unity, self.tree)
            if not problem:
                self.blank()
            return problem

    def run_tests(self, groups: list[str] | None, skip: dict[str, int] | None = None) -> list[batch.TestRow] | None:
        self.result.unlink(missing_ok=True)
        skipped = self.result.with_suffix(".skip.txt")  # 명령 한 줄에 넣기에는 길다
        skipped.write_text("\n".join(skip or {}), encoding="utf-8")
        args = json.dumps([str(self.result), "\n".join(groups or []), SYNC_TESTS, str(skipped)])
        done = self.call("script", "run", "--file", str(BATCH_TESTS), "--entry", "BatchTests.Run", "--args", args, timeout=TEST_TIMEOUT_SECONDS)
        deadline = time.monotonic() + (TEST_TIMEOUT_SECONDS if done.returncode == 0 and not SYNC_TESTS else 5)
        while not self.result.exists() and time.monotonic() < deadline:
            time.sleep(COMPILE_POLL_SECONDS)
        if not self.result.exists():
            say(f"[실패] 시험이 돌지 않음: {clipped(done.stderr or done.stdout, 500)}")
            return None
        return parse_rows(self.result.read_text(encoding="utf-8"), self.log_tail)

    def run_playmode(self, name: str) -> list[batch.TestRow] | None:
        started = self.call("test", "run", "--mode", "playmode", "--filter", name, "--async-tests", "true", timeout=120)
        if started.returncode != 0:
            return None
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = wait_test_status(self.unity, self.tree)
        text = buffer.getvalue()
        if code == 0 and not re.search(r"통과 [1-9]", text):
            return None
        failed = re.findall(r"^  실패: (.+)$", text, re.MULTILINE)
        return [batch.TestRow(n, "Failed", 0, text.strip()[:500]) for n in failed] or ([batch.TestRow(name, "Passed", 0)] if code == 0 else None)


def parse_rows(text: str, log_tail=None) -> list[batch.TestRow]:
    """결과 표를 줄로. 실패인데 문구가 비면 log_tail()(에디터 로그 끝)을 붙인다(2026-12-24: 문구 없이 떨어져 원인을 못 봄)."""
    rows = []
    for line in text.splitlines():
        cells = line.split("\t")
        if not line.startswith("#") and len(cells) >= 3:
            message = " ".join(cells[3:5]).strip()
            if not message and cells[0] == "Failed" and log_tail:
                message = f"(실패 문구 없음) 에디터 로그 끝: {log_tail()}"
            rows.append(batch.TestRow(cells[2], cells[0], float(cells[1]), message))
    return rows
