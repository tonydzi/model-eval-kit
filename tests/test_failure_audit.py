import runpy
import unittest
from pathlib import Path


runner = runpy.run_path(str(Path(__file__).resolve().parents[1] / "skills/model-eval/run.py"))


def row(model, passed=False, error=None):
    return dict(model=model, task="count", answer="raw | answer\nsecond line", error=error,
                **{"pass": passed})


class FailureAuditTest(unittest.TestCase):
    def test_samples_and_warning(self):
        rows = [row("a"), row("b"), row("c"), row("a")]
        text = runner["failure_audit"](rows, ["a", "b", "c"], ["count"])
        self.assertEqual(text.count("raw | answer"), 3)
        self.assertIn("    second line", text)
        self.assertIn("SCORER WARNING", text)
        self.assertIn("count", text)

    def test_no_false_alarm(self):
        for last in (row("a"), row("c", True), row("c", error="timeout")):
            text = runner["failure_audit"]([row("a"), row("b"), last], ["a", "b", "c"], ["count"])
            self.assertNotIn("SCORER WARNING", text)
        self.assertEqual(runner["failure_audit"]([row("a", True)], ["a"], ["count"]), "")
