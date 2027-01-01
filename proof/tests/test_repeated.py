from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type marks, %function
marks:
    bx lr
.type clears, %function
clears:
    ldr r1, =variable
    mov r2, #0
    str r2, [r1]
    str r0, [r1, #4]
    str r2, [r1]
    bx lr
    .ltorg
.type parts, %function
parts:
    ldr r1, =variable
    mov r2, #0
    str r2, [r1]
    strh r2, [r1, #2]
    bx lr
    .ltorg
.type between, %function
between:
    push {{r4, lr}}
    ldr r4, =variable
    mov r2, #0
    str r2, [r4]
    bl marks
    mov r2, #0
    str r2, [r4]
    pop {{r4, pc}}
    .ltorg
.type keeps, %function
keeps:
    ldr r1, =variable
    ldr r2, [r1]
    str r2, [r1]
    bx lr
    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {"clears": {"arguments": ["r0"]}}
HEAD = "extern int variable[2];\nvoid marks(void);\nvoid clears(int v);\nvoid parts(void);\nvoid between(void);\nvoid keeps(void);\n"
CLEARS = HEAD + "void clears(int v)\n{\n%s\tvariable[1] = v;\n}\n"
CLEARED = "\tvariable[0] = 0;\n"
PARTS = HEAD + "void parts(void)\n{\n\tvariable[0] = 0;\n}\n"
BETWEEN = HEAD + "void between(void)\n{\n\tvariable[0] = 0;\n\tmarks();\n%s}\n"
KEEPS = HEAD + "void keeps(void)\n{\n}\n"
MODES = ("simulated", "strict", "real")


@bench_only
class Repeated(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.given()

    def given(self, **marks: list[int]) -> None:
        self.sample.original(ORIGINAL, FLOWS | {"marks": marks}, {"variable": VARIABLE})

    def told(self, name: str, text: str, mode: str = "simulated") -> tuple[str, list[str], int]:
        self.sample.ours(text)
        report = self.sample.trial(name, mode).report
        return report.verdict, report.reasons, report.counts.get("repeated", 0)

    def test_a_write_that_puts_its_own_value_back_is_counted(self) -> None:
        for name, text in (("clears", CLEARS % CLEARED), ("parts", PARTS)):
            with self.subTest(name=name):
                self.assertEqual(self.told(name, text), ("equal", [], 1))
        for mode in MODES[1:]:
            with self.subTest(mode=mode):
                self.assertEqual(self.told("clears", CLEARS % CLEARED, mode)[0], "equal")

    def test_a_c_that_never_writes_the_value_is_refused(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.told("clears", CLEARS % "", mode)[0], "DIVERGES")

    def test_a_call_between_the_two_keeps_the_second(self) -> None:
        verdict, reasons, count = self.told("between", BETWEEN % "")
        self.assertEqual((verdict, count), ("PARTIAL", 0))
        self.assertTrue(any(each.startswith("stores never seen to change memory") for each in reasons), reasons)
        self.given(writes=[VARIABLE])
        self.assertNotEqual(self.told("between", BETWEEN % "")[0], "equal")

    def test_a_value_that_the_memory_held_before_is_no_repetition(self) -> None:
        verdict, reasons, count = self.told("keeps", KEEPS)
        self.assertEqual((verdict, count), ("PARTIAL", 0))
        self.assertTrue(any(each.startswith("stores never seen to change memory") for each in reasons), reasons)


if __name__ == "__main__":
    unittest.main()
