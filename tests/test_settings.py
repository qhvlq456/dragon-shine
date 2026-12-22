"""설정 파일을 찾고 읽는 곳은 settings.py 하나다. 다른 도구는 여기 것을 쓴다."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import settings  # noqa: E402

CANDIDATE_TEXT = '"docs/shine.config.json"'


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def write_config(folder: Path, where: str, data: dict) -> None:
    path = folder / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class ConfigFileTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_no_config_means_empty(self) -> None:
        self.assertIsNone(settings.config_file(self.folder))
        self.assertEqual(settings.read_file(self.folder), {})

    def test_every_candidate_place_is_found(self) -> None:
        for where in settings.CONFIG_CANDIDATES:
            with self.subTest(where=where), tempfile.TemporaryDirectory() as name:
                write_config(Path(name), where, {"project": where})
                self.assertEqual(settings.config_file(Path(name)), Path(name) / where)
                self.assertEqual(settings.read_file(Path(name)), {"project": where})

    def test_root_file_wins_over_docs(self) -> None:
        write_config(self.folder, "docs/shine.config.json", {"project": "docs"})
        write_config(self.folder, "shine.config.json", {"project": "root"})
        self.assertEqual(settings.read_file(self.folder)["project"], "root")

    def test_first_skips_empty_and_reports_place(self) -> None:
        bodies = {"docs/shine.config.json": '{"a": 1}', "Docs/shine.config.json": '{"a": 2}'}
        self.assertEqual(settings.first(lambda where: bodies.get(where, "")), ("docs/shine.config.json", {"a": 1}))
        self.assertEqual(settings.first(lambda where: ""), ("", {}))

    def test_candidates_are_written_in_one_file_only(self) -> None:
        """설정 자리 목록을 다른 도구에 다시 적지 않는다(2026-12-22: 네 곳에 복사돼 있었다)."""
        copies = [path.name for path in sorted(SCRIPTS.glob("*.py"))
                  if path.name != "settings.py" and CANDIDATE_TEXT in path.read_text(encoding="utf-8")]
        self.assertEqual(copies, [])


class CommitConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@t"), ("user.name", "t")):
            git(self.repo, "config", key, value)

    def commit(self, data: dict, where: str = "docs/shine.config.json") -> None:
        write_config(self.repo, where, data)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "config")

    def test_read_takes_the_committed_file_not_the_folder(self) -> None:
        self.commit({"batch": {"integrate": "main", "quickTest": "run"}, "editors": {"pool": 2}})
        write_config(self.repo, "docs/shine.config.json", {"editors": {"pool": 9}})
        where, data = settings.read(self.repo, "HEAD")
        self.assertEqual((where, data["editors"]["pool"]), ("docs/shine.config.json", 2))
        self.assertEqual(settings.batch(self.repo, "HEAD")["quickTest"], "run")
        self.assertEqual(settings.named(data), "main")
        self.assertEqual(settings.read(self.repo, "no-such-commit"), ("", {}))

    def test_tip_ref_finds_local_branch_only_when_present(self) -> None:
        self.commit({})
        self.assertEqual(settings.tip_ref(self.repo, "main"), "refs/heads/main")
        self.assertEqual(settings.tip_ref(self.repo, "gone"), "")

    def test_count_reads_integers_and_explains_what_to_write(self) -> None:
        self.commit({"batch": {"integrate": "main"}, "editors": {"pool": 3, "leaseMinutes": 0}, "heavy": {"slots": "2"}})
        self.assertEqual(settings.count(self.repo, "editors", "pool"), 3)
        self.assertEqual(settings.pool_slots(self.repo), ["pool_a", "pool_b", "pool_c"])
        self.assertEqual(settings.count(self.repo, "editors", "leaseAfterTestMinutes", 5), 5, "안 적으면 기본값")
        for section, key, said in (("editors", "leaseMinutes", "지금 값 0"), ("heavy", "slots", '지금 값 "2"'), ("heavy", "threads", "칸이 없음")):
            with self.subTest(key=key), self.assertRaises(settings.SettingError) as raised:
                settings.count(self.repo, section, key, 1 if key == "leaseMinutes" else None)
            self.assertIn(said, str(raised.exception))
            self.assertIn(f'"{section}": {{"{key}": 개수}}', str(raised.exception))

    def test_slot_names_stop_at_the_alphabet(self) -> None:
        self.assertEqual(settings.slot_names(1), ["pool_a"])
        self.assertEqual(len(settings.slot_names(26)), 26)
        with self.assertRaises(settings.SettingError):
            settings.slot_names(27)


if __name__ == "__main__":
    unittest.main()
