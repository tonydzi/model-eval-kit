import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RUNNER = Path(__file__).resolve().parents[1] / "skills" / "model-eval"


class TestEncoding(unittest.TestCase):
    def test_utf8_prompts_and_reports_in_a_non_utf8_locale(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for filename in ("run.py", "tasks.json"):
                shutil.copy(RUNNER / filename, root / filename)
            tasks = json.loads((root / "tasks.json").read_text(encoding="utf-8"))["tasks"]
            selected = {"h_bigmul", "h_triples", "h_palindromes", "h_reverse_ru", "code_bugfix"}
            answers = {}
            expected = {}
            for task in tasks:
                if task["id"] not in selected:
                    continue
                if task["id"] == "code_bugfix":
                    answer = ('```python\ndef find(xs, target):\n    """Индекс."""\n'
                              '    return xs.index(target) if target in xs else -1\n```')
                else:
                    answer = "ANSWER: " + task["check"]["expect"]
                answers[task["prompt"]] = expected[task["id"]] = answer

            answer_file = root / "answers.json"
            answer_file.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
            provider = ("import json, sys\n"
                        "with open(sys.argv[1], encoding='utf-8') as f:\n"
                        "    print(json.load(f)[sys.stdin.read()])")
            # A UTF-8 comment is valid in a model configuration.
            models = {"_comment": "Проверка", "local": {"type": "cli",
                      "argv": [sys.executable, "-c", provider, str(answer_file)]}}
            (root / "models.json").write_text(json.dumps(models, ensure_ascii=False), encoding="utf-8")
            env = {**os.environ, "LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0",
                   "PYTHONIOENCODING": "ascii"}
            result = subprocess.run(
                [sys.executable, str(root / "run.py"), "--only", "local", "--tasks",
                 ",".join(sorted(selected))],
                env=env, capture_output=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            (outdir,) = (root / "results").iterdir()
            rows = json.loads((outdir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual({r["task"]: r["answer"] for r in rows}, expected)
            self.assertTrue(all(r["pass"] for r in rows), rows)
            summary = (outdir / "summary.md").read_text(encoding="utf-8")
            self.assertIn("5/5", summary)
            self.assertIn("✅", summary)
            self.assertIn(summary, result.stdout.decode("utf-8").replace("\r\n", "\n"))
