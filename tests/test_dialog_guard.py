import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dialog_guard as guard


class FakeWindows:
    def __init__(self, title=guard.TITLE, exe="Unity.exe", labels=("Moving a to b", "Try Again", "Force Quit", "Cancel")):
        self.title, self.name, self.labels, self.pressed = title, exe, labels, []

    def top(self): return [1]
    def children(self, hwnd): return [10 + i for i in range(len(self.labels))]
    def text(self, hwnd): return self.title if hwnd == 1 else self.labels[hwnd - 10]
    def exe(self, hwnd): return self.name
    def press(self, hwnd): self.pressed.append(self.text(hwnd))


class DialogGuardTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(guard, "log")
        self.log = patch.start()
        self.addCleanup(patch.stop)

    def test_presses_only_try_again(self):
        win = FakeWindows()
        self.assertEqual(1, guard.sweep(win, [], 0.0))
        self.assertEqual(["Try Again"], win.pressed)

    def test_leaves_other_dialogs_and_programs(self):
        for win in (FakeWindows(title="Scene(s) Have Been Modified"), FakeWindows(exe="notepad.exe"),
                    FakeWindows(labels=("Force Quit", "Cancel"))):
            guard.sweep(win, [], 0.0)
            self.assertEqual([], win.pressed)

    def test_stops_after_limit_and_logs_once(self):
        win, times = FakeWindows(), []
        for second in range(guard.MAX_TRIES + 5):
            guard.sweep(win, times, float(second))
        self.assertEqual(guard.MAX_TRIES, len(win.pressed))
        asks = [c for c in self.log.call_args_list if "사람 확인" in c.args[0]]
        self.assertEqual(1, len(asks))


if __name__ == "__main__":
    unittest.main()
