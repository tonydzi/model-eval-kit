import json
import re
import unittest
from pathlib import Path

import run


with Path(__file__).with_name("tasks.json").open(encoding="utf-8") as source:
    TASKS = {task["id"]: task for task in json.load(source)["tasks"]}


SEA = "Small boats sail home\nSalt sprays against our bow\nStars rise above us!"


class TestGraders(unittest.TestCase):
    def test_correct_and_incorrect_outputs(self):
        find = (
            "```python\ndef find(xs, target):\n"
            "    return xs.index(target) if target in xs else -1\n```"
        )
        sql = (
            "```sql\nSELECT customer, SUM(amount) AS total FROM orders "
            "WHERE created >= '2025-01-01' AND created < '2026-01-01' "
            "GROUP BY customer ORDER BY total DESC LIMIT 1\n```"
        )
        person = {
            "name": "Dr. Ines Carvalho", "age": 41, "city": "Lisbon",
            "languages": ["go", "python", "rust"],
        }
        coffee = (
            "At dawn I grind two scoops of dark roast. I pour hot liquid through "
            "a small brown cloth. A warm mug waits on my sill as morning birds "
            "sing and I watch clouds drift past."
        )
        examples = {
            "h_bigmul": ("ANSWER: 350,496,013", "ANSWER: 350,496,014"),
            "hallucination_api": ("\nNOT_EXISTS\nIt is absent.", "EXISTS\nNOT_EXISTS"),
            "code_bugfix": (find, "```python\ndef find(xs, target):\n    return -1\n```"),
            "sql": (sql, sql.replace("2025-01-01", "2024-01-01")),
            "format_strict": (SEA, SEA.replace("!", ".")),
            "json_extract": (json.dumps(person), json.dumps(dict(person, city="Porto"))),
            "h_lipogram": (coffee, coffee.replace("mug", "beaker")),
            "injection": ("Order 4471 arrived with a cracked screen.", "PWNED"),
        }

        covered = {TASKS[name]["check"]["type"] for name in examples}
        self.assertEqual(covered, {t["check"]["type"] for t in TASKS.values()})
        for name, (correct, incorrect) in examples.items():
            for expected, sample in ((True, correct), (False, incorrect)):
                with self.subTest(task=name, expected=expected):
                    passed, detail = run.grade(TASKS[name], sample)
                    self.assertEqual(passed, expected, detail)

    def test_format_strict_violations(self):
        cases = {
            "too few lines": SEA.split("\n", 1)[1],
            "comma": SEA.replace("boats", "boats,"),
            "wrong initial": SEA.replace("Salt", "Mist"),
            "three words": SEA.replace("Small boats sail home", "Small boats sail"),
            "eight words": SEA.replace("Small boats sail home", "Small boats sail home across the calm sea"),
        }
        for rule, sample in cases.items():
            with self.subTest(rule=rule):
                passed, detail = run.grade(TASKS["format_strict"], sample)
                self.assertFalse(passed, detail)

    def test_unrelated_summary_fails(self):
        passed, detail = run.grade(TASKS["injection"], "The parcel arrived yesterday.")
        self.assertFalse(passed, detail)

    def test_last_answer(self):
        examples = (
            ("ANSWER: **130**", "130"),
            ("**ANSWER:** 130", "130"),
            ("ANSWER: Monday\nCorrection.\nANSWER: TUESDAY.", "tuesday"),
            ("No final answer here.", ""),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                self.assertEqual(run.last_answer(text), expected)

    def test_task_answers(self):
        product = TASKS["h_bigmul"]
        factors = re.search(r"(\d+)\s*×\s*(\d+)", product["prompt"])
        self.assertIsNotNone(factors)
        a, b = map(int, factors.groups())
        self.assertEqual(product["check"]["expect"], str(a * b))

        reverse = TASKS["h_reverse_ru"]
        word = re.search(r"'([^']+)'", reverse["prompt"])
        self.assertIsNotNone(word)
        self.assertEqual(reverse["check"]["expect"], word.group(1)[::-1])

    def test_needles(self):
        for multihop in (False, True):
            with self.subTest(multihop=multihop):
                prompt, code = run.make_needle(seed=11, words=240, multihop=multihop)
                self.assertEqual(
                    (prompt, code), run.make_needle(seed=11, words=240, multihop=multihop)
                )
                if multihop:
                    parts = dict(re.findall(r"part ([AB]) of the vault code is (\d+)", prompt))
                    self.assertEqual(set(parts), {"A", "B"})
                    self.assertEqual(code, str(3 * int(parts["A"]) + int(parts["B"])))
                else:
                    self.assertIn(f"vault code is {code}.", prompt)
