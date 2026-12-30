import json
import unittest

from bench.build_tasks import CATEGORIES, OUT, build, dumps
from bench.grader import grade, simplified_chars

ROWS = [json.loads(line) for line in OUT.read_text(encoding="utf-8").splitlines()]


class TaskSetTest(unittest.TestCase):
    def test_shape(self):
        self.assertEqual(len(ROWS), 100)
        for cat in CATEGORIES:
            self.assertEqual(sum(r["category"] == cat for r in ROWS), 20, cat)
        self.assertEqual(len({r["id"] for r in ROWS}), 100)
        self.assertEqual(len({r["prompt"] for r in ROWS}), 100)

    def test_file_matches_generator(self):
        self.assertEqual(OUT.read_text(encoding="utf-8"), dumps(build()))

    def test_reference_answers_all_pass(self):
        for r in ROWS:
            self.assertTrue(grade(r["grader"], r["answer"])["passed"], r["id"])

    def test_wrong_answers_all_fail(self):
        for r in ROWS:
            self.assertGreaterEqual(len(r["wrong_answers"]), 2, r["id"])
            for w in r["wrong_answers"]:
                self.assertFalse(grade(r["grader"], w)["passed"], f"{r['id']} {w!r}")

    def test_prompts_are_traditional(self):
        for r in ROWS:
            self.assertEqual(simplified_chars(r["prompt"] + r["system"]), [], r["id"])

    def test_numeric_answers_recompute(self):
        for r in ROWS:
            if r["grader"]["type"] == "number":
                value = eval(r["verify"], {"__builtins__": {}}, {"min": min, "max": max})  # noqa: S307
                self.assertAlmostEqual(value, r["grader"]["value"], places=3, msg=r["id"])


class GraderEdgeTest(unittest.TestCase):
    def test_number(self):
        g = {"type": "number", "value": 1200}
        self.assertTrue(grade(g, "**答案：1,200 元**")["passed"])
        self.assertFalse(grade(g, "答案：1200 或 1300")["passed"])
        self.assertFalse(grade(g, "1200")["format_ok"])

    def test_tool_types_and_extra_args(self):
        g = {"type": "tool_calls", "calls": [{"name": "f", "args": {"a": {"number": 5}}}]}
        self.assertTrue(grade(g, '```json\n{"tool_calls":[{"name":"f","arguments":{"a":5}}]}\n```')["passed"])
        self.assertFalse(grade(g, '{"tool_calls":[{"name":"f","arguments":{"a":"5"}}]}')["passed"])
        self.assertFalse(grade(g, '{"tool_calls":[{"name":"f","arguments":{"a":5,"b":1}}]}')["passed"])
        self.assertFalse(grade(g, '好的 {"tool_calls":[{"name":"f","arguments":{"a":5}}]}')["passed"])


if __name__ == "__main__":
    unittest.main()
