from __future__ import annotations

import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.carried import part_of_row, row_of_part
    from bench.errors import Unreadable
    from bench.judge import PLANS, Plan
    from bench.results import Results
    from bench.search import Budget, Search
    from bench.swept import Sweep
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

HEAD = "struct s { u32 rank; u32 by; };\nint picks(const struct s *p);\n"
TABLE = "\tstatic const u32 masks[4] = { 8, 16, 32, 64 };\n\n"
BODY = "int picks(const struct s *p)\n{\n%s\tif (p->rank >= 4 || p->by >= 32)\n\t\treturn 0;\n\treturn %s >> p->by & 1;\n}\n"
RIGHT = HEAD + BODY % ("", "(8u << p->rank)")
FEW = 400
MODES = ("simulated", "strict", "real")
LINE = re.compile(r"^never swept in ours: 0x[0-9a-f]{8}, (ours picks [0-9a-f]{16} picks\+0x[0-9a-f]+ unswept(?::[\w.]+\+0x[0-9a-f]+)?)$")
QUOTIENT = "int picks(const struct s *p)\n{\n%s\tif (p->rank >= 4)\n\t\treturn 0;\n\treturn %s >> (p->by * 1021 >> 27) & 1;\n}\n"
GUARDED = "int picks(const struct s *p)\n{\n%s\tif (p->rank >= 4 || p->by * p->by != 0x3c0f8ca9)\n\t\treturn 0;\n\treturn %s >> (p->by & 31) & 1;\n}\n"
KEPT_BACK = HEAD.replace("by; }", "by, kind; }") + "int picks(const struct s *p)\n{\n%s\tif (p->rank >= 4 || p->by >= 32 || (p->by >= 16 && p->kind != 77))\n\t\treturn 0;\n\treturn %s >> p->by & 1;\n}\n"
TEXT = '"\\x08\\x10\\x20\\x40"[p->rank]'


@bench_only
class Swept(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.compiled(RIGHT, {"picks": {"arguments": ["r0"]}})

    def verdict(self, table: str, mode: str) -> str:
        self.sample.ours(HEAD + BODY % (table, "masks[p->rank]"))
        return self.sample.verdict("picks", mode, FEW)

    def test_each_bit_of_each_entry_is_compared(self) -> None:
        for rank, entry in enumerate(("8", "16", "32", "64")):
            for bit in (1, 17, 30):
                for mode in ("simulated", "strict", "real"):
                    with self.subTest(rank=rank, bit=bit, mode=mode):
                        wrong = TABLE.replace(f" {entry}", f" {entry} | 1 << {bit}")
                        self.assertEqual(self.verdict(wrong, mode), "DIVERGES")

    def test_the_right_table_is_equal(self) -> None:
        for mode in ("simulated", "strict", "real"):
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict(TABLE, mode), "equal")

    def test_the_entries_left_when_the_cases_are_spent_are_counted_and_named(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        for most, count, shown in ((2_048, 0, ""), (100, None, r"^picks\+0x[0-9a-f]+ reads \S+$"), (1, 1, r"^picks\+0x[0-9a-f]+ reads any entry$")):
            with self.subTest(most=most), patch("bench.swept.MOST_SWEPT", most):
                report = self.sample.trial("picks", "simulated", FEW).report
                self.assertEqual((report.verdict, report.counts.get("unswept", 0)), ("equal" if count == 0 else "PARTIAL", len(report.unswept)))
                self.assertTrue(len(report.unswept) == count if count is not None else 0 < len(report.unswept) <= 4, report.unswept)
                for each in report.unswept:
                    self.assertRegex(each, shown)

    def test_a_kept_seed_tells_the_entries_that_it_left(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        with patch("bench.swept.MOST_SWEPT", 100):
            part = self.sample.judge().play("picks", "simulated", PLANS["simulated"], 1)
        self.assertTrue(part.findings.unswept)
        self.assertEqual(part_of_row(row_of_part(part)).findings.unswept, part.findings.unswept)

    def told(self, mode: str, most: int) -> tuple[str, list[str]]:
        with patch("bench.swept.MOST_SWEPT", most):
            report = self.sample.trial("picks", mode, FEW).report
        return report.verdict, report.reasons

    def lines(self, mode: str, most: int) -> list[str]:
        verdict, reasons = self.told(mode, most)
        found = [LINE.match(each) for each in reasons]
        self.assertTrue(verdict == "PARTIAL" and found and all(found), (verdict, reasons))
        return [each[1] for each in found if each is not None]

    def justify(self, *lines: str) -> None:
        self.sample.write("rom/eur/justified.txt", "".join(f"{line} : read against the original\n" for line in sorted(lines)))

    def test_a_wrong_entry_is_never_equal_when_the_cases_are_spent(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE.replace(" 64", " 64 | 1 << 17"), "masks[p->rank]"))
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertIn(self.told(mode, 1)[0], ("PARTIAL", "DIVERGES"))

    def test_the_entries_left_take_a_line_and_no_other_does(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        for mode, most in (("simulated", 1), ("simulated", 100), ("strict", 1), ("real", 1)):
            with self.subTest(mode=mode, most=most):
                self.justify()
                lines = self.lines(mode, most)
                self.justify(*lines)
                self.assertEqual(self.told(mode, most), ("equal", []))
                self.justify(*lines[1:])
                self.assertEqual(self.lines(mode, most), lines[:1])

    def test_a_line_that_leaves_nothing_is_refused(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        (whole,), one = self.lines("simulated", 1), self.lines("simulated", 100)[0]
        mark = whole.split()[2]
        for line, most, cause in (
            (whole.replace(mark, "0" * 16), 1, "is justified for another object"), (whole.replace("picks+0x", "picks+0x7"), 1, "there is no such shift"),
            (f"{one}0", 1, "there is no such entry"), (whole, 2_048, "simulated leaves nothing there"), (one, 2_048, "simulated leaves nothing there"),
        ):
            with self.subTest(line=line, most=most):
                self.justify(line)
                verdict, reasons = self.told("simulated", most)
                self.assertEqual((verdict, [line in each for each in reasons if cause in each]), ("PARTIAL", [True]), reasons)

    def test_a_line_that_strict_and_real_do_without_is_kept(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        self.justify(self.lines("simulated", 1)[0])
        for mode in MODES[1:]:
            with self.subTest(mode=mode):
                self.assertEqual(self.told(mode, 2_048), ("equal", []))

    def test_a_computed_rank_is_never_equal(self) -> None:
        self.sample.compiled(HEAD + QUOTIENT % ("", "(8u << p->rank)"), {"picks": {"arguments": ["r0"]}})
        for entry in ("64", "64 | 1 << 13", "64 | 1 << 30"):
            self.sample.ours(HEAD + QUOTIENT % (TABLE.replace("64", entry), "masks[p->rank]"))
            for mode in MODES:
                with self.subTest(entry=entry, mode=mode):
                    verdict, reasons = self.told(mode, 2_048)
                    self.assertIn(verdict, ("PARTIAL", "DIVERGES") if "|" in entry else ("PARTIAL",), reasons)

    def test_a_line_makes_the_kept_result_of_every_mode_old(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        for mode in MODES:
            Results(self.sample.bench()).keep("picks", mode, {}, self.sample.trial("picks", mode, FEW).report.shown())
            self.assertIsNotNone(Results(self.sample.bench()).held("picks", mode, {}))
        self.justify(f"ours picks {'0' * 16} picks+0x0 unswept")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertIsNone(Results(self.sample.bench()).held("picks", mode, {}))

    def test_a_shift_that_no_case_runs_is_told(self) -> None:
        self.sample.compiled(HEAD + GUARDED % ("", "(8u << p->rank)"), {"picks": {"arguments": ["r0"]}})
        self.sample.ours(HEAD + GUARDED % (TABLE.replace(" 64", " 65"), "masks[p->rank]"))
        for mode in MODES:
            with self.subTest(mode=mode):
                verdict, reasons = self.told(mode, 2_048)
                lines = [found[1] for each in reasons if (found := LINE.match(each))]
                self.assertEqual((verdict, [line.split()[-1] for line in lines]), ("PARTIAL", ["unswept"]))

    def test_a_rank_that_another_field_keeps_away_is_told(self) -> None:
        self.sample.compiled(KEPT_BACK % ("", "(8u << p->rank)"), {"picks": {"arguments": ["r0"]}})
        for entry in ("64", "64 | 1 << 20"):
            self.sample.ours(KEPT_BACK % (TABLE.replace("64", entry), "masks[p->rank]"))
            for mode in MODES:
                with self.subTest(entry=entry, mode=mode):
                    verdict, reasons = self.told(mode, 2_048)
                    self.assertNotEqual((entry != "64", verdict), (True, "equal"), reasons)
                    self.assertNotEqual((entry == "64", verdict), (True, "DIVERGES"), reasons)

    def test_an_entry_is_left_when_one_of_its_ranks_is_lost(self) -> None:
        entry, other = (0x100, 0x200), (0x100, 0x204)
        found = SimpleNamespace(differences=[])
        search = SimpleNamespace(found=found, is_late=False, judge=lambda amount: SimpleNamespace(discarded=amount == 5), subject=SimpleNamespace(mine=SimpleNamespace(values=SimpleNamespace(turns=SimpleNamespace(rows={})))))
        sweep, knob = Sweep(search), SimpleNamespace(turned=lambda _case, amount: amount)
        self.assertFalse(sweep._turn(entry, knob, None))
        sweep.compared = {(entry, 5), (other, 5), (other, 40)}
        self.assertTrue(sweep._turn(entry, knob, None))
        self.assertFalse(sweep._is_kept_back(entry))
        sweep.compared.add((other, 6))
        self.assertTrue(sweep._is_kept_back(entry))

    def test_the_entries_that_a_seed_leaves_lifts_or_does_not_know(self) -> None:
        entries = first, second = (0x100, 0x200), (0x100, 0x204)
        for most, unswept, swept in (((32, 32), set(), {first, second}), ((16, 32), {first}, {second}), ((16, 16), set(), set())):
            found = SimpleNamespace(differences=[], unswept=set(), swept=set())
            rows = SimpleNamespace(mine=SimpleNamespace(values=SimpleNamespace(turns=SimpleNamespace(rows={0x100: (0, 0)}))))
            sweep = Sweep(SimpleNamespace(found=found, is_late=False, subject=rows))
            sweep.first = dict.fromkeys(entries, (0, None))
            sweep.compared = {(entry, rank) for entry, count in zip(entries, most, strict=True) for rank in range(count)}
            with self.subTest(most=most), patch.object(sweep, "_survey", dict), patch.object(sweep, "_is_swept", return_value=True):
                sweep.run()
                self.assertEqual((found.unswept, found.swept), (unswept, swept))

    def test_the_ranks_are_turned_again_from_a_case_that_reaches_more(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        sweep, entry = Sweep(Search(self.sample.judge().subject("picks", "simulated"), 1)), (0x100, 0x200)
        sweep.cases = {(entry, 3): "first", (entry, 20): "further"}
        for is_lost in (False, True):
            sweep.seen, asked = {(entry, 3)}, []

            def turned(_entry: object, _knob: object, case: str, asked: list[str] = asked, is_lost: bool = is_lost) -> bool:
                asked.append(case)
                return case == "first" or not is_lost

            with patch.object(sweep, "_knob", return_value=object()), patch.object(sweep, "_turn", turned):
                self.assertEqual(sweep._is_swept(entry, 3, "first"), not is_lost)
            self.assertEqual(asked, ["first", "further"])

    def test_a_case_that_proves_nothing_shows_no_rank(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        sweep = Sweep(Search(self.sample.judge().subject("picks", "simulated"), 1))
        for discarded, count in (("undefined", 0), (None, 1)):
            def compare(_case: object, discarded: str | None = discarded) -> SimpleNamespace:
                sweep.amounts.shown = {((1, 2), 3)}
                return SimpleNamespace(discarded=discarded)

            with patch.object(sweep.subject, "compare", compare):
                self.assertEqual(len(sweep._played(None)), count)

    def test_an_entry_without_a_name_takes_its_line(self) -> None:
        self.sample.ours(HEAD + BODY % ("", TEXT))
        self.justify(*self.lines("simulated", 100))
        self.assertEqual(self.told("simulated", 100), ("equal", []))

    def test_what_one_seed_sweeps_holds_for_the_others(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        plan, parts = Plan((1, 2), Budget(FEW, 100.0), FEW), []
        for seed, most in ((1, 1), (2, 2_048)):
            with patch("bench.swept.MOST_SWEPT", most):
                parts.append(part_of_row(row_of_part(self.sample.judge().play("picks", "simulated", plan, seed))))
        for given, verdict in ((parts, "equal"), (parts[::-1], "equal"), (parts[:1], "PARTIAL")):
            self.assertEqual(self.sample.judge().conclude("picks", "simulated", plan, given).report.verdict, verdict)

    def test_a_kept_seed_without_the_entries_that_it_swept_is_refused(self) -> None:
        self.sample.ours(HEAD + BODY % (TABLE, "masks[p->rank]"))
        row = row_of_part(self.sample.judge().play("picks", "simulated", Plan((1,), Budget(FEW, 100.0), FEW), 1))
        self.assertEqual(len(row["swept"]), 4)
        self.assertEqual(len(part_of_row(row).findings.swept), 4)
        for wrong in ({key: value for key, value in row.items() if key != "swept"}, row | {"swept": None}, row | {"swept": [["a", 1]]}):
            with self.assertRaises(Unreadable):
                part_of_row(wrong)


if __name__ == "__main__":
    unittest.main()
