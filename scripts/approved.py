"""확정본 폴더: 사람이 확정한 에셋만 한 벌씩 두고, 옛것과 섞이지 않게 한다.

  approved.py --root <확정본 폴더> add <종류>/<id> <파일|폴더> --why "근거"   확정본을 넣는다(있던 것은 휴지통으로)
  approved.py --root <확정본 폴더> retire <종류>/<id>[/<파일>]... --why "근거"  확정본에서 뺀다(파일은 휴지통으로, 근거는 retired.csv에 쌓임)
  approved.py --root <확정본 폴더> pending <종류>/<id> <파일|폴더> --why "근거"  합격했지만 아직 확정본에 못 올린 것을 pending.csv에 적는다(add 하면 지워짐)
  approved.py --root <확정본 폴더> latest <종류>/<id>                         본으로 읽을 곳: pending이 있으면 그 폴더, 없으면 확정본
  approved.py --root <확정본 폴더> check                                    빠짐·바뀜·목록에 없는 파일을 찾는다
  approved.py --root <확정본 폴더> is <파일>...                              확정본이 맞는지 내용으로 본다
  approved.py --root <확정본 폴더> sweep <폴더|파일>... [--keep 무늬]... [--do] [--script <폴더>]  확정본이 아닌 것을 보이고, --do면 휴지통으로
      후보는 그림(.png·.gif)만. .py·.html·.json·.md·.pkl·.csv·.aseprite 등은 후보에서 빠지고 빠진 수만 한 줄로 알린다.
      --script <폴더>: 직접 치우지 않고 그 폴더에 rows.csv·move.ps1 을 만든다(move.ps1 은 그림 외 확장자가 있으면 멈춤).
  approved.py --root <확정본 폴더> rehash <파일>... --why "근거"           도구 파일(.py 등) 항목만 해시를 현재 내용으로 갱신(그림 확장자는 거부, 폴더 교체 없음)
  approved.py --selftest                                                    그림만 후보가 되는지 작은 예시로 시험

어기면 종료 코드 1. 지우는 것은 모두 휴지통으로 간다(되살릴 수 있음).
"""
import argparse
import csv
import ctypes
import datetime
import fnmatch
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

PICTURE_EXT = {".png", ".gif"}  # 휴지통 후보로 올릴 수 있는 확장자(소문자). 그 외는 모두 후보 제외
LFS_HEAD = b"version https://git-lfs"
INDEX = "index.csv"
FIELDS = ["item", "file", "sha256", "why", "date"]
RETIRED = "retired.csv"
RETIRED_FIELDS = ["file", "item", "why", "date"]
PENDING = "pending.csv"  # 합격과 확정본 교체 사이의 틈: 그동안 본으로 읽을 곳(사용자 2026-12-24 옛 전갈이 시안에 10번 넘게 나옴)
PENDING_FIELDS = ["item", "date", "source", "sha256", "why"]
TO_TRASH, ALLOW_UNDO, NO_CONFIRM, SILENT, NO_ERROR_UI, WARN_IF_NUKED = 3, 0x40, 0x10, 0x4, 0x400, 0x4000


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_index(root):
    path = Path(root) / INDEX
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def write_index(root, rows):
    with open(Path(root) / INDEX, "w", encoding="utf-8-sig", newline="") as target:  # BOM: 한국어 엑셀이 깨지지 않게
        writer = csv.DictWriter(target, FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["file"]))


def trash(path):
    """휴지통으로 보낸다. 못 보내면 지우지 않고 오류를 낸다."""
    if sys.platform != "win32":
        raise OSError("휴지통은 윈도우에서만 쓴다. 파일을 남겼다: " + str(path))

    class Operation(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", ctypes.c_uint), ("source", ctypes.c_wchar_p), ("target", ctypes.c_wchar_p),
                    ("flags", ctypes.c_ushort), ("aborted", ctypes.c_int), ("maps", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]

    names = ctypes.create_unicode_buffer(str(Path(path).resolve()) + "\0")
    flags = ALLOW_UNDO | NO_CONFIRM | SILENT | NO_ERROR_UI | WARN_IF_NUKED
    operation = Operation(None, TO_TRASH, ctypes.cast(names, ctypes.c_wchar_p), None, flags, 0, None, None)
    failed = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if failed or operation.aborted or Path(path).exists():
        raise OSError(f"휴지통으로 못 보냈다({failed}): {path}")


def is_lfs_pointer(path):
    """그림 대신 git LFS 주소표(글자 몇 줄)만 있는 파일인가."""
    with open(path, "rb") as stream:
        return stream.read(len(LFS_HEAD)) == LFS_HEAD


def stacked_why(rows, item, why):
    """다시 등록해도 앞 사유를 지우지 않는다: 앞 사유(날짜) 뒤에 새 사유를 붙인다. 같은 사유는 한 번만."""
    old = next((row for row in rows if row["item"] == item), None)
    if not old or why in old["why"]:
        return old["why"] if old else why
    return f"{old['why']} ({old['date']}) / {why}"


def add(root, item, source, why, discard=trash):
    root, source = Path(root), Path(source)
    if item_problem(item):
        return [item_problem(item)]
    if not why.strip():
        return ["근거(--why)가 비었다"]
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file())
    if not files:
        return [f"넣을 파일이 없다: {source}"]
    pointers = [p for p in files if is_lfs_pointer(p)]
    if pointers:
        return [f"실제 그림이 아니라 git LFS 주소표다(git lfs pull 뒤 다시): {p}" for p in pointers]
    target = root / item
    if target.resolve() == source.resolve() or target.resolve() in source.resolve().parents:
        return ["이미 확정본 폴더 안의 파일이다"]
    base = source.parent if source.is_file() else source
    fresh = target.with_name(target.name + ".new")
    if fresh.exists():
        return [f"지난번에 끝내지 못한 폴더가 있다: {fresh}"]
    why = stacked_why(read_index(root), item, why)
    rows = []
    for path in files:
        copy = fresh / path.relative_to(base)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, copy)
        if digest(copy) != digest(path):
            return [f"복사한 내용이 다르다: {copy}"]
        name = (Path(item) / path.relative_to(base)).as_posix()
        rows.append({"item": item, "file": name, "sha256": digest(copy), "why": why, "date": datetime.date.today().isoformat()})
    if target.exists():
        discard(target)
    fresh.rename(target)
    write_index(root, [row for row in read_index(root) if row["item"] != item] + rows)
    write_pending(root, [row for row in read_pending(root) if row["item"] != item])
    return []


def retire(root, targets, why, discard=trash):
    """확정본 목록에서 뺀다: 항목(<종류>/<id>) 전체나 그 안의 파일. 옛 판이 목록에 남아 sweep이 못 치우던 것을 치울 길.
    파일은 휴지통으로, 무엇을 왜 뺐는지는 retired.csv에 쌓는다. 하나라도 목록에 없으면 아무것도 하지 않는다."""
    root = Path(root)
    if not why.strip():
        return ["근거(--why)가 비었다"]
    rows = read_index(root)
    picked, problems = [], []
    for target in targets:
        name = Path(target).as_posix().strip("/")
        hit = [row for row in rows if row["item"] == name or row["file"] == name]
        if not hit:
            problems.append(f"확정본 목록에 없다: {name}")
        picked += [row for row in hit if row not in picked]
    if problems:
        return problems
    for row in picked:
        path = root / row["file"]
        if path.exists():
            discard(path)
    for item in {row["item"] for row in picked}:  # 다 빠진 항목은 빈 폴더도 치운다
        folder = root / item
        if folder.is_dir() and not any(p.is_file() for p in folder.rglob("*")):
            discard(folder)
    write_index(root, [row for row in rows if row not in picked])
    log = root / RETIRED
    fresh = not log.exists()
    with open(log, "a", encoding="utf-8-sig" if fresh else "utf-8", newline="") as target:  # BOM은 파일 맨 앞에 한 번만
        writer = csv.DictWriter(target, RETIRED_FIELDS)
        if fresh:
            writer.writeheader()
        today = datetime.date.today().isoformat()
        writer.writerows({"file": row["file"], "item": row["item"], "why": why, "date": today} for row in picked)
    return []


def item_problem(item):
    parts = item.split("/")
    if len(parts) != 2 or any(part in ("", ".", "..") for part in parts):
        return "이름은 <종류>/<id> 모양이어야 한다: " + item
    return ""


def files_of(source):
    source = Path(source)
    return [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file())


def tree_digest(source):
    """폴더(또는 파일) 전체 내용의 해시. 이름과 내용이 같으면 같다."""
    base = Path(source) if Path(source).is_dir() else Path(source).parent
    whole = hashlib.sha256()
    for path in files_of(source):
        whole.update(path.relative_to(base).as_posix().encode() + b"\0" + digest(path).encode())
    return whole.hexdigest()


def read_pending(root):
    path = Path(root) / PENDING
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def write_pending(root, rows):
    path = Path(root) / PENDING
    if not rows:
        if path.exists():
            path.unlink()  # 빈 표는 남기지 않는다(내용 없는 내가 만든 표라 휴지통 대신 지움)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, PENDING_FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["item"]))


def pend(root, item, source, why):
    """합격했지만 확정본에 아직 못 올린 것(게임 그림 push를 기다림)을 적는다. 같은 item은 새 줄로 바뀐다."""
    source = Path(source).resolve()
    problem = item_problem(item) or ("" if why.strip() else "근거(--why)가 비었다") or ("" if files_of(source) else f"넣을 파일이 없다: {source}")
    if problem:
        return [problem]
    row = {"item": item, "date": datetime.date.today().isoformat(), "source": source.as_posix(), "sha256": tree_digest(source), "why": why}
    write_pending(root, [r for r in read_pending(root) if r["item"] != item] + [row])
    return []


def latest(root, item):
    """본으로 읽을 곳. 합격한 pending이 있으면 그 폴더, 없으면 확정본 폴더."""
    row = next((r for r in read_pending(root) if r["item"] == item), None)
    return Path(row["source"]) if row else Path(root) / item


def pending_problems(root):
    problems = []
    for row in read_pending(root):
        source = Path(row["source"])
        if not source.exists():
            problems.append(f"pending 자리가 없다: {row['item']} {source}")
        elif tree_digest(source) != row["sha256"]:
            problems.append(f"pending 합격 뒤 바뀜: {row['item']} {source}")
    return problems


def check(root):
    root, rows = Path(root), read_index(root)
    problems = [f"목록이 없다: {root / INDEX}"] if not rows else []
    for row in rows:
        path = root / row["file"]
        if not path.exists():
            problems.append("빠짐: " + row["file"])
        elif digest(path) != row["sha256"]:
            problems.append("몰래 바뀜: " + row["file"])
        elif is_lfs_pointer(path):
            problems.append("실제 그림이 아니라 git LFS 주소표: " + row["file"])
        if not row["why"].strip():
            problems.append("근거 없음: " + row["file"])
    problems += pending_problems(root)
    known = {row["file"] for row in rows} | {INDEX, RETIRED, PENDING}
    extra = (p.relative_to(root).as_posix() for p in sorted(root.rglob("*")) if p.is_file())
    return problems + ["목록에 없는 파일: " + name for name in extra if name not in known]


ART_EXT = {".png", ".gif", ".aseprite", ".jpg", ".jpeg", ".webp"}


def rehash(root, files, why):
    """목록에 있는 도구 파일 항목의 해시·근거만 현재 내용으로 바꾼다. 그림 확장자는 거부. 파일은 건드리지 않는다."""
    if not why.strip():
        return ["근거(--why)가 비었다"]
    rows = read_index(root)
    by_file = {row["file"]: row for row in rows}
    names = [Path(f).as_posix().replace(str(Path(root).as_posix()).rstrip("/") + "/", "") for f in files]
    problems = []
    for name in names:
        if name not in by_file:
            problems.append("목록에 없다: " + name)
        elif Path(name).suffix.lower() in ART_EXT:
            problems.append("그림 파일은 해시 갱신 불가(add로 확정): " + name)
        elif not (Path(root) / name).is_file():
            problems.append("파일이 없다: " + name)
    if problems:
        return problems
    for name in names:
        by_file[name].update(sha256=digest(Path(root) / name), why=why, date=datetime.date.today().isoformat())
    write_index(root, rows)
    return []


def not_approved(root, paths):
    hashes = {row["sha256"] for row in read_index(root)}
    return [str(path) for path in paths if not Path(path).is_file() or digest(path) not in hashes]


def is_picture(path):
    return Path(path).suffix.lower() in PICTURE_EXT


def split_pictures(files):
    """(그림 파일, 그림 아니라 빠진 파일). 후보 목록·이동 스크립트가 같이 쓰는 단 하나의 규칙."""
    files = list(files)
    return [p for p in files if is_picture(p)], [p for p in files if not is_picture(p)]


def sweep_list(root, places, keep=()):
    """치울 파일(그림만)과 문제. 확정본 폴더가 온전하지 않으면 치우지 않는다."""
    found, problems, _ = sweep_split(root, places, keep)
    return found, problems


def sweep_split(root, places, keep=()):
    """sweep_list 와 같되 그림이 아니라 빠진 파일도 돌려준다: (치울 그림, 문제, 빠진 파일)."""
    problems, root, found = check(root), Path(root).resolve(), []
    for place in map(Path, places):
        place = place.resolve()
        if not place.exists():
            problems.append(f"없는 곳: {place}")
        elif place == root or root in place.parents or place in root.parents:
            problems.append(f"확정본 폴더와 겹쳐 치울 수 없다: {place}")
        else:
            files = [place] if place.is_file() else sorted(p for p in place.rglob("*") if p.is_file())
            found += [p for p in files if not any(fnmatch.fnmatch(p.as_posix(), "*" + pattern) for pattern in keep)]
    found, excluded = split_pictures(found)
    return found, problems, excluded


MOVE_PS1 = r'''# 휴지통(SendToRecycleBin)만 사용, 영구 삭제 없음. 그림(.png·.gif)만 옮긴다.
Add-Type -AssemblyName Microsoft.VisualBasic
$all = Import-Csv (Join-Path $PSScriptRoot 'rows.csv')
$bad = @($all | Where-Object { @('.png', '.gif') -notcontains [IO.Path]::GetExtension($_.Path).ToLower() })
if ($bad.Count -gt 0) {
  Write-Host "그림(.png·.gif)이 아닌 파일이 $($bad.Count)개 있어 멈춤(아무것도 옮기지 않음):"
  $bad | ForEach-Object { Write-Host "  $($_.Path)" }
  return
}
$rows = $all | Where-Object { Test-Path -LiteralPath $_.Path }
$mb = [math]::Round((($rows | Measure-Object { [double]$_.Len } -Sum).Sum) / 1MB, 2)
Write-Host "휴지통으로 옮길 파일: $(@($rows).Count)개 / $mb MB"
if ((Read-Host '진행하려면 yes 입력') -ne 'yes') { Write-Host '취소'; return }
$ok = 0; $fail = 0
foreach ($r in $rows) {
  try { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($r.Path, 'OnlyErrorDialogs', 'SendToRecycleBin'); $ok++ }
  catch { $fail++; Write-Host "실패: $($r.Path) $($_.Exception.Message)" }
}
Write-Host "완료: 이동 $ok개, 실패 $fail개"
'''


def write_move_script(folder, files, cls="sweep"):
    """rows.csv + move.ps1 을 만든다. 그림이 아닌 파일은 올리지 않고 그 수를 돌려준다."""
    pictures, excluded = split_pictures(files)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "rows.csv", "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_ALL)
        writer.writerow(["Path", "Len", "Cls"])
        writer.writerows([str(Path(p)).replace("/", "\\"), Path(p).stat().st_size, cls] for p in pictures)
    (folder / "move.ps1").write_text(MOVE_PS1, encoding="utf-8-sig")
    return len(pictures), len(excluded)


def selftest():
    import tempfile
    names = ["a.png", "b.GIF", "c.py", "d.html", "e.json", "f.md", "g.pkl", "h.csv", "i.aseprite", "j"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name in names:
            (tmp / name).write_bytes(b"x")
        pictures, excluded = split_pictures(sorted(tmp.iterdir()))
        assert sorted(p.name for p in pictures) == ["a.png", "b.GIF"], pictures
        assert len(excluded) == 8, excluded
        kept, left = write_move_script(tmp / "out", sorted(tmp.iterdir()))
        assert (kept, left) == (2, 8)
        rows = list(csv.DictReader(open(tmp / "out" / "rows.csv", encoding="utf-8-sig")))
        assert {Path(r["Path"].replace("\\", "/")).suffix.lower() for r in rows} <= PICTURE_EXT
        ps1 = (tmp / "out" / "move.ps1").read_text(encoding="utf-8-sig")
        assert "'.png', '.gif'" in ps1 and "return" in ps1.split("Write-Host \"휴지통으로")[0]
        conf, draft = tmp / "conf", tmp / "draft" / "u"
        draft.mkdir(parents=True)
        (draft / "0.png").write_bytes(b"new")
        assert latest(conf, "k/u") == conf / "k/u"
        assert pend(conf, "k/u", draft, "합격") == [] and latest(conf, "k/u") == draft.resolve()
        assert pending_problems(conf) == []
        (draft / "0.png").write_bytes(b"newer")
        assert pending_problems(conf) and "바뀜" in pending_problems(conf)[0]
        assert add(conf, "k/u", draft, "합격", discard=lambda p: None) == []
        assert latest(conf, "k/u") == conf / "k/u" and not (conf / PENDING).exists()
    print("자기 시험 통과: 그림만 후보, 그 외 8개 제외, move.ps1 멈춤 검사, pending → add 하면 지워짐")
    return 0


def game_check(root) -> str:
    """확정본을 바꾼 뒤 프로젝트의 게임 대조 검사(설정 approved.gameCheck)를 돌린다. 실패하면 경고 글, 설정이 없으면 순서 안내.

    게임 그림보다 확정본이 먼저 바뀌면 그 검사를 push 전에 도는 다른 세션이 모두 막힌다.
    """
    sys.path.insert(0, str(Path(__file__).parent))
    import settings
    folder = next((p for p in [Path(root).resolve(), *Path(root).resolve().parents] if settings.config_file(p)), None)
    command = settings.read_file(folder).get("approved", {}).get("gameCheck") if folder else None
    if not command:
        return "안내: 게임 그림을 바꾸는 push와 같은 턴에 확정본을 바꿀 것(먼저 바꾸면 게임 대조 검사가 남의 push를 막음)"
    done = subprocess.run(command, shell=True, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode == 0:
        return ""
    tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-5:])
    return ("⚠ 게임에 없는 확정본이 생김 — 이대로면 이 검사를 도는 모든 push가 막힌다. 게임 그림을 같은 push로 올리거나 확정본을 되돌릴 것:\n"
            + tail)


def tell_game(problems, root) -> None:
    """바꾸기가 됐을 때만 게임 대조 결과를 보인다. 종료 코드는 바꾸지 않는다(경고일 뿐)."""
    told = "" if problems else game_check(root)
    if told:
        print(told)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root")
    parser.add_argument("--selftest", action="store_true")
    commands = parser.add_subparsers(dest="command")
    adding = commands.add_parser("add")
    adding.add_argument("item")
    adding.add_argument("source")
    adding.add_argument("--why", required=True)
    rehashing = commands.add_parser("rehash")
    rehashing.add_argument("files", nargs="+")
    rehashing.add_argument("--why", required=True)
    retiring = commands.add_parser("retire")
    retiring.add_argument("targets", nargs="+")
    retiring.add_argument("--why", required=True)
    pending = commands.add_parser("pending")
    pending.add_argument("item")
    pending.add_argument("source")
    pending.add_argument("--why", required=True)
    commands.add_parser("latest").add_argument("item")
    commands.add_parser("check")
    commands.add_parser("is").add_argument("files", nargs="+")
    sweeping = commands.add_parser("sweep")
    sweeping.add_argument("places", nargs="+")
    sweeping.add_argument("--keep", action="append", default=[])
    sweeping.add_argument("--do", action="store_true")
    sweeping.add_argument("--script")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if not args.root or not args.command:
        parser.error("--root 와 명령이 필요하다(또는 --selftest)")

    if args.command == "add":
        problems = add(args.root, args.item, args.source, args.why)
        print("\n".join(problems) or "넣음: " + args.item)
        tell_game(problems, args.root)
    elif args.command == "rehash":
        problems = rehash(args.root, args.files, args.why)
        print("\n".join(problems) or f"해시 갱신: {len(args.files)}개")
        tell_game(problems, args.root)
    elif args.command == "retire":
        before = len(read_index(args.root))
        problems = retire(args.root, args.targets, args.why)
        print("\n".join(problems) or f"뺌: {before - len(read_index(args.root))}개(휴지통으로, 근거는 {RETIRED})")
        tell_game(problems, args.root)
    elif args.command == "pending":
        problems = pend(args.root, args.item, args.source, args.why)
        print("\n".join(problems) or f"적음: {args.item} → {PENDING}(게임 그림 push 때 add 하면 지워짐)")
    elif args.command == "latest":
        problems = []
        print(latest(args.root, args.item).as_posix())
    elif args.command == "check":
        problems = check(args.root)
        print("\n".join(problems) or f"확정본 {len(read_index(args.root))}개 모두 맞음")
    elif args.command == "is":
        problems = not_approved(args.root, args.files)
        print("\n".join("확정본 아님: " + name for name in problems) or "모두 확정본")
    else:
        found, problems, excluded = sweep_split(args.root, args.places, args.keep)
        size = sum(p.stat().st_size for p in found) / 1e6
        print("\n".join(problems) if problems else "\n".join(map(str, found)))
        print(f"그림(.png·.gif) 아니라 후보에서 제외: {len(excluded)}개")
        if args.script and not problems:
            kept, _ = write_move_script(args.script, found)
            print(f"이동 스크립트 만듦: {Path(args.script) / 'move.ps1'} ({kept}개)")
        elif args.do and not problems:
            for path in found:
                trash(path)
        state = "문제가 있어 치우지 않음" if problems else "휴지통으로 보냄" if args.do else "목록만(치우려면 --do)"
        print(f"{len(found)}개, {size:.1f}MB: {state}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
