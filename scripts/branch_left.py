#!/usr/bin/env python3
"""아직 안 합친 분기마다, 기준 분기의 역사에 없는 파일이 몇 개 남았는지 센다(읽기만).

사용: python branch_left.py [--root <저장소>] [--base HEAD]
커밋 이름이 달라도 파일 내용이 이미 들어갔으면 0으로 나온다. 0이면 지울 후보, 아니면 남긴다.
"""
import argparse
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gitcmd  # noqa: E402


def git(root, *args):
    """실패하면 None. 빈 결과(남은 것 없음)와 섞이면 살아 있는 분기가 지울 후보가 된다."""
    done = gitcmd.git(None, "-C", str(root), *args)
    return done.stdout if done.returncode == 0 else None


def left_files(root, base, ref, known):
    """ref가 갈라진 뒤 바꾼 파일 가운데 기준 분기의 역사에 같은 내용이 없는 것."""
    fork = (git(root, "merge-base", base, ref) or "").strip()
    if not fork:
        return None
    changed = git(root, "-c", "core.quotepath=off", "diff", "--raw", "--no-renames", "--abbrev=40", fork, ref)
    if changed is None:
        return None
    left = []
    for line in changed.splitlines():
        meta, path = line.split("\t", 1)
        blob = meta.split()[3]
        if blob.strip("0") and blob not in known:
            left.append(path)
    return left


def rows(root, base):
    known = {line.split(" ", 1)[0] for line in (git(root, "rev-list", "--objects", base) or "").splitlines()}
    listed = git(root, "for-each-ref", f"--no-merged={base}", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads")
    return [(ref, left_files(root, base, ref, known)) for ref in (listed or "").splitlines()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--base", default="HEAD")
    args = parser.parse_args()
    for ref, left in rows(args.root, args.base):
        if left is None:
            print(f"{ref}: 갈라진 자리나 바뀐 파일을 못 읽음 — 남긴다")
            continue
        top = collections.Counter("/".join(path.split("/")[:3]) for path in left).most_common(2)
        print(f"{ref}: 남은 파일 {len(left)} " + ("— 지울 후보" if not left else " ".join(f"{k}({v})" for k, v in top)))


if __name__ == "__main__":
    main()
