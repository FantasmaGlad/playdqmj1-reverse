from __future__ import annotations

import unittest
from dataclasses import replace
from types import SimpleNamespace

from tests.needs import bench_only

try:
    from bench.case import Case, Outcome
    from bench.comparison import UNALIGNED, Comparison
    from bench.search import Search
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type whole, %function
whole:
    ldr r0, =variable
    ldrh r0, [r0]
    bx lr
    .ltorg
.type out_of_line, %function
out_of_line:
    sub sp, sp, #8
    ldr r1, [r0]
    ldr r1, [r1]
    ldr r0, [sp]
    add sp, sp, #8
    bx lr
.set variable, {VARIABLE:#x}
"""


@bench_only
class Unaligned(unittest.TestCase):
    def test_a_case_that_the_original_misaligns_is_discarded(self) -> None:
        original = Outcome(0, 0, True, {}, [], UNALIGNED, False, is_cut=True)
        subject = SimpleNamespace(
            early=None, long_cases_left=0, most_calls=1, settled=lambda case: (case, original), play_ours=lambda *_: original,
            allow=lambda _: None, cells=list, cells_of_ours=lambda _: [],
        )
        found = Comparison(subject).of(Case((0,) * 4, (), (0,), (bytes(32),), (0,), 0))
        self.assertEqual((found.difference, found.discarded, found.is_partial), (None, UNALIGNED, False))

    def test_it_is_discarded_with_real_callees(self) -> None:
        sample = Sample(self)
        sample.original(ORIGINAL, {"out_of_line": {"arguments": ["r0"]}}, {"variable": VARIABLE})
        sample.ours("int out_of_line(int **at);\nint out_of_line(int **at)\n{\n\tvolatile int kept;\n\n\t(void)*(volatile int *)*at;\n\t__asm__ volatile(\"\" : \"=m\"(kept));\n\treturn kept;\n}\n")
        subject = sample.judge().subject("out_of_line", "real")
        case = replace(Search(subject, 1).inputs.fresh(), registers=(VARIABLE, 0, 0, 0), memory=((VARIABLE, VARIABLE + 9, 4),))
        found = subject.compare(case)
        self.assertEqual((found.difference, found.discarded), (None, UNALIGNED))


@bench_only
class Drawn(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {}, {"variable": VARIABLE})
        self.sample.ours("extern u16 variable[4];\nint whole(void);\nint whole(void)\n{\n\treturn variable[0];\n}\n")

    def blamed(self, *cells: tuple[int, int, int]) -> set[int]:
        subject = self.sample.judge().subject("whole", "simulated")
        subject.settled(replace(Search(subject, 1).inputs.fresh(), memory=cells))
        return subject.repairs.false_domains

    def test_a_byte_that_the_case_draws_does_not_make_a_line_false(self) -> None:
        self.sample.write("rom/eur/domains.txt", f"* {VARIABLE:#010x} 2 1 0 2 7 : its only writer stops at seven\n")
        self.assertEqual(self.blamed((VARIABLE + 1, 200, 1)), set())

    def test_a_state_out_of_the_line_is_still_told(self) -> None:
        parts = dict(self.sample.state.parts)
        memory = bytearray(parts[0x02000000])
        memory[VARIABLE - 0x02000000] = 9
        self.sample.state = replace(self.sample.state, parts=((0x02000000, bytes(memory)), *self.sample.state.parts[1:]))
        self.sample.write("rom/eur/domains.txt", f"* {VARIABLE:#010x} 2 1 0 2 7 : its only writer stops at seven\n")
        self.assertEqual(self.blamed(), {VARIABLE})


if __name__ == "__main__":
    unittest.main()
