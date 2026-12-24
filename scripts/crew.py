"""세션 운영 도구(지휘 모드). 표준 라이브러리만 사용.

name-check 이름          워크트리 이름 규칙(영어 한 단어, 겹치면 _기능), claude/로 시작하면 분기 이름 규칙
lock take|free|show      에디터 하나를 여러 세션이 차례로 쓰기
worktree check 폴더      세션을 닫기 전 점검(커밋 안 한 변경, 앞선 커밋)
worktree rename 폴더 역할 브랜치 이름 바꾸기 + 폴더 옮기기(커밋 유지)
pure-test                유니티 없는 순수 시험(quickTest, dotnet)을 지금 커밋으로 돌리고 기록한다. 같은 커밋의 pool submit·pool test --rest는 통과한 것을 에디터에서 뺀다
pool submit              시험은 이걸로: 분기를 올려 두면 다른 분기와 한 묶음으로 합쳐 에디터 한 번으로 시험하고 결과를 준다(batch.py)
pool take|free|show|leave 자리 직접 잡기(캡처·플레이 확인·측정만). 없으면 대기 줄, 잡고 풀 때 패널 기록. 임대가 끝나면 남이 거둘 수 있다(lease.py)
pool test                잡은 자리에서 시험하고 저절로 푼다(--keep이면 안 풂, --failed-of 이름이면 마지막 묶음에서 실패한 것만)
pool keep                도구 밖에서 오래 쓸 때 임대를 늘리고 이유를 남김(상한 editors.leaseMaxMinutes를 넘으면 --reason)
pool run                 올린 submit이 끊겨 줄에 남은 묶음을 이어받아 줄이 빌 때까지 돌림
pool setup               설정(editors.pool)보다 모자란 자리의 워크트리만 만들고 에디터 켜는 명령을 안내
heavy -- 명령            무거운 시험을 컴퓨터 전체에서 설정(heavy.slots)만큼만, 스레드·우선순위를 눌러 돌림(heavy.py)
pool stats               단계별로 걸린 시간의 하루 합(pool_log.py)
tidy --root 저장소       모든 워크트리 표: 브랜치·안 올린 변경·main에 없는 커밋·유니티 에디터 열림 → 정리 판정, 끝에 [정리 신호](설정 한도와 견줌)

이 파일은 명령줄 입구다. 일은 worktree(이름·워크트리) · tidy(정리) · pool_take·pool_test·pool_submit·pool_show(풀 명령) ·
pure_test(유니티 없는 시험) · lock_file(잠금)이 하고, 자리 하나는 pool_slots, 에디터 부르기는 unity_editor가 맡는다.
자세한 흐름: references/command-center.md 6장.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy  # noqa: E402
import lock_file  # noqa: E402
import pool_files  # noqa: E402
import pool_log  # noqa: E402
import pool_show  # noqa: E402
import pool_submit  # noqa: E402
import pool_take  # noqa: E402
import pool_test  # noqa: E402
import pure_test  # noqa: E402
import settings  # noqa: E402
import tidy  # noqa: E402
import worktree  # noqa: E402
from tell import say  # noqa: E402


def failed_again(root: Path, args: argparse.Namespace) -> int:
    """마지막 묶음에서 실패한 시험만 자리 임대 안에서 다시 돈다(2026-12-24: 고치는 동안 자리를 붙들고 전체를 다시 돌렸다)."""
    if args.rest or args.test_args:
        say("[실패] --failed-of는 --test-args·--rest와 같이 쓰지 않음")
        return 2
    runs = pool_test.failed_args(root, args.failed_of)
    if not runs:
        say(f"[실패] {args.failed_of}의 마지막 묶음 결과에 다시 돌 실패가 없음")
        return 1
    codes = []
    for i, test_args in enumerate(runs):
        say(f"[다시] {test_args}")
        codes.append(pool_test.run_pool_test(root, args.who, args.slots, test_args, args.branch, args.keep or i < len(runs) - 1))
    return max(codes)


def cmd_pool(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if getattr(args, "wait_minutes", 0) is None:
        args.wait_minutes = 240 if args.action in ("submit", "run") else 60
    if args.action == "show":
        return pool_show.show_pool(root, args)
    if args.action == "setup":
        return pool_show.setup_pool(root)
    if args.action == "stats":
        say(pool_log.stats(root, args.day or f"{datetime.now():%Y-%m-%d}"))
        return 0
    if args.action == "run":
        return pool_submit.run_queue(root, args)
    if not args.who:
        say("[실패] --who(세션 이름)가 필요합니다")
        return 2
    if args.action == "leave":
        pool_files.leave_queue(root, args.who)
        say(f"[대기 줄] {args.who} 빠짐")
        return 0
    if args.action == "test":
        if args.rest and args.test_args:
            say("[실패] --rest는 전체 EditMode용이라 --test-args와 같이 쓰지 않음")
            return 2
        if args.failed_of:
            return failed_again(root, args)
        code = pool_test.run_pool_test(root, args.who, args.slots, args.test_args or "", args.branch, args.keep, args.rest)
        if code and args.keep:
            say("[경고] 실패한 채로 자리를 붙듦 — 고치는 동안은 pool free, 고친 뒤 pool test --failed-of로 실패한 것만")
        return code
    if args.action == "keep":
        return pool_take.keep_mine(root, args.who, args.slots, args.minutes, args.why, args.reason)
    if args.action == "submit":
        return pool_submit.cmd_submit(root, args)
    if args.action == "wait":
        return pool_take.wait_for_slot(args)
    if args.action == "free":
        return pool_take.free_mine(root, args.who, args.slots)
    return pool_take.take_pool(root, args)[0]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="dragon-shine 세션 운영 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    name = sub.add_parser("name-check")
    name.add_argument("name")
    name.set_defaults(func=worktree.cmd_name_check)

    lock = sub.add_parser("lock")
    lock.add_argument("action", choices=["take", "free", "show"])
    lock.add_argument("--file", required=True)
    lock.add_argument("--who")
    lock.add_argument("--stale-min", type=float, default=lock_file.STALE_MINUTES)
    lock.set_defaults(func=lock_file.cmd_lock)

    tree = sub.add_parser("worktree")
    tree.add_argument("action", choices=["check", "rename"])
    tree.add_argument("folder")
    tree.add_argument("role", nargs="?")
    tree.add_argument("--base", default="origin/main")
    tree.add_argument("--prefix", default=worktree.DEFAULT_PREFIX)
    tree.set_defaults(func=worktree.cmd_worktree)

    pool = sub.add_parser("pool")
    pool.add_argument("action", choices=["submit", "setup", "stats", "take", "free", "show", "leave", "test", "keep", "wait", "run"])
    pool.add_argument("--wait-minutes", type=float, help="wait·submit·run: 이 시간 안에 안 되면 끝냄(기본 wait 60분, submit·run 240분)")
    pool.add_argument("--poll-seconds", type=float, default=30, help="wait: 다시 볼 간격(사람·AI 턴이 아니라 이 스크립트가 봄)")
    pool.add_argument("--test-args", help='test에서 unity test에 넘길 인자, 예: "--mode editor --filter UiFinish,ShopRules"(쉼표로 여러 개, 새로 고침은 한 번)')
    pool.add_argument("--failed-of", help="test: 그 이름의 마지막 묶음 결과에서 실패한 시험만 다시 돈다(EditMode·PlayMode 따로)")
    pool.add_argument("--stalled-ok", action="store_true", help="submit: 에디터 멈춤으로 끝난 커밋을 그대로 다시 올림(같이 돈 남의 탓일 때만)")
    pool.add_argument("--keep", action="store_true", help="test: 끝나도 자리를 풀지 않음(생성물을 옮기거나 이어서 시험할 때)")
    pool.add_argument("--rest", action="store_true", help="test: 유니티 없는 시험(quickTest)을 먼저 돌리고, 통과한 것을 뺀 나머지 EditMode만 에디터에서 돌림. 실패했거나 목록이 없으면 전부")
    pool.add_argument("--minutes", type=int, help="keep: 지금부터 몇 분 더 쓸지")
    pool.add_argument("--why", help="keep: 무엇을 하는지(pool show에 보임)")
    pool.add_argument("--reason", help="keep: 상한(editors.leaseMaxMinutes, 기본 20분)을 넘겨 잡는 이유. 없으면 상한을 넘는 임대를 막음")
    pool.add_argument("--root", required=True)
    pool.add_argument("--slots", help="앞에서부터 잡음(기본 설정 editors.pool만큼). 저장소 폴더(main)는 현황판 원본이라 기본에서 뺌(2026-12-13), 메인 세션만 --slots main으로 씀")
    pool.add_argument("--who")
    pool.add_argument("--first", action="store_true", help="대기 줄 맨 앞에 선다(사용자 확인 같은 급한 일, 메인 세션만)")
    pool.add_argument("--filter", default="", help="submit: 내 분기가 책임지는 시험 이름(쉼표로 여러 개). 실패가 누구 것인지 가리는 데 쓴다. 전체 EditMode는 늘 돈다")
    pool.add_argument("--playmode", default="", help="submit: 같이 돌릴 PlayMode 시험 이름(쉼표로 여러 개)")
    pool.add_argument("--bake", action="store_true", help="submit: 씬·프리팹을 다시 구워야 하는 변경")
    pool.add_argument("--no-wait", action="store_true", help="submit: 올려만 두고 끝냄(결과는 같은 명령을 다시 부르면 받음)")
    pool.add_argument("--day", help="stats: 날짜(기본 오늘)")
    pool.add_argument("--branch", help="submit·take·test: 분기(submit은 기본 현재 분기). 그 자리 워크트리에 꺼낼 브랜치·커밋(커밋된 것만 테스트됨)")
    pool.set_defaults(func=cmd_pool)

    heavy_run = sub.add_parser("heavy", usage="crew.py heavy [--who 이름] [--root 저장소] -- <명령>")
    heavy_run.add_argument("--root", help="개수를 읽을 프로젝트(기본 지금 폴더의 저장소). 설정이 없는 저장소에서 부를 때 준다")
    heavy_run.add_argument("--who", help="줄에 보일 이름(기본 현재 분기)")
    heavy_run.set_defaults(func=heavy.cmd_heavy)

    pure = sub.add_parser("pure-test", help="유니티 없는 순수 시험을 지금 커밋으로 돌리고 기록(에디터 자리 안 씀)")
    pure.add_argument("--root", help="기록을 둘 저장소(기본 지금 폴더의 저장소 본체)")
    pure.add_argument("--who", help="무거운 시험 줄에 보일 이름(기본 현재 분기)")
    pure.set_defaults(func=pure_test.cmd_pure_test)

    clean = sub.add_parser("tidy")
    clean.add_argument("--root", required=True)
    clean.add_argument("--base", default="origin/main")
    clean.add_argument("--editor", action="append", help="열린 에디터 경로(테스트용, 주면 프로세스를 읽지 않음)")
    clean.add_argument("--ref", help="정리 신호의 설정·문서를 읽을 커밋(기본 통합 분기, 없으면 HEAD)")
    clean.set_defaults(func=tidy.cmd_tidy)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    command: list[str] = []
    if argv[:1] == ["heavy"] and "--" in argv:  # -- 뒤는 남의 명령이라 해석하지 않고 그대로 둔다
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1:]
    args = build_parser().parse_args(argv)
    args.run = command
    if args.command == "worktree" and args.action == "rename" and not args.role:
        say("[실패] rename에는 역할 이름이 필요합니다")
        return 2
    try:
        return args.func(args)
    except settings.SettingError as problem:
        say(f"[실패] {problem}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
