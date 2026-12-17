import datetime
import importlib.util
import json
import os
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("token_report", os.path.join(os.path.dirname(__file__), "..", "scripts", "token_report.py"))
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


def use(new=0, again=0, out=0):
    return {"cache_creation_input_tokens": new, "cache_read_input_tokens": again, "input_tokens": 0, "output_tokens": out}


class TokenReportTests(unittest.TestCase):
    def test_each_request_is_filed_under_its_cause(self):
        why, floors, sizes = report.weigh([use(100), use(10, 100, 2), use(60, 10), use(100, 10)])
        self.assertEqual(200, why["세션 시작"])
        self.assertEqual(20, why["도구 결과·그림·메시지"])
        self.assertEqual(120, why["압축 직후 다시 쓰기"])
        self.assertEqual(200, why["캐시 깨짐"])
        self.assertEqual(10, why["출력"])
        self.assertEqual([70], floors)
        self.assertEqual(4, len(sizes))

    def test_reads_only_new_lines_and_counts_long_results_once(self):
        def line(at, kind, content, **more):
            return json.dumps({"timestamp": at, "type": kind, "message": {"content": content, **more}}, ensure_ascii=False)
        long = [{"type": "tool_result", "content": "가" * (report.LONG + 1)}]
        picture = [{"type": "tool_result", "content": [{"type": "image"}]}]
        rows = [line("2026-01-01T00:00:00Z", "user", long), line("2026-01-02T00:00:00Z", "user", long),
                line("2026-01-02T00:00:00Z", "user", picture), line("2026-01-02T00:00:00Z", "user", "<cross-session-message>"),
                line("2026-01-02T00:00:00Z", "assistant", [], id="a", usage=use(1)), line("2026-01-02T00:00:01Z", "assistant", [], id="a", usage=use(2))]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(rows))
            _, usages, seen = report.read(path, report.stamp("2026-01-01T12:00:00Z"))
        self.assertEqual([use(2)], usages)
        self.assertEqual((1, 1, 1), (seen["긴 결과"], seen["그림"], seen["세션 메시지"]))


    def test_counts_tools_per_request_and_results_over_the_rule(self):
        def line(kind, content, **more):
            return json.dumps({"timestamp": "2026-01-02T00:00:00Z", "type": kind, "message": {"content": content, **more}})
        tool = [{"type": "tool_use", "name": "x"}]
        rows = [line("assistant", tool, id="a", usage=use(1)), line("assistant", tool, id="a", usage=use(1)),
                line("user", [{"type": "tool_result", "content": "a" * (report.RULE + 1)}]),
                line("user", [{"type": "tool_result", "content": "a" * report.RULE}])]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(rows))
            _, usages, seen = report.read(path, 0)
        self.assertEqual((1, 2, 2, 1), (len(usages), seen["도구"], seen["결과"], seen["규칙 넘김"]))
        at = datetime.datetime(2026, 1, 2)
        cells = report.day_row(at, at, len(usages), report.weigh(usages)[0], seen).split(",")
        self.assertEqual((16, "2026-01-02", "2.0", "50%"), (len(cells), cells[0], cells[12], cells[13]))


if __name__ == "__main__":
    unittest.main()
