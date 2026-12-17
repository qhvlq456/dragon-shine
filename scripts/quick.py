"""유니티 없는 시험(quickTest)이 통과한 것을 에디터 시험에서 뺀다.

목록은 통과한 실행의 결과 파일(quickResults, trx)에서 만들고 그때의 폴더 내용 지문으로 저장한다.
지금 내용과 지문이 같은 목록이 없으면 아무것도 빼지 않는다(에디터가 전부 돈다).
"""

from __future__ import annotations

import fnmatch
import json
import re
import xml.etree.ElementTree as xml
from collections import defaultdict
from pathlib import Path

import batch
import shine_files

TRX = "{http://microsoft.com/schemas/VisualStudio/TeamTest/2010}"
KEEP_LISTS = 20


def read(results: Path) -> dict[str, int] | None:
    """결과 파일에서 모든 경우가 통과한 메서드와 경우의 수. 읽을 것이 없으면 None."""
    try:
        top = xml.parse(results).getroot()
    except (OSError, xml.ParseError):
        return None
    outcomes = {row.get("testId"): row.get("outcome") for row in top.iter(f"{TRX}UnitTestResult")}
    cases = defaultdict(list)
    for test in top.iter(f"{TRX}UnitTest"):
        method = test.find(f"{TRX}TestMethod")
        cases[f"{method.get('className')}.{method.get('name').split('(')[0]}"].append(outcomes.get(test.get("id")))
    return {name: len(all_of) for name, all_of in sorted(cases.items()) if set(all_of) == {"Passed"}} or None


def key(tree: Path, commit: str, config: dict) -> str:
    return batch.content_key(tree, commit, config.get("quickPaths", []))


def list_path(root: Path, content: str) -> Path:
    return batch.batch_dir(root, "quick", f"{content}.json")


def keep(root: Path, content: str, methods: dict[str, int]) -> None:
    path = list_path(root, content)
    path.parent.mkdir(parents=True, exist_ok=True)
    shine_files.write_json(path, methods)
    for old in sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-KEEP_LISTS]:
        old.unlink(missing_ok=True)


def has(root: Path, content: str) -> bool:
    return list_path(root, content).exists()


def covered(root: Path, tree: Path, commit: str, config: dict) -> dict[str, int] | None:
    """commit의 내용으로 통과한 목록. 목록이 없거나 tree의 지금 파일이 commit과 다르면 None."""
    path = list_path(root, key(tree, commit, config))
    if not config.get("quickResults") or not path.exists() or changed(tree, commit, config):
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def changed(tree: Path, commit: str, config: dict) -> list[str]:
    """commit 뒤로 바뀌거나 생긴 파일(커밋했든 안 했든). 에디터가 만드는 .meta와 커밋하지 않는 생성물은 유니티 없는 시험이 읽지 않는다."""
    paths = ["--", *(config.get("quickPaths") or ["."])]
    names = batch.must(tree, "diff", "--name-only", commit, *paths).splitlines()
    names += batch.must(tree, "ls-files", "--others", "--exclude-standard", *paths).splitlines()
    ignore = ["*.meta", *config.get("generatedIgnore", [])]
    return [name for name in names if not any(fnmatch.fnmatch(name, pattern) for pattern in ignore)]


def pattern(methods: list[str]) -> str:
    """메서드마다 모든 경우를 고르는 정규식. 클래스로 묶어 길이와 비교 횟수를 줄인다."""
    owners = defaultdict(list)
    for method in methods:
        owner, _, name = method.rpartition(".")
        owners[owner].append(re.escape(name))
    return "^(?:" + "|".join(rf"{re.escape(owner)}\.(?:{'|'.join(names)})" for owner, names in owners.items()) + r")(?:\(|$)"
