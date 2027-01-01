from __future__ import annotations

import random
import unittest
from types import SimpleNamespace

from tests.needs import bench_only

try:
    from bench.case import Case
    from bench.types import WORD_KIND, Kind
    from bench.united import WEIGHED_EVERY, United
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

HEAD = "struct m { u16 id, hp; u8 kind, state, n, turns; };\nint f(const struct m *h, int k);\n"
BODY = """int f(const struct m *h, int k)
{
	int v = h->n;

%s	if (h->id != 412)
		return 0;
	if (h->kind != 97)
		return 0;
	if (k != 1234)
		return 1;
	return v;
}
"""
SET = "\tif (h->state == 77 && h->turns == 5)\n\t\tv = %d;\n"
THREE, FOUR, NONE = SET % 3, SET % 4, ""
FAULTS = {"wrong_constant": (THREE, FOUR), "masked_twice": (THREE, NONE), "added_twice": (NONE, THREE)}
ENOUGH = 10_000


@bench_only
class Hidden(unittest.TestCase):
    def _verdict(self, original: str, ours: str, mode: str, cases: int) -> str:
        sample = Sample(self)
        sample.compiled(HEAD + BODY % original, {"f": {"arguments": ["r0", "r1"]}})
        sample.ours(HEAD + BODY % ours)
        return sample.verdict("f", mode, cases)

    def test_a_fault_behind_five_equalities_is_refused(self) -> None:
        for name, (original, ours) in FAULTS.items():
            with self.subTest(name):
                self.assertEqual(self._verdict(original, ours, "simulated", ENOUGH), "DIVERGES")

    def test_it_is_refused_with_real_callees(self) -> None:
        self.assertEqual(self._verdict(THREE, FOUR, "real", ENOUGH), "DIVERGES")

    def test_the_right_function_is_equal(self) -> None:
        for mode in ("simulated", "strict", "real"):
            with self.subTest(mode):
                self.assertEqual(self._verdict(THREE, THREE, mode, 2_000), "equal")


@bench_only
class Crossing(unittest.TestCase):
    def setUp(self) -> None:
        self.united = United(random.Random(1), (Kind("pointer", 8), WORD_KIND))

    @staticmethod
    def _case(base: int, *cells: tuple[int, int, int]) -> Case:
        return Case((base, 7, 0, 0), (), (1,), (b"",), (0,), 0, memory=cells)

    def test_a_cell_follows_its_pointer(self) -> None:
        first, second = self._case(0x02300000, (0x02300000, 1, 2)), self._case(0x02310000, (0x02310004, 9, 1))
        found = [self.united.crossed(first, second) for _ in range(20)]
        self.assertTrue(any((0x02300004, 9, 1) in each.memory for each in found))
        self.assertTrue(all(each.registers[0] == 0x02300000 and (0x02300000, 1, 2) in each.memory for each in found))

    def test_a_cell_that_both_hold_stays_single(self) -> None:
        first, second = self._case(0x02300000, (0x02300000, 1, 2)), self._case(0x02300000, (0x02300000, 2, 2))
        kept = {self.united.crossed(first, second).memory for _ in range(40)}
        self.assertEqual(kept, {((0x02300000, 1, 2),), ((0x02300000, 2, 2),)})

    def test_the_case_with_most_rare_outcomes_is_kept(self) -> None:
        common, rare, other = ("near", 0, 0), ("near", 4, 0), ("near", 8, 0)
        poor, rich = SimpleNamespace(weight=1), SimpleNamespace(weight=9)
        for _ in range(WEIGHED_EVERY - 2):
            self.united.note(frozenset((common,)), poor)
        self.united.note(frozenset((common, rare, other)), rich)
        self.united.note(frozenset((common, rare)), poor)
        self.assertEqual(set(self.united.rare), {rare, other})
        self.assertIs(self.united.best[rare].kept, rich)


if __name__ == "__main__":
    unittest.main()
