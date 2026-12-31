from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.flags import holds
    from bench.loops import flags_after, loops_of
    from bench.subject import Subject
    from capstone import arm
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

SEARCH = """struct row { u16 key; s16 id; };
extern const struct row rows[];
int find(int id);
int find(int id)
{
	for (int i = 0; i < %s; i++)
		if (rows[i].id == id)
			return i;
	return -1;
}
"""
COUNTED = """struct row { u16 key; s16 id; };
extern const struct row rows[];
int find(int id, int n);
int find(int id, int n)
{
	int found = 0, last = n & 63;

	for (int i = 0; i < last%s; i++)
		if (rows[i].id == id)
			found += i + 1;
	return found;
}
"""
KNOWN = "static const u16 known[] = { %s };\nint find(int id);\nint find(int id)\n{\n\tfor (int i = 0; i < %d; i++)\n\t\tif (known[i] == id)\n\t\t\treturn 1;\n\treturn 0;\n}\n"
IDS = (*range(300, 1500, 41),)


def known(left_out: int | None = None) -> str:
    kept = [each for rank, each in enumerate(IDS) if rank != left_out]
    return KNOWN % (", ".join(map(str, kept)), len(kept))


@bench_only
class Lasts(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def report(self, right: str, ours: str, mode: str = "simulated", words: int = 1):
        self.sample.compiled(right, {"find": {"arguments": ["r0", "r1"][:words]}}, f".set rows, {VARIABLE:#x}")
        self.sample.ours(ours)
        return self.sample.trial("find", mode, 2000 if mode == "strict" else 1500).report

    def test_a_search_that_stops_one_row_short_is_refused(self) -> None:
        for rows in (40, 200):
            with self.subTest(rows=rows):
                report = self.report(SEARCH % rows, SEARCH % (rows - 1))
                self.assertIn(report.verdict, ("DIVERGES", "PARTIAL"), report.reasons)
                report = self.report(SEARCH % rows, SEARCH % rows)
                self.assertEqual((report.verdict, report.reasons), ("equal", []))

    def test_the_last_turn_that_no_case_shows_is_named(self) -> None:
        self.sample.compiled(SEARCH % 200, {"find": {"arguments": ["r0"]}}, f".set rows, {VARIABLE:#x}")
        self.sample.ours(SEARCH % 199)
        subject = Subject(self.sample.bench(), "find", self.sample.state, False, is_played=False)
        for is_ours, lasts, kind in ((False, subject.lasts, "above"), (True, subject.mine.lasts, "ours")):
            test = next(each.bound.setter.address for each in lasts.branches)
            few, many = {("turned", is_ours, test, 8)}, {("turned", is_ours, test, 9)}
            names = {each[2] for each in subject.owed(many) if each[0] == kind}
            self.assertEqual(names, {"last-0", "last-1"})
            self.assertFalse(subject.owed(few))
            self.assertTrue(subject.owed(few | {("turned", is_ours, test, 3)}))

    def test_a_bound_that_is_given_is_followed_too(self) -> None:
        report = self.report(COUNTED % "", COUNTED % "", words=2)
        self.assertEqual((report.verdict, report.reasons), ("equal", []))
        self.assertEqual(self.report(COUNTED % "", COUNTED % " - 1", words=2).verdict, "DIVERGES")

    def test_an_identifier_left_out_of_a_table_is_refused(self) -> None:
        for mode in ("simulated", "strict"):
            with self.subTest(mode=mode):
                report = self.report(known(), known(17), mode)
                self.assertIn(report.verdict, ("DIVERGES", "PARTIAL"), report.reasons)
                report = self.report(known(), known(), mode)
                self.assertEqual((report.verdict, report.reasons), ("equal", []))


@bench_only
class Shapes(unittest.TestCase):
    def test_the_flags_are_those_of_the_processor(self) -> None:
        values = (0, 1, 5, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF)
        order = {arm.ARM_CC_LT: lambda a, b: _signed(a) < _signed(b), arm.ARM_CC_LS: lambda a, b: a <= b, arm.ARM_CC_EQ: lambda a, b: a == b}
        for left in values:
            for right in values:
                for condition, wanted in order.items():
                    self.assertEqual(holds(condition, flags_after(arm.ARM_INS_CMP, left, right)), wanted(left, right), (left, right, condition))
                self.assertEqual(holds(arm.ARM_CC_EQ, flags_after(arm.ARM_INS_CMN, left, right)), (left + right) % (1 << 32) == 0)

    def test_nested_loops_are_told_apart(self) -> None:
        graph = {1: (2,), 2: (3,), 3: (2, 4), 4: (1, 5), 5: ()}
        before = {2: {1, 3}, 3: {2}, 4: {3}, 1: {4}, 5: {4}}
        self.assertEqual([(each.header, sorted(each.body)) for each in loops_of(graph, before, [1])], [(2, [2, 3]), (1, [1, 2, 3, 4])])


def _signed(value: int) -> int:
    return value - ((value & 1 << 31) << 1)


if __name__ == "__main__":
    unittest.main()
