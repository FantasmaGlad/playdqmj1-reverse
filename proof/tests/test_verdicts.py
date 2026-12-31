from __future__ import annotations

import unittest
from pathlib import Path

from tests.corpus import PAIRS
from tests.needs import bench_only
from tests.verdicts import EQUAL, LIMITS, MODES, REFUSED, SEEN_IN_NO_MODE, VERDICTS

try:
    from bench.keys import RULES
except ModuleNotFoundError:
    RULES = 0

GUIDE = Path(__file__).resolve().parents[2] / "docs/CONTRIBUTING.md"


class Verdicts(unittest.TestCase):
    def test_each_line_names_one_pair_and_differs_from_a_refusal(self) -> None:
        names = [pair.name for pair in PAIRS]
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(VERDICTS.keys(), set(names))
        for name, told in VERDICTS.items():
            with self.subTest(name=name):
                self.assertEqual(len(told), len(MODES))
                self.assertNotEqual(told, REFUSED)

    def test_each_mode_that_is_blind_has_a_limit_of_the_guide(self) -> None:
        guide = " ".join(GUIDE.read_text().split())
        self.assertEqual(LIMITS.keys(), {name for name, told in VERDICTS.items() if EQUAL in told})
        for name, (reason, limit) in LIMITS.items():
            with self.subTest(name=name):
                self.assertTrue(reason)
                self.assertIn(limit, guide)

    @bench_only
    def test_the_guide_tells_the_rules_of_the_keys(self) -> None:
        guide = GUIDE.read_text()
        self.assertIn(f"Under {RULES}, ", guide)
        self.assertIn(f"A proof made under {RULES - 1} is made again.", guide)

    def test_every_other_wrong_function_is_refused_in_a_mode(self) -> None:
        self.assertEqual(SEEN_IN_NO_MODE, tuple(name for name, told in VERDICTS.items() if set(told) == {EQUAL}))


if __name__ == "__main__":
    unittest.main()
