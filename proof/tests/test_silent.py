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
READY = """struct state { u8 state, turns; u16 hp; };
struct fighter { u16 id; u8 ready; };
int may_act(const struct state *g, struct fighter *h);
int may_act(const struct state *g, struct fighter *h)
{
%s	return 0;
}
"""
LATE = READY % """	int v = g->state == 31 && g->turns == 9;

	h->ready = 0;
	if (h->id == 156 && g->hp == 999)
		h->ready = v;
"""
NEVER = READY % "\t(void)g;\n\th->ready = 0;\n"
UNSEEN = "stores never seen to change memory"
KEEPS = HEAD + "void keeps(void)\n{\n}\n"
MODES = ("simulated", "strict", "real")


@bench_only
class Silent(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.given()

    def given(self, **marks: list[int]) -> None:
        self.sample.original(ORIGINAL, FLOWS | {"marks": marks}, {"variable": VARIABLE})

    def told(self, name: str, text: str, mode: str = "simulated", cases: int = 1500) -> tuple[str, list[str]]:
        self.sample.ours(text)
        report = self.sample.trial(name, mode, cases).report
        return report.verdict, report.reasons

    def assert_silent(self, name: str, text: str) -> None:
        verdict, reasons = self.told(name, text)
        self.assertEqual(verdict, "PARTIAL")
        self.assertEqual([each.startswith(UNSEEN) for each in reasons], [True], reasons)

    def test_a_write_that_puts_its_own_value_back_is_named(self) -> None:
        for name, text in (("clears", CLEARS % CLEARED), ("parts", PARTS)):
            with self.subTest(name=name):
                self.assert_silent(name, text)
        for mode in MODES[1:]:
            with self.subTest(mode=mode):
                self.assertEqual(self.told("clears", CLEARS % CLEARED, mode)[0], "equal")

    def test_a_c_that_never_writes_the_value_is_refused(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.told("clears", CLEARS % "", mode)[0], "DIVERGES")

    def test_a_call_between_the_two_keeps_the_second(self) -> None:
        self.assert_silent("between", BETWEEN % "")
        self.given(writes=[VARIABLE])
        self.assertNotEqual(self.told("between", BETWEEN % "")[0], "equal")

    def test_a_value_that_the_memory_held_before_is_named(self) -> None:
        self.assert_silent("keeps", KEEPS)

    def test_a_c_that_forgets_a_rare_write_is_never_equal(self) -> None:
        self.sample.compiled(LATE, {"may_act": {"arguments": ["r0", "r1"]}})
        for cases in (400, 1500, 10_000):
            with self.subTest(cases=cases):
                self.assertIn(self.told("may_act", NEVER, cases=cases)[0], ("PARTIAL", "DIVERGES"))
        self.assertIn(self.told("may_act", LATE, cases=10_000)[0], ("PARTIAL", "equal"))


if __name__ == "__main__":
    unittest.main()
