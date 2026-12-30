from __future__ import annotations

import json
import time
import unittest
from unittest import mock

from batching import cut
from tests.needs import tools_only
from tests.sample import RETURN, ZERO, Sample, ran

START = 0x02184B40


@tools_only
class Commands(unittest.TestCase):
    def setUp(self) -> None:
        sample = self.sample = Sample(self)
        for rank in range(2):
            sample.function("overlay1", START + 8 * rank, words=[ZERO, RETURN], body="same")
        sample.function("overlay1", START + 16)
        sample.plant_tree({"overlay1": [("one", START)]}, {"include/game.h": "int one(void);\n"})
        blank = mock.patch.object(cut.cut_of, "__defaults__", (sample.pilot,))
        blank.start()
        self.addCleanup(blank.stop)
        self.map = ["--map", str(sample.map), "--images", str(sample.images)]
        self.whole = [*self.map, "--tree", str(sample.tree), "--bench", str(sample.script())]
        self.name = f"overlay1-{START:#010x}"

    def test_batches_writes_the_same_bytes_twice(self) -> None:
        out = self.sample.root / "plan.json"
        code, text, _ = ran("batches", *self.map, "--json", "--out", str(out))
        self.assertEqual((code, text), (0, out.read_text()))
        self.assertEqual(ran("batches", *self.map, "--json")[1], text)
        self.assertNotIn(str(self.sample.root), text)
        plan = json.loads(text)
        self.assertEqual(plan["totals"]["total"]["functions"], 3)
        self.assertEqual(plan["batches"][0]["functions"][1]["repeats"], {"module": "overlay1", "address": f"{START:#010x}"})

    def test_a_batch_is_created_then_taken_again(self) -> None:
        at = ["--at", str(self.sample.root / "work")]
        code, text, _ = ran("batch", self.name, *at, *self.whole)
        self.assertEqual(code, 0)
        self.assertIn("total: 3 pages", text)
        code, text, _ = ran("batch", self.name, *at, *self.whole, "--resume", "--json")
        self.assertEqual((code, len(json.loads(text)["missing"])), (1, 3))
        code, _, errors = ran("batch", self.name, *at, *self.whole)
        self.assertEqual(code, 1)
        self.assertIn("already there", errors)

    def test_status_and_pick_answer_in_both_forms(self) -> None:
        code, text, _ = ran("status", *self.whole)
        self.assertEqual(code, 0)
        self.assertIn("1 batches are free", text)
        self.assertEqual(json.loads(ran("status", *self.whole, "--json")[1])["modules"]["overlay1"]["located"], 3)
        self.sample.write("tree/battle/one.c", "int one(void);\nint one(void)\n{\n\treturn 1;\n}\n")
        code, text, _ = ran("status", *self.whole)
        self.assertEqual(code, 1)
        self.assertIn(f"held: overlay1 {START:#010x} one: no evidence", text)
        pick = ["pick", "overlay1", f"{START:#010x}", *self.map, "--tree", str(self.sample.tree)]
        self.assertIn("the bodies are the same", ran(*pick)[1])
        self.assertEqual(len(json.loads(ran(*pick, "--json")[1])["functions"]), 2)

    def test_a_function_that_nobody_asked_for_is_not_called_proved(self) -> None:
        sample, rows = self.sample, [(name, START + 8 * rank) for rank, name in enumerate(("one", "two", "three"))]
        sample.plant_tree({"overlay1": rows}, {"include/game.h": "".join(f"int {name}(void);\n" for name, _ in rows)})
        whole = [*self.whole[:-1], str(sample.script(verdicts={"two real": "DIVERGES"}))]
        again = ["batch", self.name, "--at", str(sample.root / "work"), *whole]
        self.assertEqual(ran(*again)[0], 0)
        for name, _ in rows:
            sample.write(f"work/tree/battle/{name}.c", f'#include "game.h"\nint {name}(void)\n{{\n\treturn 1;\n}}\n')
        code, text, _ = ran(*again, "--resume", "--only", "one", "--json")
        causes = {row["name"]: row["cause"] for row in json.loads(text)["missing"]}
        self.assertEqual((code, causes), (1, dict.fromkeys(("two", "three"), "not asked for, so not judged")))
        code, text, _ = ran(*again, "--resume")
        self.assertEqual(code, 1)
        self.assertIn("two: real DIVERGES", text)

    def test_every_reason_of_a_verdict_is_counted_and_written(self) -> None:
        at, body = ["--at", str(self.sample.root / "work")], '#include "game.h"\nint one(void)\n{\n\treturn 1;\n}\n'
        self.assertEqual(ran("batch", self.name, *at, *self.whole)[0], 0)
        self.sample.write("work/tree/battle/one.c", body)
        for count, last, more in ((1, 1, ""), (6, 6, ""), (12, 12, ""), (15, 12, "; and 3 more")):
            reasons = [f"never seen: case {rank}" for rank in range(1, count + 1)]
            rule = {"name": "one", "path": "battle/one.c", "in": "return 1", "verdict": "PARTIAL", "reasons": reasons}
            whole = [*self.whole[:-1], str(self.sample.script(rules=[rule]))]
            with self.subTest(count):
                told = f"one: real PARTIAL, {count} reason{'s' if count > 1 else ''}: {'; '.join(reasons[:last])}{more}\n"
                self.assertIn(told, ran("batch", self.name, *at, *whole, "--resume")[1])
                rows = json.loads(ran("batch", self.name, *at, *whole, "--resume", "--json")[1])["missing"]
                self.assertEqual([row["reasons"] for row in rows if row["cause"].startswith("real PARTIAL")], [reasons])

    def test_the_time_given_holds_the_whole_command(self) -> None:
        sample, at = self.sample, ["--at", str(self.sample.root / "work")]
        self.assertEqual(ran("batch", self.name, *at, *self.whole)[0], 0)
        apart = ["--copy", str(sample.root / "copy"), "--answer", str(sample.root / "answer.json")]
        for action, within, words in (
            ("check", "10", ["batch", self.name, *at, *self.whole[:6], "--resume"]), ("check", "40", ["trap", *at, *self.map, *apart]),
        ):
            bench = str(sample.script(sleeps={action: 110}))
            started = time.monotonic()
            code, _, errors = ran(*words, "--bench", bench, "--within", within)
            with self.subTest(words[0]):
                self.assertLess(time.monotonic() - started, 100)
                self.assertEqual(code, 1)
                self.assertIn("the time is over, give the same command again to go on", errors)

    def test_a_trap_asks_for_the_time_that_it_keeps(self) -> None:
        apart = ["--copy", str(self.sample.root / "copy"), "--answer", str(self.sample.root / "answer.json")]
        for within in ("10", "39.9", "236"):
            with self.subTest(within):
                code, _, errors = ran("trap", "--at", "work", *self.map, *apart, "--within", within)
                self.assertEqual(code, 2)
                self.assertIn("argument --within: from 40 to 235 seconds", errors)

    def test_a_place_that_cannot_be_written_is_told(self) -> None:
        self.sample.write("file", "")
        inside = str(self.sample.root / "file/plan")
        for words in (["batches", *self.map, "--out", inside], ["batch", self.name, "--at", inside, *self.whole]):
            with self.subTest(words[0]):
                code, _, errors = ran(*words)
                self.assertEqual(code, 1)
                self.assertRegex(errors, "^error: .*(Not a directory|File exists)")

    def test_a_function_that_nothing_repeats_has_no_model(self) -> None:
        code, _, errors = ran("pick", "overlay1", f"{START + 16:#010x}", *self.map, "--tree", str(self.sample.tree))
        self.assertEqual(code, 1)
        self.assertIn("is not repeated", errors)

    def test_wrong_words_give_two(self) -> None:
        at = ["--at", str(self.sample.root / "work")]
        for words in (
            [], ["cut"], ["batches", "--order", "none"], ["pick", "overlay1", "2184b40"],
            ["pick", "overlay1", "0x02184b44", *self.whole[:6]], ["batch", "x", *at, *self.whole, "--within", "900"],
            ["status", *self.whole[:6], "--bench", "none.py"],
            ["status", *self.whole, "--within", "60"], ["batch", self.name, *at, *self.whole, "--within", "60"],
        ):
            with self.subTest(words):
                self.assertEqual(ran(*words)[0], 2)
        code, _, errors = ran("batch", "none", *at, *self.whole)
        self.assertEqual(code, 1)
        self.assertIn("no batch is named none", errors)
