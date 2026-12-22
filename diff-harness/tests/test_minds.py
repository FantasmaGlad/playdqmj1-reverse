import unittest

from harness.battle.minds import (
    CONDITIONS,
    INTEL_LEVELS,
    REQUIRED_CONDITIONS,
    judged_conditions,
    without_other_conditions,
)

UNKNOWN = 7
INTEL = bytes(range(1, INTEL_LEVELS + 1)) * CONDITIONS


def flags(known):
    return "".join("1" if id in known else "0" for id in range(CONDITIONS))


class ConditionTest(unittest.TestCase):
    def switched_on(self, known):
        table = without_other_conditions(INTEL, flags(known))
        self.assertEqual(len(table), len(INTEL))
        rows = (table[start : start + INTEL_LEVELS] for start in range(0, len(table), INTEL_LEVELS))
        return {id for id, row in enumerate(rows) if row == INTEL[:INTEL_LEVELS]}

    def test_the_required_conditions_are_the_58_of_the_first_release(self):
        self.assertEqual(len(REQUIRED_CONDITIONS), 58)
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
