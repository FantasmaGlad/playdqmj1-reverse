from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.bounds import most_in
    from bench.errors import Refused
    from bench.search import Search
    from bench.storm import Strict, Trials, Visit
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type species, %function
species:
    ldr r1, =variable
    ldrh r0, [r1]
    bx lr
    .ltorg
.type halves, %function
halves:
    ldr r1, =variable
    ldrb r0, [r1]
    ldrb r1, [r1, #1]
    orr r0, r0, r1, lsl #8
    bx lr
    .ltorg
.type counts, %function
counts:
    ldr r1, =variable
    ldrh r0, [r1]
    ldr r1, =65535
    cmp r0, r1
    moveq r0, #0
    bx lr
    .ltorg
.type marks, %function
marks:
    bx lr
.type sees, %function
sees:
    push {{r4, lr}}
    bl marks
    ldr r1, =variable
    ldrh r0, [r1]
    pop {{r4, pc}}
    .ltorg
.type points, %function
points:
    ldr r0, [r0]
    ldrh r0, [r0, #2]
    bx lr
.set variable, {VARIABLE:#x}
"""
FLOWS = {"points": {"arguments": ["r0"]}}
HEAD = "extern u16 variable[4];\nint %s(void);\nint %s(void)\n{\n%s}\n"
ONLY = "\tint v = variable[0];\n\n\treturn %s;\n"
SEES = "extern u16 variable[4];\nvoid marks(void);\nint sees(void);\nint sees(void)\n{\n\tint v;\n\n\tmarks();\n\tv = variable[0];\n\treturn %s;\n}\n"
MODES = ("simulated", "strict", "real")
MOST, NONE = 351, 0xFFFF
LINE = f"* {VARIABLE:#010x} 2 1 0 2 whole {{}} : its only writer stops there\n"


@bench_only
class Whole(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS, {"variable": VARIABLE})

    def bound(self, told: str) -> None:
        self.sample.write("rom/eur/domains.txt", LINE.format(told))

    def verdict(self, name: str, shown: str, mode: str = "simulated") -> str:
        self.sample.ours(SEES % shown if name == "sees" else HEAD % (name, name, ONLY % shown))
        return self.sample.verdict(name, mode)

    def test_a_value_above_the_maximum_is_never_given(self) -> None:
        for name in ("species", "halves"):
            self.bound(str(MOST))
            for mode in MODES:
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(self.verdict(name, f"v > {MOST} ? 0 : v", mode), "equal" if mode == "real" else "PARTIAL")
                    self.assertEqual(self.verdict(name, "v > 300 ? 0 : v", mode), "DIVERGES")

    def test_a_field_without_a_line_holds_any_value(self) -> None:
        self.assertEqual(self.verdict("species", f"v > {MOST} ? 0 : v"), "DIVERGES")

    def test_a_value_apart_is_given_beside_the_maximum(self) -> None:
        self.bound(f"319 or {NONE:#x}")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("counts", f"v == {NONE} ? 0 : v", mode), "equal")
                self.assertEqual(self.verdict("counts", "v", mode), "DIVERGES")
                self.assertEqual(self.verdict("counts", "v > 319 ? 0 : v", mode), "equal" if mode == "real" else "PARTIAL")
                never = [] if mode == "real" else ["equal"]
                self.assertEqual([each.split()[-1] for each in self.sample.trial("counts", mode).report.reasons], never)

    def test_a_callee_writes_within_the_line(self) -> None:
        for mode in ("simulated", "strict"):
            self.bound(str(MOST))
            self.assertNotEqual(self.verdict("sees", f"v > {MOST} ? 0 : v", mode), "DIVERGES")
            self.sample.write("rom/eur/domains.txt", "")
            self.assertEqual(self.verdict("sees", f"v > {MOST} ? 0 : v", mode), "DIVERGES")

    def held(self, *cells: tuple[int, int, int], name: str = "halves", told: str = str(MOST)) -> int:
        self.bound(told)
        self.sample.ours(HEAD % (name, name, ONLY % "v"))
        subject = self.sample.judge().subject(name, "simulated")
        case = subject.settled(replace(Search(subject, 1).inputs.fresh(), memory=cells))[0]
        self.assertEqual(subject.repairs.false_domains, set())
        subject.play(case)
        return subject.original.given(VARIABLE, 2)

    def test_the_bytes_are_bounded_together(self) -> None:
        self.assertEqual(self.held((VARIABLE, 0x5F, 1), (VARIABLE + 1, 1, 1)), MOST)
        self.assertEqual(self.held((VARIABLE, 0xFF, 1), (VARIABLE + 1, 0, 1)), 255)
        for high in (1, 2, 200):
            self.assertLessEqual(self.held((VARIABLE, 0xFF, 1), (VARIABLE + 1, high, 1)), MOST)

    def test_the_value_apart_is_kept_and_its_neighbour_is_not(self) -> None:
        self.assertEqual(self.held((VARIABLE, NONE, 2), told=f"319 or {NONE}"), NONE)
        self.assertLessEqual(self.held((VARIABLE, NONE - 1, 2), told=f"319 or {NONE}"), 319)

    def test_the_most_that_a_place_holds_is_the_most_of_its_field(self) -> None:
        for told, field in ((str(MOST), MOST), (f"319 or {NONE}", NONE), (f"319 or {0x1FFF}", 0x1FFF)):
            self.bound(told)
            self.sample.ours(HEAD % ("species", "species", ONLY % "v"))
            domains = self.sample.bench().bounds.domains
            with self.subTest(told=told):
                self.assertEqual(most_in(domains, VARIABLE, 2), field)
                self.assertEqual(most_in(domains, VARIABLE, 4), 0xFFFF0000 | field)
                self.assertEqual(most_in(domains, VARIABLE + 1, 1), field >> 8)
                self.assertIsNone(most_in(domains, VARIABLE + 2, 2))

    def test_a_byte_of_a_field_that_keeps_its_value_is_not_played(self) -> None:
        self.bound(str(MOST))
        self.sample.ours(SEES % "v")
        subject = self.sample.judge().subject("sees", "strict")
        case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 0x0105, 2),))
        self.assertIsNone(subject.compare(case).difference)
        for given, count in ((1, 0), (0, 1)):
            strict, trials = Strict(subject, [case], 1, lambda *_: None), Trials()
            subject.compare(case)
            with patch.object(strict, "_value", return_value=given):
                strict._try(Visit(case, 0, ("variable+0x1", 0), (VARIABLE + 1, 1, 1), False), trials)
            self.assertEqual((strict.played, trials.valid, trials.tried), (count, count, 1))

    def test_a_line_follows_its_pointer(self) -> None:
        text = "int points(u16 **at);\nint points(u16 **at)\n{\n\tint v = (*at)[1];\n\n\treturn v > 351 ? 0 : v;\n}\n"
        self.sample.ours(text)
        self.assertEqual(self.sample.verdict("points"), "DIVERGES")
        self.sample.write("rom/eur/domains.txt", "* @0x02300000 4 4 2 2 whole 351 : its only writer stops there\n")
        subject = self.sample.judge().subject("points", "simulated")
        case = replace(Search(subject, 1).inputs.fresh(), registers=(0x02300000, 0, 0, 0))
        found = subject.compare(replace(case, memory=((0x02300000, VARIABLE, 4), (VARIABLE + 2, 400, 2))))
        self.assertEqual((found.difference, found.discarded), (None, None))
        self.assertLessEqual(found.original.result, MOST)

    def test_the_line_is_told_and_an_older_one_keeps_its_name(self) -> None:
        self.bound(f"319 or {NONE:#x}")
        self.sample.ours(HEAD % ("counts", "counts", ONLY % f"v == {NONE} ? 0 : v"))
        self.assertEqual(self.sample.trial("counts").report.touched, [f"* {VARIABLE:#010x} 2 1 0 2 whole 319 or {NONE}"])

    def test_a_malformed_line_is_refused_and_named(self) -> None:
        cases = {
            "2 1 0 2 whole": "write <function or",
            "2 1 0 2 whole 319 or": "write <function or",
            "2 1 0 2 319 or 0xffff": "write <function or",
            "2 1 0 2 whole 319 255": "write <function or",
            "4 1 0 3 whole 319": "a whole field holds 1, 2 or 4 bytes",
            "4 1 1 2 whole 319": "a whole field stands at a multiple of its length",
            "3 2 0 2 whole 319": "a whole field stands at a multiple of its length",
            "2 1 0 2 whole 65535": "the maximum bounds nothing",
            "2 1 0 2 whole -1": "the maximum bounds nothing",
            "2 1 0 2 whole 319 or 319": "the value apart is not above the maximum",
            "2 1 0 2 whole 319 or 0x10000": "the value apart is not above the maximum",
            "2 1 1 2 whole 319": "the field is not inside its table",
        }
        self.sample.ours(HEAD % ("species", "species", ONLY % "v"))
        for told, cause in cases.items():
            self.sample.write("rom/eur/domains.txt", f"* variable {told} : a species\n")
            with self.subTest(told=told), self.assertRaisesRegex(Refused, rf"domains\.txt:1: {cause}"):
                self.sample.bench()


if __name__ == "__main__":
    unittest.main()
