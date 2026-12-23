"""패널 설치본이 복사본이거나 세션마다 프로그램을 띄우는 연결이 있으면 doctor가 실패로 알리는지 확인한다."""
import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import doctor  # noqa: E402


class GuardHooks(unittest.TestCase):
    def check(self, text):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        (home / ".claude").mkdir()
        (home / ".claude" / "settings.json").write_text(text, encoding="utf-8")
        report = doctor.Report()
        with mock.patch.object(doctor.Path, "home", return_value=home), contextlib.redirect_stdout(io.StringIO()) as out:
            doctor.check_language_guard(report)
        return out.getvalue()

    def test_language_guard_is_found_by_its_script_name(self):
        self.assertIn("통과", self.check('{"command": "python C:/x/guard/language_guard.py check --lang ko"}'))
        self.assertIn("경고", self.check("{}"))

    def check_long(self, user_text, project_text=None):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        for folder, text in ((home, user_text), (home / "project", project_text)):
            if text is not None:
                (folder / ".claude").mkdir(parents=True)
                (folder / ".claude" / "settings.json").write_text(text, encoding="utf-8")
        report = doctor.Report()
        with mock.patch.object(doctor.Path, "home", return_value=home), contextlib.redirect_stdout(io.StringIO()) as out:
            doctor.check_long_result_guard(report, home / "project")
        return out.getvalue(), report.failed

    def test_long_result_guard_is_found_in_user_or_project_settings(self):
        hook = '{"hooks": {"PostToolUse": [{"command": "python C:/x/guard/long_result_guard.py"}]}}'
        self.assertIn("통과", self.check_long(hook)[0])
        self.assertIn("프로젝트", self.check_long("{}", hook)[0])
        missing, failed = self.check_long("{}", "{}")
        self.assertIn("경고", missing)
        self.assertIn("9장", missing)
        self.assertEqual(failed, 0, "없어도 실패는 아님(권장)")
        self.assertIn("경고", self.check_long(None)[0], "설정 파일이 없어도 죽지 않음")


class PaneCopies(unittest.TestCase):
    def setUp(self):
        self.mods = Path(tempfile.mkdtemp())
        self.target = self.mods / "session" / "dragon-shine-planning-pane"
        self.target.parent.mkdir()

    def tearDown(self):
        if self.target.is_symlink() or (sys.platform == "win32" and self.target.is_junction()):
            self.target.unlink() if self.target.is_symlink() else self.target.rmdir()
        shutil.rmtree(self.mods)

    def check(self):
        report = doctor.Report()
        doctor.check_pane_copies(report, self.mods)
        return report.failed

    def test_copy_fails(self):
        shutil.copytree(ROOT / "pane", self.target)
        self.assertEqual(self.check(), 1)

    def link(self, source: Path) -> None:
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.target), str(source)], check=True, capture_output=True)
        else:
            self.target.symlink_to(source)

    def test_link_passes(self):
        self.link(ROOT / "pane")
        self.assertEqual(self.check(), 0)

    def test_link_to_another_checkout_of_the_tool_passes(self):
        other = self.mods / "other-checkout"
        (other / "pane").mkdir(parents=True)
        (other / "scripts").mkdir()
        (other / "scripts" / "shine.py").write_text("", encoding="utf-8")
        self.link(other / "pane")
        self.assertEqual(self.check(), 0, "워크트리에서 돌려도 본체 폴더의 pane 연결은 연결이다")


class SessionPrograms(unittest.TestCase):
    def check(self, text=None):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as out:
            if text is not None:
                (Path(folder) / ".mcp.json").write_text(text, encoding="utf-8")
            report = doctor.Report()
            doctor.check_session_programs(report, Path(folder))
        return report.failed, out.getvalue()

    def test_command_fails_with_names_but_never_shows_values(self):
        failed, out = self.check('{"mcpServers": {"그림": {"command": "npx", "args": ["--key=비밀1"], "env": {"KEY": "비밀2"}},'
                                 ' "문서": {"url": "https://a.test/비밀3", "headers": {"Authorization": "비밀4"}}}}')
        self.assertEqual(failed, 1)
        self.assertIn("그림", out)
        self.assertIn("url", out)
        self.assertNotIn("문서", out)
        self.assertNotIn("비밀", out)

    def test_url_only_or_no_file_passes(self):
        self.assertEqual(self.check('{"mcpServers": {"문서": {"url": "https://a.test"}}}')[0], 0)
        self.assertEqual(self.check()[0], 0)

    def test_broken_file_is_reported(self):
        for text in ('{"mcpServers": {"KEY": "비밀"', '[]', '{"mcpServers": ["비밀"]}', '{"mcpServers": {"그림": "비밀"}}'):
            failed, out = self.check(text)
            self.assertEqual(failed, 1, text)
            self.assertNotIn("비밀", out)


if __name__ == "__main__":
    unittest.main()
