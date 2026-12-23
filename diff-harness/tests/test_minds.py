import struct
import unittest
from types import SimpleNamespace

from harness.battle.minds import (
    ACTION_TABLE,
    CONDITIONS,
    INTEL_LEVELS,
    PATTERN_SIZE,
    PATTERN_TABLE,
    REQUIRED_CONDITIONS,
    UNREACHED_CONDITIONS,
    judged_conditions,
    reached_conditions,
    without_other_conditions,
)

UNKNOWN = 7
INTEL = bytes(range(1, INTEL_LEVELS + 1)) * CONDITIONS


def flags(known):
    return "".join("1" if id in known else "0" for id in range(CONDITIONS))


class WeighedTest(unittest.TestCase):
    def test_only_the_rules_of_the_active_skills_are_reached(self):
        rule = struct.Struct("<HHH")
        blocks = [(4, 8), (28, min(UNREACHED_CONDITIONS)), (5,)]
        patterns = b"".join(
            b"".join(rule.pack(id, 1, 0) for id in ids).ljust(PATTERN_SIZE, b"\xff")
            for ids in blocks
        )
        own = SimpleNamespace(
            tables={ACTION_TABLE: bytes((0, 1, 2)), PATTERN_TABLE: patterns},
            catalog=SimpleNamespace(active_skills=[0, 1]),
        )
        self.assertEqual(reached_conditions(own), {4, 8, 28})


class ConditionTest(unittest.TestCase):
    def switched_on(self, known):
        table = without_other_conditions(INTEL, flags(known))
        self.assertEqual(len(table), len(INTEL))
        rows = (table[start : start + INTEL_LEVELS] for start in range(0, len(table), INTEL_LEVELS))
        return {id for id, row in enumerate(rows) if row == INTEL[:INTEL_LEVELS]}

    def test_the_required_conditions_are_the_235_the_core_answers(self):
        self.assertEqual(len(REQUIRED_CONDITIONS), 235)
        self.assertLess(max(REQUIRED_CONDITIONS), CONDITIONS)

    def test_a_condition_the_core_loses_stays_in_the_game(self):
        for lost in REQUIRED_CONDITIONS:
            known = REQUIRED_CONDITIONS - {lost}
            self.assertEqual(self.switched_on(known), REQUIRED_CONDITIONS)
            self.assertIn(lost, judged_conditions(flags(known)))

    def test_a_condition_the_core_gains_is_judged_too(self):
        known = REQUIRED_CONDITIONS | {UNKNOWN}
        self.assertEqual(self.switched_on(known), known)
        self.assertNotIn(UNKNOWN, self.switched_on(REQUIRED_CONDITIONS))
