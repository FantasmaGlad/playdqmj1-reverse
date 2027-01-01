from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.carried import part_of_row, row_of_part
    from bench.judge import Plan
    from bench.moved import MOVED, MOVES
    from bench.mutants import SURVIVED, Mutants
    from bench.plans import Effort
    from bench.search import Budget, Search
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    MOVED, MOVES, VARIABLE, Sample = "", (), 0, None

PICKS = "    mov r1, {place}, lsr #2\n    and r1, r1, #7\n    ldr r2, =0x04000240\n    mov r3, #1\n    strb r3, [r2, r1]\n"
ORIGINAL = f"""
.type skip, %function
skip:
    bx lr
.type bank, %function
bank:
{PICKS.format(place="r0")}    bx lr
    .ltorg
.type run, %function
run:
    push {{r4, lr}}
    sub sp, sp, #32
    mov r4, r0
    ldr r1, =0x04000100
    str r0, [r1]
    str r0, [sp, #16]
    add r0, sp, #16
    ldr r2, =variable
    ldr r2, [r2]
    blx r2
    add r0, r4, #1
    add sp, sp, #32
    pop {{r4, pc}}
    .ltorg
.type odd, %function
odd:
    tst r0, #1
    beq 1f
{PICKS.format(place="sp")}1:
    mov r0, #3
    bx lr
    .ltorg
.type rare, %function
rare:
    ldr r1, =1437
    cmp r0, r1
    bne 1f
{PICKS.format(place="sp")}1:
    mov r0, #3
    bx lr
    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {name: {"arguments": ["r0"]} for name in ("bank", "run", "odd", "rare")}
RUN = "extern void (*variable)(int *at);\nint run(int v);\nint run(int v)\n{\n\tint held[1] = { v };\n\n\t*(volatile u32 *)0x04000100 = v%s;\n\tvariable(held);\n\treturn v + %d;\n}\n"
WRITES = "int %s(int v);\nint %s(int v)\n{\n\tif (%s)\n\t\t*(volatile u8 *)0x04000241 = 1;\n\treturn %s;\n}\n"
MODES = ("simulated", "strict", "real")


@bench_only
class Moved(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        (base, content), *others = self.sample.state.parts
        memory = bytearray(content)
        memory[VARIABLE - base : VARIABLE - base + 4] = self.sample.functions["skip"].to_bytes(4, "little")
        self.sample.state = replace(self.sample.state, parts=((base, bytes(memory)), *others))

    def told(self, text: str, callee: str) -> tuple[str | None, str | None]:
        self.sample.ours(text)
        subject = self.sample.judge().subject("run", "real")
        case = replace(Search(subject, 1).inputs.fresh(), registers=(5, 0, 0, 0), memory=((VARIABLE, self.sample.functions[callee], 4),))
        verdict = subject.compare(case)
        self.assertEqual(subject.moved.cases, verdict.discarded == MOVED)
        return verdict.difference, verdict.discarded

    def test_a_drawn_pointer_that_writes_where_the_stack_lies_proves_nothing(self) -> None:
        self.assertEqual(self.told(RUN % ("", 1), "bank"), (None, MOVED))
        self.assertEqual(self.told(RUN % ("", 1), "skip"), (None, None))

    def test_a_difference_before_the_stack_shows_is_kept(self) -> None:
        difference, discarded = self.told(RUN % (" + 1", 1), "bank")
        self.assertRegex(difference or "", r"^event 0: ")
        self.assertIsNone(discarded)

    def test_a_wrong_value_beside_an_address_that_moves_is_kept(self) -> None:
        for value, discarded in ((1, MOVED), (2, None)):
            self.sample.ours((WRITES % ("odd", "odd", "v & 1", "3")).replace("= 1;", f"= {value};"))
            subject = self.sample.judge().subject("odd", "simulated")
            verdict = subject.compare(replace(Search(subject, 1).inputs.fresh(), registers=(1, 0, 0, 0)))
            with self.subTest(value=value):
                self.assertEqual((verdict.discarded, verdict.difference is None), (discarded, value == 1))

    def test_a_difference_of_another_case_is_kept(self) -> None:
        self.assertEqual(self.told(RUN % ("", 2), "bank"), (None, MOVED))
        self.assertRegex(self.told(RUN % ("", 2), "skip")[0] or "", r"^result ")
        self.assertEqual(self.sample.verdict("run", "real"), "DIVERGES")

    def test_what_only_the_place_of_the_stack_tells_is_never_equal(self) -> None:
        self.sample.ours(WRITES % ("odd", "odd", "v & 1", "3"))
        for mode in MODES:
            with self.subTest(mode=mode):
                report = self.sample.trial("odd", mode).report
                self.assertEqual(report.verdict, "PARTIAL", report.reasons)
                self.assertGreater(report.counts["moved"], 0)
                self.assertTrue(any(f"valid ones prove nothing: {MOVED}" in each for each in report.reasons), report.reasons)
                self.assertTrue(any(each.startswith("seen only in cases where") for each in report.reasons), report.reasons)
        self.sample.ours(WRITES % ("odd", "odd", "v & 1", "v == 8 ? 4 : 3"))
        self.assertEqual(self.sample.verdict("odd"), "DIVERGES")

    def test_a_kept_seed_tells_all_that_it_found(self) -> None:
        self.sample.ours(WRITES % ("odd", "odd", "v & 1", "3"))
        part = self.sample.judge().play("odd", "simulated", Plan((1,), Budget(200, 100.0), 200), 1)
        self.assertTrue(part.moved)
        part.findings.is_cut_short = True
        part.findings.tried = part.findings.valid + 7
        read = part_of_row(row_of_part(part))
        self.assertEqual(read.moved, part.moved)
        self.assertEqual((read.findings.is_cut_short, read.findings.tried), (True, part.findings.tried))
        self.assertEqual(row_of_part(read), row_of_part(part))

    def test_an_outcome_seen_only_there_is_named(self) -> None:
        self.sample.ours(WRITES % ("rare", "rare", "v == 1437", "3"))
        report = self.sample.trial("rare", "simulated").report
        self.assertEqual(report.verdict, "PARTIAL", report.reasons)
        self.assertTrue(any(each.startswith("seen only in cases where") for each in report.reasons), report.reasons)

    def test_a_fault_that_only_the_place_of_the_stack_tells_survives(self) -> None:
        text = WRITES % ("odd", "odd", "v & 1", "3")
        self.sample.ours(text.replace("0x04000241", "0x04000242"))
        planted = self.sample.bench().program.unit("odd")
        self.sample.ours(text)
        with patch("bench.mutants.WHOLE", Effort(Budget(400, work=7_500_000), 0, Budget(400, work=7_500_000))):
            self.assertEqual(Mutants._tried(self.sample.judge(), "odd", planted), SURVIVED)

    def test_the_stack_moves_by_whole_slots_and_far_enough(self) -> None:
        self.assertGreaterEqual(len(MOVES), 2)
        self.assertEqual([by % 8 for by in MOVES], [0] * len(MOVES))
        self.assertGreaterEqual(max(map(abs, MOVES)), 512)


if __name__ == "__main__":
    unittest.main()
