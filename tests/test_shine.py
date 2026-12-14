"""shine.py·doctor.py 회귀 테스트. 스킬 폴더에서: python -m unittest discover -s tests"""

from __future__ import annotations

import codecs
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import shine  # noqa: E402


def run(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = shine.main(["--root", str(root), *args])
    return code, out.getvalue()


class ShineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".git").mkdir()
        run(self.root, "init", "--project", "테스트 게임")
        self.m1 = self.root / "docs" / "milestones" / "M1-first-playable.md"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_m1_items(self, *lines: str) -> None:
        body = self.m1.read_text(encoding="utf-8")
        body = body.replace("- ⬜ 첫 항목 — 왜: 다른 모든 것의 바탕이라 먼저", "\n".join(lines))
        self.m1.write_text(body, encoding="utf-8")

    def test_init_creates_config_roadmap_and_m1_that_pass_check(self) -> None:
        self.assertTrue((self.root / "shine.config.json").is_file())
        self.assertTrue((self.root / "docs" / "ROADMAP.md").is_file())
        code, out = run(self.root, "check")
        self.assertEqual(code, 0, out)

    def test_init_does_not_overwrite_existing_documents(self) -> None:
        self.m1.write_text("내 문서", encoding="utf-8")
        run(self.root, "init")
        self.assertEqual(self.m1.read_text(encoding="utf-8"), "내 문서")

    def test_check_fails_when_open_item_has_no_reason(self) -> None:
        self.write_m1_items("- ⬜ 이유 없는 항목")
        code, out = run(self.root, "check")
        self.assertEqual(code, 1)
        self.assertIn("'— 왜:' 이유가 없습니다", out)

    def test_check_fails_on_unknown_state_mark(self) -> None:
        self.write_m1_items("- [x] 옛 표기 — 왜: 테스트")
        code, out = run(self.root, "check")
        self.assertEqual(code, 1)
        self.assertIn("✅·🟡·⬜만", out)

    def test_done_item_needs_no_reason(self) -> None:
        # ✅는 끝난 항목이라 이유가 없어도 된다(경계: 남은 항목만 이유 필수)
        self.write_m1_items("- ✅ 끝난 항목")
        code, out = run(self.root, "check")
        self.assertEqual(code, 0, out)

    def test_check_fails_when_two_milestones_are_in_progress(self) -> None:
        roadmap = self.root / "docs" / "ROADMAP.md"
        roadmap.write_text(roadmap.read_text(encoding="utf-8").replace("| M2 | 후보 |", "| M2 | ▶ 진행 중 |"), encoding="utf-8")
        code, out = run(self.root, "check")
        self.assertEqual(code, 1)
        self.assertIn("진행 중인 마일스톤이 2개", out)

    def test_config_in_docs_folder_with_custom_paths_is_found(self) -> None:
        # 설정을 루트가 아닌 docs/ 아래에 두는 프로젝트(Windows는 대소문자를 가리지 않아 Docs/와 같은 경우)
        (self.root / "shine.config.json").unlink()
        config = {"project": "다른 게임", "roadmap": "docs/ROADMAP.md", "status": ".shine/status.json"}
        (self.root / "docs" / "shine.config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        code, out = run(self.root, "show")
        self.assertEqual(code, 0)
        self.assertIn("다른 게임", out)

    def test_status_commands_write_valid_json_and_show_them(self) -> None:
        run(self.root, "now", "할 일", "--why", "이유")
        run(self.root, "need", "add", "결정 A", "--how", "시안 열어 보기")
        run(self.root, "session", "s1", "--title", "세션", "--state", "needs_input", "--summary", "요약")
        for number in range(12):
            run(self.root, "log", f"변화 {number}")
        status = json.loads((self.root / ".shine" / "status.json").read_text(encoding="utf-8"))
        # 지난 기록은 버리지 않는다(패널에서 펼쳐 봄). show 글은 최신 SHOW_CHANGES개 + 남은 수만.
        self.assertEqual(len(status["changes"]), 12)
        self.assertEqual(status["changes"][0]["text"], "변화 11")
        _, out = run(self.root, "show")
        for expected in ("할 일", "왜: 이유", "☐ #1 결정 A", "확인: 시안 열어 보기", "세션: 세션에서 답을 기다립니다", "변화 11", "지난 기록 2개 더"):
            self.assertIn(expected, out)
        self.assertNotIn("변화 0", out)

    def needs(self) -> list[dict]:
        return json.loads((self.root / ".shine" / "status.json").read_text(encoding="utf-8"))["needsYou"]

    def test_need_add_numbers_items_and_keeps_how_and_detail(self) -> None:
        run(self.root, "need", "add", "첫째", "--how", "화면 보기", "--detail", "긴 설명")
        run(self.root, "need", "add", "둘째")
        run(self.root, "need", "add", "첫째")  # 같은 요약은 다시 넣지 않는다
        needs = self.needs()
        self.assertEqual([(n["id"], n["title"], n["checked"]) for n in needs], [(1, "첫째", False), (2, "둘째", False)])
        self.assertEqual((needs[0]["how"], needs[0]["detail"]), ("화면 보기", "긴 설명"))
        self.assertEqual(needs[0]["files"], [])
        self.assertRegex(needs[0]["added"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_need_add_reads_detail_file_and_keeps_files(self) -> None:
        note = self.root / "note.md"
        note.write_text("## 추천\n- A안\n", encoding="utf-8")
        code, _ = run(self.root, "need", "add", "시안 고르기", "--detail", "앞말", "--detail-file", str(note),
                      "--file", "QA/a.png", "--file", "QA/b/index.html#x")
        self.assertEqual(code, 0)
        need = self.needs()[0]
        self.assertEqual(need["detail"], "앞말\n\n## 추천\n- A안")
        self.assertEqual(need["files"], ["QA/a.png", "QA/b/index.html#x"])
        _, out = run(self.root, "show")
        self.assertIn("파일: QA/a.png", out)
        code, out = run(self.root, "need", "add", "없는 파일", "--detail-file", "없음.md")
        self.assertEqual(code, 1)

    def test_need_add_refuses_long_title(self) -> None:
        code, out = run(self.root, "need", "add", "가" * (shine.NEED_TITLE_MAX + 1))
        self.assertEqual(code, 1)
        self.assertIn("--detail", out)
        self.assertFalse((self.root / ".shine" / "status.json").exists())

    def test_need_check_uncheck_remove_and_clear_checked(self) -> None:
        for title in ("일", "이", "삼"):
            run(self.root, "need", "add", title)
        run(self.root, "need", "check", "1 3")
        self.assertEqual([n["checked"] for n in self.needs()], [True, False, True])
        _, out = run(self.root, "show")
        # 체크는 토글: 자리를 바꾸지 않고 번호 오름차순 그대로
        self.assertLess(out.index("☑ #1"), out.index("☐ #2"))
        self.assertLess(out.index("☐ #2"), out.index("☑ #3"))
        self.assertIn("남음 1 · 확인함 2", out)
        run(self.root, "need", "uncheck", "3")
        run(self.root, "need", "clear", "--checked")
        self.assertEqual([n["id"] for n in self.needs()], [2, 3])
        code, out = run(self.root, "need", "remove", "9")
        self.assertEqual(code, 1)
        run(self.root, "need", "remove", "2")
        run(self.root, "need", "add", "사")  # 번호는 남은 것 중 가장 큰 번호 다음
        self.assertEqual([n["id"] for n in self.needs()], [3, 4])

    def test_check_reports_old_string_needs(self) -> None:
        status_path = self.root / ".shine" / "status.json"
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps({"needsYou": ["옛 문장"]}, ensure_ascii=False), encoding="utf-8")
        code, out = run(self.root, "check")
        self.assertEqual(code, 1)
        self.assertIn("needsYou[0]", out)
        code, _ = run(self.root, "need", "add", "새 항목")
        self.assertEqual(code, 1)

    def test_change_history_is_capped_at_max(self) -> None:
        # 상한에 이미 찬 기록에 하나를 더하면 가장 오래된 것만 빠진다.
        status_path = self.root / ".shine" / "status.json"
        run(self.root, "log", "처음")
        status = json.loads(status_path.read_text(encoding="utf-8"))
        status["changes"] = [{"time": "", "text": f"옛 {n}"} for n in range(shine.MAX_CHANGES)]
        status_path.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
        run(self.root, "log", "새 기록")
        changes = json.loads(status_path.read_text(encoding="utf-8"))["changes"]
        self.assertEqual(len(changes), shine.MAX_CHANGES)
        self.assertEqual(changes[0]["text"], "새 기록")
        self.assertEqual(changes[-1]["text"], f"옛 {shine.MAX_CHANGES - 2}")

    def test_show_later_tab_lists_items(self) -> None:
        roadmap = self.root / "docs" / "ROADMAP.md"
        roadmap.write_text(roadmap.read_text(encoding="utf-8") + "- 나중 항목\n", encoding="utf-8")
        _, out = run(self.root, "show", "later")
        self.assertIn("○ 나중 항목", out)


class DoctorTests(unittest.TestCase):
    def test_doctor_passes_on_initialized_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run(root, "init")
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "doctor.py"), "--root", str(root)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("실패 0", result.stdout)

    def test_doctor_fails_when_roadmap_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run(root, "init")
            (root / "docs" / "ROADMAP.md").unlink()
            result = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "doctor.py"), "--root", str(root)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("로드맵 없음", result.stdout)


import skill_audit  # noqa: E402


def make_skill(base: Path, folder: str, name: str, description: str) -> None:
    (base / folder).mkdir(parents=True)
    body = "\n".join(["---", f"name: {name}", f"description: {description}", "---", f"본문 {folder}", ""])
    (base / folder / "SKILL.md").write_text(body, encoding="utf-8")


class SkillAuditTests(unittest.TestCase):
    def audit(self, root: Path, *args: str) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            skill_audit.main(["--root", str(root), *args])
        return out.getvalue()

    def test_reports_source_empty_folder_mismatch_and_duplicate_name(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skills = root / ".agents" / "skills"
            (root / "shine.config.json").write_text(json.dumps({"ownSkills": ["my-*"]}), encoding="utf-8")
            make_skill(skills, "my-plan", "my-plan", "plan milestones roadmap phases status")
            make_skill(skills, "my-plan-copy", "my-plan", "plan milestones roadmap phases status tracking")
            make_skill(skills, "other-tool", "other-name", "something unrelated entirely")
            (skills / "gstack-left").mkdir()
            (skills / "gstack-left" / "agents").mkdir()
            out = self.audit(root)
            self.assertIn("내 스킬: 2개", out)
            self.assertIn("gstack-left", out)
            self.assertIn("폴더 other-tool → name other-name", out)
            self.assertIn("my-plan ↔ my-plan-copy (같은 name)", out)

    def test_propose_ranks_overlapping_skill_first_and_prints_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skills = root / ".agents" / "skills"
            make_skill(skills, "roadmap-tool", "roadmap-tool", "milestone roadmap phase planning status")
            make_skill(skills, "qa-tool", "qa-tool", "play the game and find bugs")
            out = self.audit(root, "--propose", "roadmap milestone planning")
            first = next(line for line in out.splitlines() if line.startswith("- 0."))
            self.assertIn("roadmap-tool", first)
            self.assertIn("[전체 목록", out)


class EncodingTests(unittest.TestCase):
    def test_powershell_scripts_have_utf8_bom(self) -> None:
        # Windows PowerShell 5.1은 BOM 없는 UTF-8을 ANSI로 읽어 한글이 깨진다(2026-12-09 실제로 깨짐)
        for script in SKILL.rglob("*.ps1"):
            self.assertTrue(script.read_bytes().startswith(codecs.BOM_UTF8), f"{script.name}에 UTF-8 BOM이 없습니다")


if __name__ == "__main__":
    unittest.main()
