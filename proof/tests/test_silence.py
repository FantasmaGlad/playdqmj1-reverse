from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.case import Case
    from bench.mutants import REFUSED, SURVIVED, Mutants
    from bench.plans import Effort
    from bench.search import Budget, Search
    from bench.subject import Subject, Verdict
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type sums, %function
sums:
    ldr r1, [r0, #4]
    ldr r2, =variable
    str r1, [r2]
    bx lr
    .ltorg
.type chains, %function
chains:
    push {{r4, lr}}
    sub sp, sp, #8
    str r0, [sp]
    mov r1, sp
    str r1, [sp, #4]
    add r0, sp, #4
    bl use
    add sp, sp, #8
    pop {{r4, pc}}
.type high, %function
high:
    push {{r4, lr}}
    bl use
    mov r0, r1
    pop {{r4, pc}}
.type often, %function
often:
    push {{r4, r5, r6, lr}}
    mov r5, r0
    mov r4, #0
    b 2f
1:  mov r0, r4
    bl use
    add r4, r4, #1
2:  cmp r4, r5
    blt 1b
    pop {{r4, r5, r6, pc}}
.type both, %function
both:
    push {{r4, lr}}
    ldr r4, =variable
    bl use
    ldr r0, [r4]
    pop {{r4, pc}}
    .ltorg
.type rare, %function
rare:
    push {{r4, lr}}
    mov r4, r0
    bl use
    cmp r4, #13
    moveq r0, #0
    movne r0, #1
    pop {{r4, pc}}
.type idle, %function
idle:
    mov r2, r1
    bx lr
.type gives, %function
gives:
    push {{r4, lr}}
    sub sp, sp, #8
    str r0, [sp]
    str r1, [sp, #4]
    mov r0, sp
    bl sums
    add sp, sp, #8
    pop {{r4, pc}}
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    **{name: {"arguments": ["r0"]} for name in ("use", "chains", "high", "often", "both", "idle", "rare")},
    "sums": {"arguments": ["r0"], "writes": [VARIABLE]}, "gives": {"arguments": ["r0", "r1"]},
}
BOTH = "extern int variable[8];\nvoid use(int v);\nint both(int v);\nint both(int v)\n{\n%s}\n"
KEPT = "\tint kept = variable[0];\n\n\tuse(v);\n\treturn kept;\n"
READ = "\tuse(v);\n\treturn variable[0];\n"
GIVES = "void sums(const int *at);\nvoid gives(int x, int y);\nvoid gives(int x, int y)\n{\n\tint v[2] = { x, y%s };\n\n\tsums(v);\n}\n"
QUICK = Effort(Budget(800, work=7_500_000), 0, Budget(800, work=7_500_000)) if Sample else None


@bench_only
class Silence(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})

    def subject(self, name: str, text: str) -> tuple[Subject, Case]:
        self.sample.ours(text)
        subject = self.sample.judge().subject(name, "simulated")
        return subject, Search(subject, 1).inputs.fresh()

    def tried(self, name: str, text: str, healthy: str = "") -> str:
        self.sample.ours(text)
        planted = self.sample.bench().program.unit(name)
        self.sample.ours(healthy or text)
        with patch("bench.mutants.WHOLE", QUICK):
            return Mutants._tried(self.sample.judge(), name, planted)

    def test_an_address_of_the_stack_inside_an_object_is_told(self) -> None:
        self.sample.ours("void use(int **at);\nvoid chains(int x);\nvoid chains(int x)\n{\n\tint v = x;\n\tint *at = &v;\n\n\tuse(&at);\n}\n")
        report = self.sample.trial("chains").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("an address of the stack goes to memory: what it aims at is not compared", report.reasons)

    def test_an_answer_of_64_bits_has_two_halves(self) -> None:
        subject, case = self.subject("high", "s64 use(int v);\nint high(int v);\nint high(int v)\n{\n\treturn use(v) >> 32;\n}\n")
        verdict = subject.compare(replace(case, answers=(5, 7) * (len(case.answers) // 2)))
        self.assertEqual((verdict.original.result, verdict.difference), (7, None))

    def test_the_calls_before_a_cut_are_compared(self) -> None:
        text = "void use(int v);\nvoid often(int n);\nvoid often(int n)\n{\n\tfor (int i = 0; i < n; i++)\n\t\tuse(%s);\n}\n"
        for given, seen in (("i == 1000 ? 0 : i", True), ("i", False)):
            subject, case = self.subject("often", text % given)
            difference = subject.compare(replace(case, registers=(5000, 0, 0, 0))).difference
            self.assertEqual("event 1000" in (difference or ""), seen)

    def test_a_strict_case_that_is_discarded_proves_nothing(self) -> None:
        self.sample.ours(BOTH % "\tuse(v);\n\treturn variable[0];\n")
        self.assertEqual(self.sample.verdict("both", "strict"), "equal")
        compare = Subject.compare

        def shaken(subject: Subject, case: Case) -> Verdict:
            verdict = compare(subject, case)
            return replace(verdict, discarded="unaligned") if case.storm else verdict

        with patch.object(Subject, "compare", shaken):
            report = self.sample.trial("both", "strict").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(report.reasons[0], r"no valid case changes after a call: variable\S*@0x")

    def test_a_register_read_and_not_declared_is_told_when_nothing_differs(self) -> None:
        self.sample.ours("int idle(int v);\nint idle(int v)\n{\n\treturn v;\n}\n")
        report = self.sample.trial("idle").report
        self.assertEqual((report.verdict, report.reasons), ("PROTOTYPE", ["the original reads r1, which its prototype does not declare"]))

    def test_what_cannot_be_read_in_ours_is_told_and_a_constant_is_not_an_order(self) -> None:
        text = "int idle(int v, int w);\nint idle(int v, int w)\n{\n\t(void)w;\n%s\treturn v;\n}\n"
        self.sample.ours(text % '\tif (v == 0x12345678)\n\t\t__asm__ volatile(".inst 0xf7ffffff");\n')
        subject = self.sample.judge().subject("idle", "simulated")
        self.assertEqual(len(subject.strangers()), 1)
        self.sample.ours("extern int variable[8];\n" + text % "\tif (v == (int)0xee070f9a)\n\t\tvariable[1] = v;\n")
        subject = self.sample.judge().subject("idle", "simulated")
        self.assertIn(0xEE070F9A.to_bytes(4, "little"), subject.placed.content)
        self.assertEqual(subject.strangers(), set())

    def test_the_strict_search_itself_goes_on_until_every_outcome_is_seen(self) -> None:
        text = "extern int variable[8];\nvoid use(int v);\nint rare(int v);\nint rare(int v)\n{\n\tuse(v);\n\treturn v == 13 ? 0 : 1;\n}\n"
        self.sample.ours(text)
        with patch("bench.search.Aim.run", return_value=None):
            report = self.sample.trial("rare", "strict", 1).report
        self.assertEqual((report.verdict, report.reached), ("equal", report.outcomes), report.reasons)
        self.assertGreater(report.cases, 1)

    def test_a_planted_fault_is_not_refused_for_what_is_justified(self) -> None:
        self.assertEqual(self.tried("both", BOTH % KEPT, BOTH % READ), REFUSED)
        site = self.sample.functions["both"] + 8
        self.sample.write("rom/eur/justified.txt", f"strict both variable[]+0x0 {site:#010x} : nobody writes it\n")
        self.assertEqual(self.tried("both", BOTH % KEPT, BOTH % READ), SURVIVED)

    def test_a_planted_fault_is_not_refused_for_what_the_healthy_c_does_too(self) -> None:
        self.assertEqual(self.tried("both", BOTH % KEPT), SURVIVED)
        rare = KEPT.replace("return kept", "return kept == 0x1234567 ? 5 : kept")
        self.assertEqual(self.tried("both", BOTH % rare, BOTH % KEPT), REFUSED)
        early = KEPT.replace("\n\n", "\n\tint other = variable[1];\n\n").replace("return kept", "return kept + (variable[1] != other)")
        self.assertEqual(self.tried("both", BOTH % early, BOTH % KEPT), REFUSED)

    def test_a_planted_fault_that_only_the_real_callees_show(self) -> None:
        self.assertEqual(self.tried("gives", GIVES % "", GIVES % ""), SURVIVED)
        self.assertEqual(self.tried("gives", GIVES % " ^ 1", GIVES % ""), REFUSED)

    def test_what_the_healthy_c_does_too_refuses_no_fault_in_any_mode(self) -> None:
        rare = "void use(int v);\nint rare(int v);\nint rare(int v)\n{\n\tuse(v);\n\treturn v == 500 ? 7 : v != %d;\n}\n"
        self.assertEqual(self.tried("rare", rare % 13), SURVIVED)
        self.assertEqual(self.tried("rare", rare % 14, rare % 13), REFUSED)
        self.assertEqual(self.tried("gives", GIVES % " + (x == 5)"), SURVIVED)
        self.assertEqual(self.tried("gives", GIVES % " + (x == 5 || x == 9)", GIVES % " + (x == 5)"), REFUSED)


if __name__ == "__main__":
    unittest.main()
