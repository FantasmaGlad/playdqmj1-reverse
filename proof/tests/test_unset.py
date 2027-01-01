from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.checks import remarks_on
    from bench.errors import Refused
    from bench.judge import Report
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

BODIES = {
    "kept": "push {r4, r7, lr}; ldr r1, =variable; str r0, [r1]; cmp r0, #3; movne r7, r0; str r7, [r1, #4]; mov r0, #0; pop {r4, r7, pc}",
    "always": "push {r4, r7, lr}; ldr r1, =variable; str r7, [r1, #4]; mov r0, #0; pop {r4, r7, pc}",
    "fill": "mov r1, #1; str r1, [r0]; bx lr",
    "slot": "push {r4, lr}; sub sp, sp, #8; mov r4, r0; mov r0, sp; bl fill; ldr r1, =variable; str r4, [r1]; cmp r4, #3; strne r4, [sp, #4]; "
    "ldr r2, [sp, #4]; str r2, [r1, #4]; mov r0, #0; add sp, sp, #8; pop {r4, pc}",
    "deep": "push {r0, r1, r2, r3, r4, r5, r6, r7}; add sp, sp, #32; bx lr",
    "below": "sub sp, sp, #4; ldr r1, =variable; cmp r0, #3; strne r0, [sp]; ldr r2, [sp]; str r2, [r1, #4]; add sp, sp, #4; bx lr",
    "asks": "push {r4, r7, lr}; mov r7, r0; bl kept; mov r0, r7; pop {r4, r7, pc}",
    "goes": "push {r4, r7, lr}; mov r7, r0; bl deep; mov r0, r7; bl below; mov r0, r7; pop {r4, r7, pc}",
}
BODIES["late"] = "push {r4, lr}; sub sp, sp, #8; mov r4, r0; bl kept; mov r0, r4; cmp r4, #3; bne 1f; ldr r1, =variable; mov r2, #7; str r2, [r1, #8]; " \
    "ldr r0, [sp]; 1: add sp, sp, #8; pop {r4, pc}"
HEAD = "extern volatile int variable[8];\nint kept(int a);\nint always(void);\nvoid fill(int *to);\nint slot(int a);\nvoid deep(void);\nvoid below(int a);\nint asks(int a);\nint goes(int a);\nint late(int a);\n"
KEPT = "int kept(int a)\n{\n\tvariable[0] = %s;\n\tvariable[1] = %s;\n\treturn 0;\n}\n"
SLOT = "int slot(int a)\n{\n\tint given;\n\n\tfill(&given);\n\tvariable[0] = %s;\n\tvariable[1] = %s;\n\treturn 0;\n}\n"
ALWAYS = "int always(void)\n{\n\tvariable[1] = 5;\n\treturn 0;\n}\n"
ASKS = "int asks(int a)\n{\n\tkept(a);\n\treturn a%s;\n}\n"
GOES = "int goes(int a)\n{\n\tdeep();\n\tbelow(a);\n\treturn a%s;\n}\n"
LATE = "int late(int a)\n{\n\tvolatile int v;\n\n%s\tkept(a);\n\tif (a != 3)\n\t\treturn a;\n\tvariable[2] = 7;\n\treturn v;\n}\n"
REGISTER, WORD = "unset kept r7 : no path writes it when the argument is 3", "unset slot stack-12 : no path writes it when the argument is 3"
UNDECLARED = {"kept", "always"}


@bench_only
class Unset(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        text = "".join(f".type {name}, %function\n{name}:\n{''.join(f'    {each.strip()}\n' for each in body.split(';'))}    .ltorg\n" for name, body in BODIES.items())
        flows = {name: {"arguments": [] if name in ("always", "deep") else ["r0"], "unusual_registers": ["r7"] if name in UNDECLARED else []} for name in BODIES}
        self.sample.original(f"{text}.set variable, {VARIABLE:#x}", flows, {"variable": VARIABLE})

    def report(self, name: str, text: str, line: str = "", mode: str = "simulated") -> Report:
        self.sample.write("rom/eur/justified.txt", f"{line}\n" if line else "")
        self.sample.ours(HEAD + text)
        return self.sample.trial(name, mode).report

    def test_without_its_line_a_register_is_refused(self) -> None:
        report = self.report("kept", KEPT % ("a", "a"))
        self.assertNotEqual(report.verdict, "equal")
        self.assertTrue(any(each.startswith("r7 is read at") for each in report.reasons), report.reasons)
        self.assertEqual(self.report("always", ALWAYS.replace("5", "0x5afe0003")).verdict, "PROTOTYPE")

    def test_with_its_line_the_rest_is_compared(self) -> None:
        for name, body, line in (("kept", KEPT, REGISTER), ("slot", SLOT, WORD)):
            for mode in ("simulated", "strict", "real"):
                with self.subTest(name=name, mode=mode):
                    report = self.report(name, body % ("a", "a"), line, mode)
                    self.assertEqual(report.verdict, "equal", report.reasons)
                    self.assertGreater(report.counts["compared in part"], 0)
                    self.assertIn(line.partition(" : ")[0], report.touched)

    def test_a_line_hides_no_fault_before_the_read_nor_in_another_case(self) -> None:
        for name, body, line in (("kept", KEPT, REGISTER), ("slot", SLOT, WORD)):
            for first, second in (("a == 3 ? 9 : a", "a"), ("a", "a == 7 ? 9 : a"), ("a + 1", "a")):
                for mode in ("simulated", "strict", "real"):
                    with self.subTest(name=name, first=first, second=second, mode=mode):
                        report = self.report(name, body % (first, second), line, mode)
                        self.assertEqual(report.verdict, "DIVERGES", report.reasons)

    def test_a_word_of_the_stack_without_its_line_is_named(self) -> None:
        report = self.report("slot", SLOT % ("a", "a"))
        self.assertEqual(report.verdict, "PARTIAL", report.reasons)
        self.assertGreater(report.counts["unset stack-12"], 0)

    def test_a_function_that_always_reads_it_is_never_equal(self) -> None:
        self.assertEqual(self.report("always", ALWAYS, "unset always r7 : no path writes it").verdict, "SHORT")

    def test_a_line_that_no_case_needs_is_refused(self) -> None:
        report = self.report("slot", SLOT % ("a", "a"), "unset slot stack-16 : said for nothing")
        self.assertIn("unset slot stack-16 is justified and no case reads it", report.reasons)
        self.assertNotEqual(report.verdict, "equal")

    def test_a_line_that_the_map_does_not_support_is_refused(self) -> None:
        for line in ("unset kept r5 : not read", "unset slot r4 : not read", "unset slot stack-13 : no word", "unset kept r1 : an argument"):
            with self.subTest(line), self.assertRaises(Refused):
                self.report("kept", KEPT % ("a", "a"), line)

    def test_a_callee_that_reads_it_is_compared_up_to_there(self) -> None:
        for name, body, line in (("asks", ASKS, REGISTER), ("goes", GOES, "unset below stack-4 : no path writes it when the argument is 3")):
            with self.subTest(name=name):
                self.assertEqual(self.report(name, body % "", "", "real").verdict, "DIVERGES")
                report = self.report(name, body % "", line, "real")
                self.assertEqual(report.verdict, "equal", report.reasons)
                self.assertIn(line.partition(" : ")[0], report.touched)
                self.assertEqual(self.report(name, body % " + (a == 8)", line, "real").verdict, "DIVERGES")

    def test_ours_may_read_another_such_value_after_the_line_of_a_callee(self) -> None:
        report = self.report("late", LATE % "", REGISTER, "real")
        self.assertEqual(report.verdict, "equal", report.reasons)
        self.assertGreater(report.counts["compared in part"], 0)
        for added in ("\tif (a == 3)\n\t\tvariable[3] = 1;\n", "\tif (a == 3)\n\t\tkept(4);\n"):
            self.assertEqual(self.report("late", LATE % added, REGISTER, "real").verdict, "DIVERGES")

    def test_the_checks_note_a_line_and_refuse_without_it(self) -> None:
        for line, is_refusal in ((REGISTER, False), ("", True)):
            self.sample.write("rom/eur/justified.txt", f"{line}\n" if line else "")
            self.sample.ours(HEAD + KEPT % ("a", "a"))
            self.assertEqual([each.is_refusal for each in remarks_on(self.sample.bench(), ["kept"])], [is_refusal])


if __name__ == "__main__":
    unittest.main()
