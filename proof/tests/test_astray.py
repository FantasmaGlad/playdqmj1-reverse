from __future__ import annotations

import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.comparison import NOWHERE
    from bench.search import Search
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

HEAD = "struct rule { u8 kind, turns; u16 rate; };\nstruct held { const struct rule *rule; int v; };\nint kind_of(const struct held *p);\n"
BODY = "int kind_of(const struct held *p)\n{\n\treturn p->rule->%s + p->v;\n}\n"
ORIGINAL = f"""
.type kind_of, %function
kind_of:
    ldr r1, [r0]
    ldr r0, [r0, #4]
    ldr r1, [r1]
    and r1, r1, #255
    add r0, r0, r1
    bx lr
.type halves, %function
halves:
    ldr r1, =0x04000060
    ldr r2, =variable
    ldr r2, [r2]
    strh r0, [r1]
    mov r0, r2
    bx lr
    .ltorg
.type both, %function
both:
    ldr r1, =0x04000060
    strh r0, [r1]
    ldr r2, =variable
    ldr r2, [r2]
    ldr r0, [r2]
    and r0, r0, #255
    bx lr
    .ltorg
.type starts, %function
starts:
    ldr r1, =0x0400006c
    strh r0, [r1]
    bx lr
    .ltorg
.type flagged, %function
flagged:
    push {{r4, lr}}
    ldr r1, =variable
    ldr r1, [r1]
    and r4, r1, #255
    bl starts
    mov r0, r4
    pop {{r4, pc}}
    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {"kind_of": {"arguments": ["r0"]}, "halves": {"arguments": ["r0"]}, "both": {"arguments": ["r0"]}, "starts": {"arguments": ["r0"]}, "flagged": {"arguments": ["r0"]}}
HALVES = "extern int variable;\nint halves(int v);\nint halves(int v)\n{\n\t*(volatile %s *)%s = v;\n\treturn variable;\n}\n"
BOTH = "extern const u8 *variable;\nint both(int v);\nint both(int v)\n{\n\t*(volatile u16 *)0x04000060 = v;\n\treturn *variable;\n}\n"
FLAGGED = "extern u8 variable;\nvoid starts(int v);\nint flagged(int v);\nint flagged(int v)\n{\n\tint kept = variable;\n\n\tstarts(v%s);\n\treturn kept;\n}\n"
DEVICE = 0x04000000
SIMULATED, MODES = "simulated", ("simulated", "strict", "real")


@bench_only
class Astray(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS, {"variable": VARIABLE})

    def verdict(self, name: str, text: str, mode: str = SIMULATED) -> str:
        self.sample.ours(text)
        return self.sample.verdict(name, mode, 3_000)

    def test_a_pointer_that_is_drawn_among_the_devices_is_discarded(self) -> None:
        self.sample.ours(HEAD + BODY % "kind")
        for mode in MODES[::2]:
            subject = self.sample.judge().subject("kind_of", mode)
            case = replace(Search(subject, 1).inputs.fresh(), registers=(VARIABLE, 0, 0, 0))
            for value, discarded in ((DEVICE, NOWHERE), (DEVICE + 0x60, NOWHERE), (VARIABLE + 8, None)):
                found = subject.compare(replace(case, memory=((VARIABLE, value, 4),)))
                with self.subTest(mode=mode, value=value):
                    self.assertEqual((found.difference, found.discarded), (None, discarded))

    def test_the_right_field_is_equal_and_another_is_refused(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("kind_of", HEAD + BODY % "kind", mode), "equal")
                self.assertEqual(self.verdict("kind_of", HEAD + BODY % "turns", mode), "DIVERGES")

    def test_a_register_that_the_original_names_is_compared(self) -> None:
        for mode in MODES:
            for kind, place, verdict in (("u16", "0x04000060", "equal"), ("u8", "0x04000060", "DIVERGES"), ("u16", "0x04000062", "DIVERGES")):
                with self.subTest(mode=mode, kind=kind, place=place):
                    self.assertEqual(self.verdict("halves", HALVES % (kind, place), mode), verdict)

    def test_it_is_compared_when_the_case_holds_its_address(self) -> None:
        self.sample.ours(HALVES % ("u8", "0x04000060"))
        subject = self.sample.judge().subject("halves", SIMULATED)
        case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, DEVICE, 4),))
        self.assertIn("write 0x04000060 2", subject.compare(case).difference or "")

    def test_a_drawn_pointer_is_told_from_a_register_in_one_function(self) -> None:
        self.sample.ours(BOTH)
        subject = self.sample.judge().subject("both", SIMULATED)
        case = Search(subject, 1).inputs.fresh()
        for value, discarded in ((DEVICE + 0x40, NOWHERE), (VARIABLE + 8, None)):
            found = subject.compare(replace(case, memory=((VARIABLE, value, 4),)))
            self.assertEqual((found.difference, found.discarded), (None, discarded))

    def test_a_flag_that_looks_like_a_register_discards_nothing(self) -> None:
        for wrong, told in (("", None), (" + 1", "write 0x0400006c 2")):
            self.sample.ours(FLAGGED % wrong)
            subject = self.sample.judge().subject("flagged", "real")
            case = replace(Search(subject, 1).inputs.fresh(), registers=(5, 0, 0, 0), memory=((VARIABLE, DEVICE + 0xFF, 4),))
            found = subject.compare(case)
            self.assertIsNone(found.discarded)
            self.assertEqual(told is None, found.difference is None)
            self.assertIn(told or "", found.difference or "")
            self.assertEqual(found.original.result, 255)

    def test_a_register_that_ours_alone_writes_is_refused(self) -> None:
        text = HEAD + (BODY % "kind").replace("\treturn", "\t*(volatile u16 *)0x04000060 = 1;\n\treturn")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("kind_of", text, mode), "DIVERGES")


if __name__ == "__main__":
    unittest.main()
