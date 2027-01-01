from __future__ import annotations

import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.search import Search
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type keeps, %function
keeps:
    push {{r4, lr}}
    sub sp, sp, #8
    ldr r1, =variable
    ldr r2, =0x04000204
    str sp, [r1, #4]
    ldrh r3, [r2]
    strh r3, [r2]
    mov r3, #0
    str r3, [r1, #4]
    str r0, [r1, #8]
    strh r3, [r2]
    add sp, sp, #8
    pop {{r4, pc}}
    .ltorg
.type far, %function
far:
    push {{r4, lr}}
    sub sp, sp, #DEPTH
    bl keeps
    add sp, sp, #DEPTH
    pop {{r4, pc}}
.type saves, %function
saves:
    .inst 0xe8817fff
    bx lr
.type switches, %function
switches:
    push {{r4, lr}}
    ldr r1, =variable
    mov r2, #0
    mov r3, #0
    mov r12, #0
    bl saves
    pop {{r4, pc}}
    .ltorg
.type holds, %function
holds:
    push {{r4, r5, r6, lr}}
    mov r5, r0
    mov r6, #9
    add r0, r0, #1
    bl switches
    add r0, r5, #5
    pop {{r4, r5, r6, pc}}
.set variable, {VARIABLE:#x}
"""
NAMES = ("keeps", "far", "saves", "switches", "holds")
FAR = "extern int variable[16];\nvoid keeps(int v);\nvoid far(int v);\nvoid far(int v)\n{\n\tkeeps(v%s);\n%s\t__asm__ volatile(\"\");\n}\n"
HOLDS = "extern int variable[16];\nvoid switches(int v);\nint holds(int v);\nint holds(int v)\n{\n%s\tswitches(v + %d);\n%s\treturn v + 5;\n}\n"


@bench_only
class Stacked(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def original(self, depth: int = 200) -> None:
        self.sample.original(ORIGINAL.replace("DEPTH", str(depth)), {name: {"arguments": ["r0"]} for name in NAMES}, {"variable": VARIABLE})

    def test_a_pointer_to_the_stack_cleared_by_a_callee(self) -> None:
        for depth in range(196, 452, 8):
            self.original(depth)
            for more, after, is_same in (("", "", True), (" + 1", "", False), ("", "\tvariable[1] = 1;\n", False)):
                with self.subTest(depth=depth, more=more, after=after):
                    self.sample.ours(FAR % (more, after))
                    subject = self.sample.judge().subject("far", "real")
                    case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 0, 4), (VARIABLE + 4, 0, 4)))
                    found = subject.compare(case)
                    self.assertEqual((found.difference is None, found.discarded), (is_same, None), found.difference)

    def test_the_registers_of_the_callers_that_a_thread_puts_away(self) -> None:
        self.original()
        for before, given, after, verdict in (
            ("", 1, "", "equal"), ("", 2, "", "DIVERGES"), ("", 1, "\tvariable[5] = 1;\n", "DIVERGES"), ("\tvariable[5]++;\n", 1, "", "DIVERGES"),
            ("", 1, "\tvariable[3] = 1;\n", "DIVERGES"), ("", 1, "\tvariable[12] = 1;\n", "DIVERGES"),
        ):
            with self.subTest(before=before, given=given, after=after):
                self.sample.ours(HOLDS % (before, given, after))
                self.assertEqual(self.sample.verdict("holds", "real", 600), verdict)

    def test_what_a_thread_puts_away_is_taken_back_before_the_next_case(self) -> None:
        self.original()
        self.sample.ours(HOLDS % ("", 1, ""))
        subject = self.sample.judge().subject("holds", "real")
        self.assertIsNone(subject.compare(Search(subject, 1).inputs.fresh()).difference)
        for processor in subject.pair:
            self.assertNotEqual(processor.read(VARIABLE + 16, 4), bytes(4))
            processor.undo()
            self.assertEqual(processor.read(VARIABLE, 64), bytes(64))


if __name__ == "__main__":
    unittest.main()
