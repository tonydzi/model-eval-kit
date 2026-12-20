import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SKILL = Path(__file__).resolve().parents[1] / "skills" / "model-eval"
spec = importlib.util.spec_from_file_location("model_eval", SKILL / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@unittest.skipUnless(os.name == "nt", "Windows process creation and PATH lookup")
class TestWindowsCli(unittest.TestCase):
    def test_discovered_cmd_preset_reads_its_prompt(self):
        with tempfile.TemporaryDirectory(prefix="model eval café ") as directory:
            root = Path(directory)
            for filename in ("run.py", "tasks.json"):
                shutil.copy(SKILL / filename, root / filename)
            (root / "claude.cmd").write_bytes(
                b'@"%MODEL_EVAL_TEST_PYTHON%" "%~dp0provider.py" %*\r\n'
            )
            (root / "provider.py").write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "Path(__file__).with_suffix('.json').write_text("
                "json.dumps([sys.argv[1:], sys.stdin.read()]), encoding='utf-8')\n"
                "print('ANSWER: 130')\n",
                encoding="utf-8",
            )
            env = {**os.environ, "PATH": directory, "PATHEXT": ".EXE;.CMD",
                   "MODEL_EVAL_TEST_PYTHON": sys.executable}
            cli = [sys.executable, "-X", "utf8", str(root / "run.py"), "--only", "claude"]
            listed = subprocess.run(cli + ["--list"], env=env, capture_output=True,
                                    encoding="utf-8", check=True, timeout=30)
            self.assertIn("models found: claude", listed.stdout)
            subprocess.run(cli + ["--tasks", "math_count"], env=env, capture_output=True,
                           encoding="utf-8", check=True, timeout=30)
            (results,) = root.glob("results/*/results.json")
            (row,) = json.loads(results.read_text(encoding="utf-8"))
            self.assertTrue(row["pass"], row)
            tasks = json.loads((root / "tasks.json").read_text(encoding="utf-8"))["tasks"]
            prompt = next(task["prompt"] for task in tasks if task["id"] == "math_count")
            received = json.loads((root / "provider.json").read_text(encoding="utf-8"))
            self.assertEqual(received, [["-p", "--output-format", "text"], prompt])

    def test_batch_presets_reject_prompt_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            for name, suffix in (("opencode", ".CMD"), ("cursor", ".bat")):
                with self.subTest(name=name):
                    preset = runner.CLI_PRESETS[name]
                    (Path(directory) / (preset["bin"] + suffix)).touch()
                    model = {"type": "cli", "argv": preset["argv"], "env": {"PATH": directory}}
                    with patch("subprocess.run") as launch:
                        with self.assertRaisesRegex(ValueError, "batch.*stdin"):
                            runner.call(model, "short prompt")
                        launch.assert_not_called()

    def test_long_prompt_argument_points_to_stdin(self):
        model = {"type": "cli", "argv": [sys.executable, "-c", "print('unused')", "{prompt}"]}
        with self.assertRaisesRegex(ValueError, "prompt too long.*stdin"):
            runner.call(model, "word " * 8000)

    def test_long_prompt_through_stdin(self):
        model = {"type": "cli", "argv": [sys.executable, "-c", "import sys; print(len(sys.stdin.read()))"]}
        answer, _ = runner.call(model, "word " * 8000)
        self.assertEqual(answer, "40000")
