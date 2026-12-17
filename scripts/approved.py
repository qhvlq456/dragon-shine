"""확정본 폴더: 사람이 확정한 에셋만 한 벌씩 두고, 옛것과 섞이지 않게 한다.

  approved.py --root <확정본 폴더> add <종류>/<id> <파일|폴더> --why "근거"   확정본을 넣는다(있던 것은 휴지통으로)
  approved.py --root <확정본 폴더> check                                    빠짐·바뀜·목록에 없는 파일을 찾는다
  approved.py --root <확정본 폴더> is <파일>...                              확정본이 맞는지 내용으로 본다
  approved.py --root <확정본 폴더> sweep <폴더|파일>... [--keep 무늬]... [--do]  확정본이 아닌 것을 보이고, --do면 휴지통으로

어기면 종료 코드 1. 지우는 것은 모두 휴지통으로 간다(되살릴 수 있음).
"""
import argparse
import csv
import ctypes
import datetime
import fnmatch
import hashlib
import shutil
import sys
from pathlib import Path

LFS_HEAD = b"version https://git-lfs"
INDEX = "index.csv"
FIELDS = ["item", "file", "sha256", "why", "date"]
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
    with open(Path(root) / INDEX, "w", encoding="utf-8", newline="") as target:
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


def add(root, item, source, why, discard=trash):
    root, source = Path(root), Path(source)
    parts = item.split("/")
    if len(parts) != 2 or any(part in ("", ".", "..") for part in parts):
        return ["이름은 <종류>/<id> 모양이어야 한다: " + item]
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
    return []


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
    known = {row["file"] for row in rows} | {INDEX}
    extra = (p.relative_to(root).as_posix() for p in sorted(root.rglob("*")) if p.is_file())
    return problems + ["목록에 없는 파일: " + name for name in extra if name not in known]


def not_approved(root, paths):
    hashes = {row["sha256"] for row in read_index(root)}
    return [str(path) for path in paths if not Path(path).is_file() or digest(path) not in hashes]


def sweep_list(root, places, keep=()):
    """치울 파일과 문제. 확정본 폴더가 온전하지 않으면 치우지 않는다."""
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
    return found, problems


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    adding = commands.add_parser("add")
    adding.add_argument("item")
    adding.add_argument("source")
    adding.add_argument("--why", required=True)
    commands.add_parser("check")
    commands.add_parser("is").add_argument("files", nargs="+")
    sweeping = commands.add_parser("sweep")
    sweeping.add_argument("places", nargs="+")
    sweeping.add_argument("--keep", action="append", default=[])
    sweeping.add_argument("--do", action="store_true")
    args = parser.parse_args()

    if args.command == "add":
        problems = add(args.root, args.item, args.source, args.why)
        print("\n".join(problems) or "넣음: " + args.item)
    elif args.command == "check":
        problems = check(args.root)
        print("\n".join(problems) or f"확정본 {len(read_index(args.root))}개 모두 맞음")
    elif args.command == "is":
        problems = not_approved(args.root, args.files)
        print("\n".join("확정본 아님: " + name for name in problems) or "모두 확정본")
    else:
        found, problems = sweep_list(args.root, args.places, args.keep)
        size = sum(p.stat().st_size for p in found) / 1e6
        print("\n".join(problems) if problems else "\n".join(map(str, found)))
        if args.do and not problems:
            for path in found:
                trash(path)
        state = "문제가 있어 치우지 않음" if problems else "휴지통으로 보냄" if args.do else "목록만(치우려면 --do)"
        print(f"{len(found)}개, {size:.1f}MB: {state}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
