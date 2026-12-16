"""씬·프리팹 YAML의 계층을 읽어 가지마다 오브젝트 수를 보이고, 번호 붙은 형제(미리 깔아 둔 부품)를 찾는다. 읽기만 한다.

사용: python scene_tree.py <파일.unity|.prefab> [--root 이름] [--depth 3] [--same 4]
종료 코드: 같은 이름+번호 형제가 --same개 이상이면 1.
"""
import argparse
import collections
import re
import sys

HEAD = re.compile(r"!u!(\d+) &(-?\d+)(.*)")


def field(pattern, text):
    found = re.search(pattern, text)
    return found.group(1) if found else ""


def read(text):
    """(뿌리 목록, {변환 id: (이름, 자식 id 목록)})"""
    names, nodes, parents = {}, {}, {}
    for part in re.split(r"(?:^|\n)--- ", text):
        head = HEAD.match(part)
        if not head or "stripped" in head.group(3):
            continue
        kind, key = head.group(1), head.group(2)
        if kind == "1":
            names[key] = field(r"m_Name: (.*)", part).strip()
        elif kind in ("4", "224"):
            block = re.search(r"m_Children:((?:\s*- \{fileID: -?\d+\})*)", part)
            nodes[key] = (field(r"m_GameObject: \{fileID: (-?\d+)", part), re.findall(r"fileID: (-?\d+)", block.group(1)) if block else [])
            parents[key] = field(r"m_Father: \{fileID: (-?\d+)", part)
    tree = {key: (names.get(owner, "?"), children) for key, (owner, children) in nodes.items()}
    return [key for key in tree if parents[key] not in tree], tree


def count(tree, key):
    return 1 + sum(count(tree, c) if c in tree else 1 for c in tree[key][1])


def repeats(tree, least):
    """[(부모 이름, 형제 이름, 개수)] — Prop0·Prop1처럼 끝 번호만 다른 형제."""
    found = []
    for name, children in tree.values():
        kinds = collections.Counter(re.sub(r"[ _(]*\d+\)?$", "", tree[c][0]) for c in children if c in tree and re.search(r"\d\)?$", tree[c][0]))
        found += [(name, kind, n) for kind, n in kinds.items() if n >= least]
    return sorted(found, key=lambda f: -f[2])


def lines(tree, key, depth, level=0):
    name, children = tree[key]
    yield "{}{} {}".format("  " * level, name, count(tree, key))
    if level < depth:
        for child in children:
            if child in tree:
                yield from lines(tree, child, depth, level + 1)


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--root")
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--same", type=int, default=4)
    args = parser.parse_args(argv)
    with open(args.file, encoding="utf-8") as source:
        roots, tree = read(source.read())
    if args.root:
        roots = [key for key in tree if tree[key][0] == args.root]
    if not roots:
        print("[실패] 계층을 찾지 못함(LFS 포인터이거나 이름이 틀림)")
        return 1
    for root in roots:
        print("\n".join(lines(tree, root, args.depth)))
    found = repeats(tree, args.same)
    for parent, kind, n in found:
        print("[미리 깔림] {} 아래 {}* {}개 → 프리팹 + 풀".format(parent, kind, n))
    print("[결과] 오브젝트 {}개, 미리 깔린 묶음 {}개".format(len(tree), len(found)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
