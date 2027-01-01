from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.moved import MOVED
    from bench.judge import Plan, Report
    from bench.search import Budget, Kept, Search
    from bench.watch import Coverage
    from tests.sample import VARIABLE, Limits, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type picks, %function
picks:
    push {{r4, lr}}
    sub sp, sp, #8
    ldr r4, =variable
    ldr r1, [r4]
    cmp r1, #0
    beq 1f
    mov r2, #7
    str r2, [sp]
    b 2f
1:  mov r2, #3
    str r2, [r4, #8]
    mov r0, #9
    bl use
    mov r2, #4
    str r2, [r4, #12]
2:  ldr r0, [sp]
    str r0, [r4, #4]
    add sp, sp, #8
    pop {{r4, pc}}
    .ltorg
.type never, %function
never:
    sub sp, sp, #8
    ldr r0, [sp]
    add sp, sp, #8
    bx lr
.type plain, %function
plain:
    mov r0, #0
    bx lr
.type opens, %function
opens:
    push {{r4, lr}}
    sub sp, sp, #8
    cmp r0, #0
    movne r0, #5
    bne 1f
    mov r0, sp
    bl fill
    ldr r0, [sp]
1:  add sp, sp, #8
    pop {{r4, pc}}
.type fill, %function
fill:
    bx lr
.type keeps, %function
keeps:
    push {{r4, lr}}
    sub sp, sp, #8
    str r0, [sp]
    ldr r1, =variable
    str sp, [r1, #16]
    str r0, [r1, #20]
    mov r2, sp, lsr #3
    str r2, [r1, #24]
    add sp, sp, #8
    pop {{r4, pc}}
    .ltorg
.type calls, %function
calls:
    push {{r4, lr}}
    mov r4, r0
    bl keeps
    mov r0, r4
    pop {{r4, pc}}
.type turns, %function
turns:
    ldr r1, =variable
    ldr r2, [r1]
    cmp r2, #5
    bne 2f
    mov r3, #6
    str r3, [r1, #8]
1:  ldr r3, [r1, #4]
    add r3, r3, #1
    str r3, [r1, #4]
    b 1b
2:  mov r0, #1
    bx lr
    .ltorg
.type counts, %function
counts:
    ldr r1, =variable
    ldr r2, [r1]
    cmp r2, #5
    movne r3, #3
    bne 2f
    ldr r3, =70000
1:  ldr r2, [r1, #4]
    add r2, r2, #1
    str r2, [r1, #4]
    subs r3, r3, #1
    bne 1b
    mov r3, #7
2:  str r3, [r1, #12]
    mov r0, #1
    bx lr
    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    "picks": {}, "never": {}, "plain": {},
    **{name: {"arguments": ["r0"]} for name in ("use", "opens", "fill", "keeps", "calls")},
    "turns": {}, "counts": {},
}
HEAD = "extern volatile int variable[8];\nvoid use(int v);\n"
PICKS = HEAD + "void picks(void);\nvoid picks(void)\n{{\n\tvolatile int v[2];\n\n\tif (variable[0])\n\t\tv[0] = 7;\n\telse {{\n{empty}\t}}\n\tvariable[1] = v[0]{after};\n}}\n"
STEPS = ("\t\tvariable[2] = 3;\n", "\t\tuse(9);\n", "\t\tvariable[3] = 4;\n")
CALLS = "extern int variable[8];\nvoid keeps(int v);\nint calls(int v);\nint calls(int v)\n{\n\tkeeps(v%s);\n%s\t__asm__ volatile(\"\" ::: \"r5\", \"r6\");\n\treturn v;\n}\n"
TURNS = "extern volatile int variable[8];\nint turns(void);\nint turns(void)\n{\n\tif (variable[0] == 5) {\n%s\t}\n\treturn 1;\n}\n"
LOOP = "\t\tvariable[2] = 6;\n\t\tfor (;;)\n\t\t\tvariable[1]++;\n"
COUNTS = "extern volatile int variable[8];\nint counts(void);\nint counts(void)\n{\n\tint k = 3;\n\n\tif (variable[0] == 5) {\n%s\t\tk = 7;\n\t}\n\tvariable[3] = k;\n\treturn 1;\n}\n"
HANGS = "\t\tint n = variable[1];\n\n\t\tfor (;;)\n\t\t\tvariable[1] = ++n;\n"
ENDS = "\t\tfor (int i = 70000; i; i--)\n\t\t\tvariable[1]++;\n"


@bench_only
class Partly(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})

    def report(self, name: str, text: str, mode: str = "simulated", cases: int = 600) -> Report:
        self.sample.ours(text)
        return self.sample.trial(name, mode, cases).report

    def test_a_case_counts_until_the_original_reads_what_nobody_wrote(self) -> None:
        good = PICKS.format(empty="".join(STEPS), after="")
        for mode in ("simulated", "strict", "real"):
            with self.subTest(mode=mode):
                report = self.report("picks", good, mode)
                self.assertEqual((report.verdict, report.reached), ("equal", report.outcomes), report.reasons)
                self.assertGreater(report.counts["discarded: undefined"], 0)
                branch = self.sample.functions["picks"] + 20
                self.assertIn(f"{branch:#010x} taken", report.undefined)
                self.assertNotIn(f"{branch:#010x} passed", report.undefined)

    def test_faults_before_an_undefined_value_are_seen(self) -> None:
        first, call, last = STEPS
        faults = {
            "value": first.replace("3;", "5;") + call + last, "argument": first + call.replace("9", "8") + last,
            "missing write": first + call, "missing call": first + last, "order": call + first + last,
            "added write": first + call + last + "\t\tvariable[5] = 1;\n", "place": first + call + last.replace("[3]", "[4]"),
            "added call": first + call + last + "\t\tuse(1);\n",
        }
        for name, empty in faults.items():
            with self.subTest(name=name):
                self.assertEqual(self.report("picks", PICKS.format(empty=empty, after="")).verdict, "DIVERGES")

    def test_an_instruction_after_an_undefined_value_is_not_executed(self) -> None:
        self.sample.ours(PICKS.format(empty="".join(STEPS), after=""))
        subject = self.sample.judge().subject("picks", "simulated")
        case, start = Search(subject, 1).inputs.fresh(), self.sample.functions["picks"]
        for given, after in ((0, False), (1, True)):
            verdict = subject.compare(replace(case, memory=((VARIABLE, given, 4),)))
            executed = Coverage(blocks=set(subject.original.blocks)).executed(4)
            self.assertEqual((verdict.original.fault is None, start + 64 in executed), (after, after))
            self.assertIn(start + 16, executed)

    def test_what_follows_an_undefined_value_is_never_called_equal(self) -> None:
        report = self.report("picks", PICKS.format(empty="".join(STEPS), after=" + !variable[0]"))
        self.assertNotIn(f"{self.sample.functions['picks'] + 20:#010x} passed", report.undefined)
        self.assertNotEqual(report.verdict, "DIVERGES")
        defined = PICKS.replace("volatile int v[2];", "volatile int v[2] = {{ 0, 0 }};")
        report = self.report("picks", defined.format(empty="".join(STEPS), after=""))
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("never seen in ours", report.reasons[0])

    def test_a_function_that_always_reads_an_undefined_value_is_short(self) -> None:
        report = self.report("never", "int never(void);\nint never(void)\n{\n\tvolatile int v[2];\n\n\t__asm__ volatile(\"\" : \"=m\"(v));\n\treturn v[0];\n}\n", cases=20)
        self.assertEqual((report.verdict, report.cases), ("SHORT", 0))

    def test_an_undefined_value_of_ours_alone_is_a_difference(self) -> None:
        report = self.report("plain", "int plain(void);\nint plain(void)\n{\n\tvolatile int v[2];\n\n\t__asm__ volatile(\"\" : \"=m\"(v));\n\treturn v[0] & 0;\n}\n")
        self.assertEqual((report.verdict, report.reasons[0]), ("DIVERGES", "ours: undefined"))

    def test_a_buffer_without_its_line_is_not_an_undefined_value(self) -> None:
        text = "void fill(void *at);\nint opens(int v);\nint opens(int v)\n{\n\tint kept[1];\n\n\tif (v)\n\t\treturn 5;\n\tfill(kept);\n\treturn kept[0];\n}\n"
        report = self.report("opens", text)
        self.assertEqual((report.verdict, report.undefined), ("PARTIAL", []))
        self.assertGreater(report.counts["discarded: undefined"], 0)
        self.sample.write("rom/eur/ranges.txt", "buffer fill 0 4 : one word\n")
        self.assertEqual(self.report("opens", text).verdict, "equal")

    def test_an_address_of_the_stack_is_compared_by_what_it_aims_at(self) -> None:
        self.assertEqual(self.report("calls", CALLS % ("", ""), "real").verdict, "equal")
        for name, given in {
            "argument": (" + 1", ""), "number": ("", "\tvariable[4] = 0x20;\n"), "neighbour": ("", "\tvariable[4] += 4;\n"),
            "beside": ("", "\tvariable[5] ^= 1;\n"), "own": ("", "\tvariable[4] = (int)__builtin_frame_address(0);\n"),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.report("calls", CALLS % given, "real").verdict, "DIVERGES")
        report = self.report("calls", CALLS % ("", "\tvariable[6]++;\n"), "real")
        self.assertEqual((report.verdict, report.cases), ("SHORT", 0))
        self.assertTrue(any(MOVED in each for each in report.reasons), report.reasons)

    def test_a_loop_that_the_original_never_leaves(self) -> None:
        self.sample.ours(TURNS % LOOP)
        report = self.sample.judge().try_out("turns", "simulated", Plan((1,), Budget(300, 100.0), 300)).report
        self.assertEqual(report.verdict, "equal", report.reasons)
        self.assertIn(f"{self.sample.functions['turns'] + 12:#010x} passed", report.endless)

    def test_a_byte_written_twice_before_a_loop_without_end(self) -> None:
        first, last = "    str r3, [r1, #8]\n1:", "\t\tvariable[2] = 6;\n"
        for more, faults in (
            ("    mov r3, #7\n    str r3, [r1, #8]\n", {"": "7", "first alone": "6", "another": "5"}),
            ("    mov r3, #0\n    str r3, [r1, #8]\n", {"": "0", "first alone": "6", "another": "5"}),
        ):
            self.sample.original(ORIGINAL.replace(first, f"    str r3, [r1, #8]\n{more}1:"), {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
            texts = {name: LOOP.replace("= 6", f"= {value}") for name, value in faults.items()}
            texts |= {"a value more": LOOP.replace(last, f"{last}\t\tvariable[2] = 9;\n\t\tvariable[2] = {faults['']};\n")}
            for name, text in texts.items():
                with self.subTest(more=more, name=name):
                    self.sample.ours(TURNS % text)
                    subject = self.sample.judge().subject("turns", "simulated")
                    case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 5, 4), (VARIABLE + 8, 0, 4)))
                    self.assertEqual(subject.compare(case).difference is None, not name)

    def test_a_long_case_is_replayed_to_its_end_after_many_loops(self) -> None:
        self.sample.ours(TURNS % LOOP)
        subject = self.sample.judge().subject("turns", "simulated")
        search = Search(subject, 1)
        ended = replace(search.inputs.fresh(), memory=((VARIABLE, 0, 4),))
        subject.endless_left = subject.alike_left = 0
        subject.stopped = 4
        with patch("bench.subject.FEW_INSTRUCTIONS", 3):
            self.assertEqual(subject.compare(ended).discarded, "endless")
            subject.coverage.seen |= subject.watch.now
            search.found.pool = [Kept(ended, [])]
            search.confirm()
        self.assertEqual(search.found.counts["unstable"], 0)
        self.assertIn(("outcome", self.sample.functions["turns"] + 12, True), subject.confirmed.seen)

    def test_a_loop_stopped_early_guides_the_search_and_counts_for_nothing(self) -> None:
        self.sample.ours(TURNS % LOOP)
        subject = self.sample.judge().subject("turns", "simulated")
        search = Search(subject, 1)
        subject.endless_left, subject.stopped = 0, 4
        verdict = search.judge(replace(search.inputs.fresh(), memory=((VARIABLE, 5, 4),)))
        self.assertEqual((verdict.discarded, verdict.ours), ("endless", None))
        self.assertEqual([kept.is_guide for kept in search.found.pool], [True])
        search.confirm()
        self.assertEqual((subject.confirmed.seen, subject.glimpsed_for_good.seen), (set(), set()))

    def test_faults_in_a_loop_that_the_original_never_leaves(self) -> None:
        faults = {
            "added write": LOOP.replace("\t\tfor", "\t\tvariable[5] = 1;\n\t\tfor"),
            "it ends": "\t\tvariable[2] = 6;\n\t\tvariable[1]++;\n", "step": LOOP.replace("++", " += 2"), "place": LOOP.replace("[1]", "[3]"),
            "first write": LOOP.replace("6", "7"), "missing write": LOOP.replace("\t\tvariable[2] = 6;\n", ""), "nothing": "\t\tfor (;;)\n\t\t\t;\n",
        }
        for name, text in faults.items():
            with self.subTest(name=name):
                self.sample.ours(TURNS % text)
                subject = self.sample.judge().subject("turns", "simulated")
                case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 5, 4),))
                self.assertIsNotNone(subject.compare(case).difference)


@bench_only
class LongLoops(unittest.TestCase):
    setUp = Partly.setUp

    def check(self, loop: str, mode: str, verdict: str) -> None:
        self.sample.ours(COUNTS % loop)
        report = self.sample.trial("counts", mode, 600, limits=Limits(1 if loop == HANGS else None)).report
        self.assertEqual(report.verdict, verdict, report.reasons)
        self.assertEqual(report.endless, [])

    def test_ours_never_ends_and_callees_are_simulated(self) -> None:
        self.check(HANGS, "simulated", "DIVERGES")

    def test_ours_never_ends_and_cells_change(self) -> None:
        self.check(HANGS, "strict", "DIVERGES")

    def test_ours_never_ends_and_callees_are_real(self) -> None:
        self.check(HANGS, "real", "DIVERGES")

    def test_ours_ends_as_the_original(self) -> None:
        for mode in ("simulated", "strict", "real"):
            with self.subTest(mode=mode):
                self.check(ENDS, mode, "equal")


if __name__ == "__main__":
    unittest.main()
