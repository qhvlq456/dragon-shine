"""개발 현황판(shine.py board) 명령. 진행 중인 마일스톤의 할 일은 이 자료 하나가 원본이다.

나눈 곳: 자료·문서 읽기 board_data.py, git으로 단계 올리기 board_git.py, 점검·찾기 board_audit.py,
글 보기 board_view.py, html board_html.py. 쓰는 법: references/board.md
"""

from __future__ import annotations

import argparse
from pathlib import Path

import board_audit
import board_html
import board_view
from board_data import (DONE, DRAFT_PASS, DRAFTS, FEEDBACK_HERE, NO_DRAFT, ORDERS, PIECE, STAGE_STEPS, STEPS, TODO, BoardError,
                        Edit, Project, check_area, check_title, draft_of, editing, feedback_stage, find_item, now, read,
                        require)
from board_git import sync, watch_branch
from shine_files import BOARD_FILE, shared_root, write_json

EXPORT_HEAD_MARK = "<!-- board close가 쓴 부분 -->"


def read_detail(args: argparse.Namespace) -> str:
    parts = [args.detail.strip()] if args.detail else []
    if args.detail_file:
        path = Path(args.detail_file)
        if not path.is_file():
            raise BoardError(f"--detail-file 없음: {args.detail_file}")
        parts.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)


def apply_draft(item: dict, args: argparse.Namespace) -> None:
    """시안 칸. 합격은 확정본 경로가 꼭 하나다(탈락안·옛것은 dragon-shine-approved-assets로 치운다)."""
    if args.draft is None and args.draft_path is None:
        return
    old = draft_of(item)
    state = args.draft or old["state"]
    paths = [p.strip() for p in args.draft_path if p.strip()] if args.draft_path is not None else old["paths"]
    if state == NO_DRAFT:
        paths = []
    if state == DRAFT_PASS and len(paths) != 1:
        raise BoardError(f"시안 합격은 확정본 경로 하나: --draft-path <확정본>(지금 {len(paths)}개). "
                         "탈락안·옛것은 dragon-shine-approved-assets(approved add·sweep)로 치움")
    item["draft"] = {"state": state, "paths": paths}


def apply_pieces(item: dict, args: argparse.Namespace) -> None:
    """조각(완료 조건)을 detail 끝에 체크 줄로 더하고(--piece), k번째를 끝냄으로(--piece-done k)."""
    detail = item.get("detail", "")
    for text in args.piece or []:
        detail = (detail.rstrip() + "\n" if detail.strip() else "") + f"- [ ] {text.strip()}"
    for number in args.piece_done or []:
        found = list(PIECE.finditer(detail))
        if not 1 <= number <= len(found):
            raise BoardError(f"조각 {number}번이 없음(조각 {len(found)}개)")
        mark = found[number - 1].start(1)
        detail = detail[:mark] + "x" + detail[mark + 1:]
    item["detail"] = detail


def apply_fields(edit: Edit, item: dict, args: argparse.Namespace) -> None:
    """add·set이 함께 쓰는 칸 채우기. 안 준 옵션은 건드리지 않는다."""
    for key in ("owner", "blocked", "order"):
        value = getattr(args, key)
        if value is not None:
            item[key] = value.strip()
    if args.rank is not None:
        item["rank"] = max(args.rank, 0)
    if args.detail is not None or args.detail_file:
        item["detail"] = read_detail(args)
    if args.file is not None:
        item["files"] = [f.strip() for f in args.file if f.strip()]
    if args.feedback is not None:
        item["feedback"] = feedback_stage(edit.data, args.feedback) if args.feedback else ""
    if args.branch is not None:
        watch_branch(edit.root, item, args.branch.strip())
    apply_draft(item, args)
    apply_pieces(item, args)
    if args.match is not None:
        item["match"] = [m.strip() for m in args.match if m.strip()]
    if args.step == DONE and not (args.approved or "").strip():
        raise BoardError('"끝남"은 사용자 승인이 있어야 함: --approved "사용자 날짜, 원문"')
    if args.step:
        item["step"] = args.step
        item["approved"] = (args.approved or "").strip() if args.step == DONE else ""
        if args.step == DONE:
            item["blocked"] = ""


def cmd_add(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        data = edit.data
        area, group, title = check_area(data, args.area.strip()), args.group.strip(), check_title(args.title)
        same = next((i for i in data["items"] if (i["area"], i["group"], i["title"]) == (area, group, title)), None)
        if same:
            print(f"이미 있음: #{same['id']} {title}")
            return 0
        item = {"id": data["next"], "area": area, "group": group, "title": title, "step": TODO, "owner": "", "blocked": "",
                "branch": "", "start": "", "tip": "", "detail": "", "files": [], "feedback": "", "approved": "",
                "added": now()[:10], "order": ORDERS[-1], "rank": 0, "draft": {"state": NO_DRAFT, "paths": []}}
        apply_fields(edit, item, args)
        data["next"] += 1
        data["items"].append(item)
        edit.log("넣음", item, area=area)
    print(f"#{item['id']} 넣음: {area} › {group} › {title} (순서 {item['order']})")
    return 0


def cmd_set(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        for item in edit.pick(args.ids):
            old = dict(item)
            if args.area is not None:
                item["area"] = check_area(edit.data, args.area.strip())
            if args.group is not None:
                item["group"] = args.group.strip()
            if args.title is not None:
                item["title"] = check_title(args.title)
            apply_fields(edit, item, args)
            changed = {key: item[key] for key in item if item[key] != old.get(key) and key not in ("start", "tip")}
            if changed:
                edit.log("고침", item, **{f"new_{key}": value for key, value in changed.items()})
            print(f"#{item['id']} {item['title']} — {item['step']}" + ("" if changed else " (바뀐 것 없음)"))
            if changed.get("draft", {}).get("state") == DRAFT_PASS:
                print("   시안 합격: 확정본 폴더에 올리고 탈락안을 치울 것(dragon-shine-approved-assets: approved add → sweep → check)")
    return 0


def cmd_drop(project: Project, args: argparse.Namespace) -> int:
    reason = args.reason.strip()
    if not reason:
        raise BoardError("뺄 때는 이유가 필요함: --reason \"왜\"")
    with editing(project.root, args.who) as edit:
        for item in edit.pick(args.ids):
            edit.data["items"].remove(item)
            edit.data["dropped"].append({**item, "reason": reason, "droppedBy": args.who, "droppedAt": now()[:16]})
            edit.log("뺌", item, reason=reason)
            print(f"#{item['id']} 뺌: {item['title']} — {reason}")
    return 0


def cmd_stage(project: Project, args: argparse.Namespace) -> int:
    with editing(project.root, args.who) as edit:
        project.refresh(edit.data)
        stage = next((s for s in edit.data["stages"] if s["name"] == args.name), None)
        if not stage:
            names = " · ".join(s["name"] for s in edit.data["stages"])
            raise BoardError(f"중간 단계는 {names} 가운데 하나" if names else f"{edit.data['doc']}에 중간 단계 표가 없음")
        edit.log(f"중간 단계 {stage['name']}: {stage['step']} → {args.step}")
        stage["step"] = args.step
    print(board_view.stage_line(edit.data))
    return 0


def cmd_start(project: Project, args: argparse.Namespace, docs: dict[str, str]) -> int:
    if args.milestone not in docs:
        raise BoardError(f"로드맵에 없는 마일스톤: {args.milestone}")
    with editing(project.root, args.who, need_board=False) as edit:
        data = edit.data
        if data["milestone"] and data["milestone"] != args.milestone:
            raise BoardError(f"{data['milestone']}이 아직 열려 있음. 먼저 board close")
        config = project.config(args.integrate)
        data.update(milestone=args.milestone, doc=docs[args.milestone], integrate=args.integrate or config.get("batch", {}).get("integrate", ""))
        notes = project.refresh(data)
        edit.log(f"{args.milestone} 시작")
    print(f"{args.milestone} 현황판: 대분류 {len(data['areas'])}개 · 중간 단계 {len(data['stages'])}개 · 넘어온 항목 {len(data['items'])}개")
    print("\n".join(f"[확인] {note}" for note in notes), end="\n" if notes else "")
    return 0


def export_text(data: dict) -> str:
    """끝난 항목과 뺀 항목을 마일스톤 문서 형식(Phase·완료 조건·항목)으로."""
    done = [i for i in data["items"] if i["step"] == DONE]
    lines = [EXPORT_HEAD_MARK]
    for number, area in enumerate(dict.fromkeys(i["area"] for i in done), start=1):
        lines += ["", f"## Phase {number} — {area}", "완료 조건: 아래 항목이 모두 사용자 승인을 받음."]
        for item in (i for i in done if i["area"] == area):
            origin = f" (피드백: {item['feedback']})" if item["feedback"] else ""
            lines.append(f"- ✅ [{item['group']}] {item['title']}{origin} — 왜: {item['approved']}")
    if data["dropped"]:
        lines += ["", "## 뺀 항목"]
        lines += [f"- {i['area']} › {i['group']} › {i['title']} — {i['reason']} ({i['droppedAt'][:10]})" for i in data["dropped"]]
    return "\n".join(lines) + "\n"


def cmd_close(project: Project, args: argparse.Namespace, docs_root: Path) -> int:
    """끝난 것은 문서로 남기고 현황판에서 비운다. 안 끝난 것은 남아 다음 마일스톤으로 넘어간다."""
    with editing(project.root, args.who) as edit:
        data = edit.data
        if not data["milestone"]:
            raise BoardError("열린 마일스톤이 없음")
        left = [i for i in data["items"] if i["step"] != DONE]
        if left and not args.carry:
            listed = "\n".join(f"  #{i['id']} {i['title']} — {i['step']}" for i in left[:20])
            raise BoardError(f"안 끝난 항목 {len(left)}개. 끝내거나 빼거나, 다음 마일스톤으로 넘기려면 --carry\n{listed}")
        doc = docs_root / data["doc"]
        if not doc.is_file():
            raise BoardError(f"문서 없음: {doc}(문서를 고칠 워크트리에서 부를 것)")
        kept = doc.read_text(encoding="utf-8").split(EXPORT_HEAD_MARK)[0].rstrip()
        doc.write_text(kept + "\n\n" + export_text(data), encoding="utf-8", newline="\n")
        write_json(project.root / BOARD_FILE.replace(".json", f"-{data['milestone']}.json"), data)
        edit.log(f"{data['milestone']} 끝", None, carried=str(len(left)))
        print(f"{data['milestone']} 기록: {doc} · 다음으로 넘긴 항목 {len(left)}개. 문서를 커밋할 것")
        data.update(milestone="", doc="", stages=[], dropped=[], items=left)
    return 0


def cmd_show(project: Project, args: argparse.Namespace) -> int:
    data = require(project.root)
    if args.target.isdigit():
        item = find_item(data, int(args.target))
        if not item:
            raise BoardError(f"없는 번호: {args.target}")
        board_view.show_item(item)
        return 0
    board_view.show(data, args.target, args.owner)
    return 0


def add_parser(sub: argparse._SubParsersAction) -> None:
    board = sub.add_parser("board", help="개발 현황판(대·중·소 분류)")
    actions = board.add_subparsers(dest="action", required=True)

    def fields(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--step", choices=STEPS)
        parser.add_argument("--approved", help="끝남으로 올릴 때: 사용자가 승인한 날짜와 말")
        parser.add_argument("--branch", help="이 일이 들어가는 분기. sync가 이것으로 단계를 올린다")
        parser.add_argument("--blocked", help="막힌 이유 한 줄(풀리면 빈 글)")
        parser.add_argument("--detail", help="누르면 보이는 설명(마크다운): 무엇을·왜·추천안과 대안")
        parser.add_argument("--detail-file", default="")
        parser.add_argument("--file", action="append", help="그림(png)·html 경로(프로젝트 기준), 여러 번")
        parser.add_argument("--feedback", nargs="?", const=FEEDBACK_HERE, help="중간 단계에서 나온 사용자 피드백. 이름을 안 주면 지금 단계")
        parser.add_argument("--owner", help="대분류 담당과 다른 대장이 맡을 때만")
        parser.add_argument("--order", choices=ORDERS, help="일 순서 묶음: 병합 → 요구 → 마일스톤(기본 마일스톤)")
        parser.add_argument("--rank", type=int, help="같은 순서 묶음 안의 순번(작을수록 먼저, 0은 지움)")
        parser.add_argument("--draft", choices=DRAFTS, help="시안 상태: 없음·대기·합격·반려")
        parser.add_argument("--draft-path", action="append", help="시안 경로(대기는 여러 개, 합격은 확정본 하나)")
        parser.add_argument("--piece", action="append", help="조각(완료 조건) 하나 더하기. 다 끝나야 합쳐짐")
        parser.add_argument("--piece-done", action="append", type=int, help="k번째 조각 끝냄(1부터)")
        parser.add_argument("--match", action="append", help="실제 화면 대조 근거: 나란히 캡처 경로 또는 값 파일:줄(여러 번)")

    add = actions.add_parser("add")
    add.add_argument("area", help="대분류")
    add.add_argument("group", help="중분류")
    add.add_argument("title", help="소분류 한 줄")
    fields(add)
    change = actions.add_parser("set")
    change.add_argument("ids", help="번호(여러 개는 3,5,8)")
    change.add_argument("--area")
    change.add_argument("--group")
    change.add_argument("--title")
    fields(change)
    drop = actions.add_parser("drop")
    drop.add_argument("ids")
    drop.add_argument("--reason", default="")
    view = actions.add_parser("show")
    view.add_argument("target", nargs="?", default="", help="대분류 이름이나 항목 번호")
    view.add_argument("--owner", default="", help="이 대장 것만")
    update = actions.add_parser("sync")
    update.add_argument("--no-fetch", action="store_true")
    stage = actions.add_parser("stage")
    stage.add_argument("name")
    stage.add_argument("--step", choices=STAGE_STEPS, required=True)
    start = actions.add_parser("start")
    start.add_argument("milestone")
    start.add_argument("--integrate", default="", help="통합 분기(기본: 설정 batch.integrate)")
    page = actions.add_parser("html", help="현황판을 html 한 장으로(.shine/board.html, 바뀔 때마다 저절로 다시 씀)")
    page.add_argument("--out", default="", help="다른 곳에 쓸 때만")
    check = actions.add_parser("audit", help="현황판과 분기·통합 분기·결정 문서를 대조(읽기만)")
    check.add_argument("--days", type=int, default=board_audit.AUDIT_DAYS, help="꼬리 검사로 거슬러 볼 날 수")
    where = actions.add_parser("where", help="한 번호의 커밋이 있는 분기·통합·main(\"그거 됐어?\"에 답할 때)")
    where.add_argument("number", type=int)
    close = actions.add_parser("close")
    close.add_argument("--carry", action="store_true", help="안 끝난 항목을 다음 마일스톤으로 넘김")
    for parser in (add, change, drop, stage, start, close):
        parser.add_argument("--who", default="", help="고치는 사람(대장 이름). 기록에 남는다")


def refresh_html(project: Project) -> None:
    data = read(project.root)
    if data is not None:
        board_html.write(project.root, data)


READ_ONLY = {"show": cmd_show, "audit": board_audit.cmd_audit, "where": board_audit.cmd_where}
WRITES = {"add": cmd_add, "set": cmd_set, "drop": cmd_drop, "stage": cmd_stage}


def run(args: argparse.Namespace, root: Path, config: dict, docs: dict[str, str]) -> int:
    project = Project(shared_root(root), config)
    try:
        if args.action == "start":
            return cmd_start(project, args, docs)
        if args.action == "close":
            return cmd_close(project, args, root)
        if args.action == "html":
            print(board_html.write(project.root, require(project.root), Path(args.out) if args.out else None))
            return 0
        if args.action == "sync":
            lines = sync(project, fetch=not args.no_fetch)
            refresh_html(project)
            print("\n".join(lines) or "현황판: 바뀐 단계 없음")
            return 0
        if args.action in READ_ONLY:
            return READ_ONLY[args.action](project, args)
        code = WRITES[args.action](project, args)
        refresh_html(project)
        return code
    except (BoardError, TimeoutError) as error:
        print(f"✗ {error}")
        return 1
