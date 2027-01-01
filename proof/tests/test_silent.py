from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.errors import Refused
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
.type several, %function
several:
    ldr r3, =variable
    ldr r2, [r3, #4]
    stm r3, {{r1, r2}}
    bx lr
    .ltorg
.type spared, %function
spared:
    ldr r1, =variable
    str r0, [r1]
    cmp r0, #256
    movhs r2, #0
    strhs r2, [r1, #4]
    bx lr
    .ltorg
.type holds, %function
holds:
    ldr r1, =variable
    ldr r2, [r1]
    cmp r0, #256
    strlo r2, [r1]
    str r0, [r1, #4]
    bx lr
    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {"clears": {"arguments": ["r0"]}, "several": {"arguments": ["r0", "r1"]}, "spared": {"arguments": ["r0"]}, "holds": {"arguments": ["r0"]}}
HEAD = "extern int variable[2];\nvoid marks(void);\nvoid clears(int v);\nvoid parts(void);\nvoid between(void);\nvoid keeps(void);\nvoid several(int a, int b);\n"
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
SEVERAL = HEAD + "void several(int a, int b)\n{\n\t(void)a;\n\t%s\n}\n"
SPARED = "extern int variable[2];\nvoid spared(u8 v);\nvoid spared(u8 v)\n{\n\tvariable[0] = v;\n}\n"
HOLDS = "extern int variable[2];\nvoid holds(u8 v);\nvoid holds(u8 v)\n{\n\tvariable[1] = v;\n}\n"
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
        line = reasons[0].removeprefix(f"{UNSEEN}: ")
        self.say(line)
        self.assertEqual(self.told(name, text), ("equal", []))
        self.say()

    def say(self, *lines: str) -> None:
        self.sample.write("rom/eur/infeasible.txt", "".join(f"{each} : the memory holds it already\n" for each in lines))

    def test_a_proof_counts_each_line_of_the_function(self) -> None:
        start = self.sample.functions["clears"]
        self.sample.ours(CLEARS % CLEARED)
        for lines in ((), (f"clears {start + 16:#010x} silent",), (f"clears {start + 8:#010x} silent", f"clears {start + 16:#010x} silent")):
            self.say(*lines)
            for mode in MODES:
                with self.subTest(lines=len(lines), mode=mode):
                    self.assertEqual(self.sample.trial("clears", mode, 50).report.shown()["infeasible"], len(lines))

    def test_a_line_has_no_rank(self) -> None:
        self.sample.ours(CLEARS % CLEARED)
        for form in ("silent-0", "silent 0", "silent-store"):
            self.say(f"clears {self.sample.functions['clears'] + 16:#010x} {form}")
            with self.subTest(form=form), self.assertRaisesRegex(Refused, r"infeasible\.txt:1: write <function>"):
                self.sample.bench()

    def test_a_line_that_a_case_denies_is_refused(self) -> None:
        start = self.sample.functions["clears"]
        for offset, cause in ((12, "is said silent and changes the memory"), (4, "is said silent and is no write to the memory")):
            self.say(f"clears {start + offset:#010x} silent")
            for mode in MODES:
                with self.subTest(offset=offset, mode=mode):
                    verdict, reasons = self.told("clears", CLEARS % CLEARED, mode)
                    self.assertEqual(verdict, "PARTIAL")
                    self.assertIn(f"{start + offset:#010x} {cause}", reasons)

    def test_a_write_that_no_case_runs_is_named_by_its_outcome_alone(self) -> None:
        start = self.sample.functions["spared"]
        reasons = self.told("spared", SPARED)[1]
        self.assertIn(f"never seen: {start + 16:#010x} taken", reasons)
        self.assertEqual([each for each in reasons if each.startswith(UNSEEN)], [])

    def test_a_write_said_impossible_needs_no_other_line(self) -> None:
        start = self.sample.functions["spared"]
        self.say(f"spared {start + 12:#010x} taken", f"spared {start + 16:#010x} taken")
        self.assertEqual(self.told("spared", SPARED)[1], [f"comparisons never seen at equality: {start + 8:#010x}"])
        self.say(f"spared {start + 8:#010x} equal", f"spared {start + 12:#010x} taken", f"spared {start + 16:#010x} taken")
        self.assertEqual(self.told("spared", SPARED), ("equal", []))

    def test_a_write_always_made_needs_both_lines(self) -> None:
        at = f"{self.sample.functions['holds'] + 12:#010x}"
        said = [f"holds {self.sample.functions['holds'] + 8:#010x} equal", f"holds {at} passed"]
        self.say(*said)
        self.assertEqual(self.told("holds", HOLDS), ("PARTIAL", [f"{UNSEEN}: holds {at} silent"]))
        self.say(said[0], f"holds {at} silent")
        self.assertEqual(self.told("holds", HOLDS), ("PARTIAL", [f"never seen: {at} passed"]))
        self.say(*said, f"holds {at} silent")
        self.assertEqual(self.told("holds", HOLDS), ("equal", []))

    def test_a_line_stands_for_each_word_of_a_write(self) -> None:
        at = f"{self.sample.functions['several'] + 8:#010x}"
        self.say(f"several {at} silent")
        verdict, reasons = self.told("several", SEVERAL % "variable[0] = b;")
        self.assertEqual((verdict, reasons), ("PARTIAL", [f"{at} is said silent and changes the memory"]))
        self.say()
        self.assertEqual(self.told("several", SEVERAL % "variable[0] = b;")[1], [f"{UNSEEN}: several {at} silent"])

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
