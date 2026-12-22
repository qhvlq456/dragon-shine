import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "guard"))
import install_process_guard  # noqa: E402
import process_guard  # noqa: E402


def blocked(command, cwd=""):
    return bool(process_guard.violation({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}))


def process(id_, parent, name, age, command=""):
    return {"id": id_, "parent": parent, "name": name, "age": age, "command": command}


class CountedTests(unittest.TestCase):
    """CPU가 높을 때 수를 세는 프로그램: 공용은 여기, 프로젝트마다 다른 것은 그 프로젝트 설정에서."""

    def counted(self, config_text, where="docs/shine.config.json"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        if config_text is not None:
            (root / where).parent.mkdir(parents=True, exist_ok=True)
            (root / where).write_text(config_text, encoding="utf-8")
        deep = root / "Assets" / "Scripts"
        deep.mkdir(parents=True)
        return process_guard.project_counted(deep)

    def test_no_personal_program_names_in_the_guard(self):
        self.assertEqual([name for name, _ in process_guard.COUNTED],
                         ["unity_mcp", "unity_editor", "import_worker", "claude_code", "dotnet", "python"])

    def test_project_config_adds_what_to_count(self):
        counted = self.counted('{"guard": {"counted": {"tool_host": {"names": ["Host.exe", "py.exe"], "command": "my-tool"}}}}')
        processes = [process(1, 0, "host.exe", 1, "host my-tool --serve"), process(2, 0, "py.exe", 1, "py other"),
                     process(3, 0, "else.exe", 1, "my-tool"), process(4, 0, "py.exe", 1, None)]
        self.assertEqual(process_guard.count_text(processes, counted), "tool_host=1")

    def test_missing_or_broken_config_counts_nothing_more(self):
        for text in (None, "{}", "{ 깨짐", '{"guard": {"counted": ["a"]}}', '{"guard": {"counted": {"a": "b"}}}', '{"guard": 3}'):
            self.assertEqual(self.counted(text), (), text)


class CheckTests(unittest.TestCase):
    def test_blocks_endless_wait(self):
        for command in ("read -t 5 < <(tail -f /dev/null)", "tail -f /dev/null", "ls; tail -F /dev/null",
                        "tail -n 0 -f /dev/null", "sleep infinity", "echo a\n tail --follow /dev/null",
                        "bash -c 'tail -f /dev/null'"):
            self.assertTrue(blocked(command), command)

    def test_allows_normal(self):
        for command in ("grep -rn 'tail -f /dev/null' docs", "git log | tail -5", "timeout 5 tail -f /dev/null",
                        "ls > /dev/null", "git commit -m 'tail -f /dev/null 금지'", "sleep 3"):
            self.assertFalse(blocked(command), command)

    def test_blocks_script_that_waits(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "build.sh").write_text("w(){ read -t $1 < <(tail -f /dev/null); }\n", encoding="utf-8")
            self.assertTrue(blocked(". build.sh", folder))
            Path(folder, "build.sh").write_text("echo ok\n", encoding="utf-8")
            self.assertFalse(blocked(". build.sh", folder))

    def test_write_checks_only_scripts(self):
        for path, expected in (("a.sh", True), ("a.md", False)):
            event = {"tool_name": "Write", "tool_input": {"file_path": path, "content": "tail -f /dev/null"}}
            self.assertEqual(expected, bool(process_guard.violation(event)))


class CleanTests(unittest.TestCase):
    def test_targets_only_unused(self):
        wrapper = "bash -c __CLAUDE_CC_COMMAND_TEXT"
        rows = [process(1, 0, "claude.exe", 500),
                process(2, 1, "bash.exe", 400, wrapper),          # 살아 있는 세션의 자식
                process(3, 99, "bash.exe", 400, wrapper),         # 버려진 것
                process(4, 99, "bash.exe", 5, wrapper),           # 방금 것
                process(5, 99, "bash.exe", 400, wrapper),         # 아직 일하는 자식이 있음
                process(6, 5, "unity.exe", 400),
                process(7, 99, "bash.exe", 400, "bash --login"),  # 사용자가 연 것
                process(8, 99, "tail.exe", 60, "tail.exe -f /dev/null"),
                process(9, 99, "tail.exe", 60, "tail.exe -f game.log"),
                process(10, 99, "conhost.exe", 400)]
        self.assertEqual([3, 8], [p["id"] for p in process_guard.targets(rows)])


class InstallTests(unittest.TestCase):
    def test_idempotent_and_keeps_others(self):
        other = {"hooks": [{"type": "command", "command": "other"}]}
        once = install_process_guard.apply({"hooks": {"Stop": [other]}}, False)
        twice = install_process_guard.apply(once, False)
        self.assertEqual(2, len(twice["hooks"]["Stop"]))
        self.assertEqual(["PreToolUse", "Stop"], install_process_guard.installed(twice))
        self.assertEqual({"hooks": {"Stop": [other]}}, install_process_guard.apply(twice, True))


if __name__ == "__main__":
    unittest.main()
