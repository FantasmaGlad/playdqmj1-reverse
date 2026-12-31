from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.search import Findings, Kept, Search, again
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

WITNESSES = f"""
.type waits, %function
waits:
    ldr r1, =0x04000060
1:  ldrh r0, [r1]
    tst r0, #0x1000
    bne 1b
    mov r2, #1
    strh r2, [r1]
    mov r2, #2
    strh r2, [r1, #4]
    ldrh r0, [r1, #4]
    bx lr
    .ltorg
.type sixth, %function
sixth:
    ldr r2, [sp]
    ldr r3, [sp, #4]
    add r0, r2, r3, lsl #1
    bx lr
.type wide_sum, %function
wide_sum:
    adds r0, r0, r2
    adc r1, r1, r3
    bx lr
.type pair, %function
pair:
    str r1, [r0]
    add r1, r1, #1
    str r1, [r0, #4]
    bx lr
.type rests, %function
rests:
    ldr r1, =variable
    str r0, [r1]
    mov r0, #5
    str r0, [r1, #4]
    bx lr
    .ltorg
.type spins, %function
spins:
    b spins
.type choose, %function
choose:
    cmp r0, #2
    addls pc, pc, r0, lsl #2
    b 9f
    b 1f
    b 2f
    b 3f
1:  mov r0, #10
    bx lr
2:  mov r0, #21
    bx lr
3:  mov r0, #30
    bx lr
9:  mov r0, #0
    bx lr
.type slow, %function
slow:
    mov r1, #0x800
1:  subs r1, r1, #1
    bne 1b
    ldr r1, =variable
    str r0, [r1, #8]
    bx lr
    .ltorg
.type calls_slow, %function
calls_slow:
    push {{r4, lr}}
    mov r4, r0
    bl slow
    add r0, r4, #1
    pop {{r4, pc}}
.type unusual, %function
unusual:
    add r0, r0, r4
    bx lr
.type third, %function
third:
    push {{r3, r4, r5, lr}}
    mov r4, r0
    ldr r5, =variable
    str r2, [r5, #12]
    mov r0, r4
    pop {{r3, r4, r5, pc}}
    .ltorg
.type above, %function
above:
    ldr r1, [sp, #0x100]
    str r0, [sp, #0x100]
    mov r0, r1
    bx lr
.type other_mode, %function
other_mode:
    msr cpsr_c, #0x13
    mov r1, sp
    mov sp, r0
    msr cpsr_c, #0x1f
    mov r0, r1
    bx lr
.type passes_on, %function
passes_on:
    b slow
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    "sixth": {"arguments": ["r0", "r1", "r2", "r3"], "stack_arguments": [0, 1]},
    "wide_sum": {"arguments": ["r0", "r1", "r2", "r3"], "result_high": ["word"], "result_high_read": "yes"},
    "pair": {"arguments": ["r0", "r1"], "result": ["r0"]},
    "rests": {"arguments": ["r0"]},
    "choose": {"arguments": ["r0"], "result": ["u8"], "jumps": [{"address": 4, "cases": 3, "first": 12, "lowest": 0}]},
    "slow": {"arguments": ["r0"]},
    "calls_slow": {"arguments": ["r0"]},
    "unusual": {"arguments": ["r0"]},
    "third": {"arguments": ["r0"]},
    "passes_on": {},
    "other_mode": {"arguments": ["r0"]},
    "above": {"arguments": ["r0"]},
}
SIXTH = "int sixth(int a, int b, int c, int d, int e, int f);\nint sixth(int a, int b, int c, int d, int e, int f)\n{\n%s}\n"
UNUSED = "\t(void)a, (void)b, (void)c, (void)d;\n"


@bench_only
class Witnesses(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        flows = {name: dict(flow) for name, flow in FLOWS.items()}
        self.sample.original(WITNESSES, flows, {"variable": VARIABLE})

    def verdict(self, name: str, text: str, mode: str = "simulated") -> str:
        self.sample.ours(text)
        return self.sample.verdict(name, mode)

    def test_hardware_is_read_in_the_same_order_and_a_loop_that_waits_ends(self) -> None:
        text = (
            "#define A (*(volatile u16 *)0x04000060)\n#define B (*(volatile u16 *)0x04000064)\nint waits(void);\n"
            "int waits(void)\n{\n\twhile (A & 0x1000)\n\t\t;\n\t%s\n}\n"
        )
        self.assertEqual(self.verdict("waits", text % "A = 1;\n\tB = 2;\n\treturn B;"), "equal")
        self.assertEqual(self.verdict("waits", text % "B = 2;\n\tA = 1;\n\treturn B;"), "DIVERGES")
        self.assertEqual(self.verdict("waits", text % "A = 1;\n\tB = 2;\n\treturn 2;"), "DIVERGES")

    def test_arguments_past_the_fourth_register(self) -> None:
        self.assertEqual(self.verdict("sixth", SIXTH % f"{UNUSED}\treturn e + 2 * f;\n"), "equal")
        self.assertEqual(self.verdict("sixth", SIXTH % f"{UNUSED}\treturn f + 2 * e;\n"), "DIVERGES")

    def test_an_argument_that_is_read_and_not_declared(self) -> None:
        text = (SIXTH % f"{UNUSED}\treturn e;\n").replace(", int f", "")
        self.assertEqual(self.verdict("sixth", text), "PROTOTYPE")

    def test_a_register_that_neither_the_map_nor_the_prototype_declares(self) -> None:
        cases = {
            "unusual": ("int unusual(int a);\nint unusual(int a)\n{\n\treturn a;\n}\n", "r4"),
            "third": ("extern int variable[4];\nint third(int a);\nint third(int a)\n{\n\tvariable[3] = 0;\n\treturn a;\n}\n", "r2"),
            "passes_on": ("void slow(int v);\nvoid passes_on(void);\nvoid passes_on(void)\n{\n\tslow(0);\n}\n", "r0"),
        }
        for name, (text, register) in cases.items():
            self.sample.ours(text)
            subject = self.sample.judge().subject(name, "simulated")
            search = Search(subject, 1)
            search.found.pool = [Kept(search.inputs.fresh(), [])]
            search.confirm()
            with self.subTest(name=name):
                self.assertEqual(subject.undeclared, {register})
                self.assertNotEqual(self.sample.verdict(name), "equal")

    def test_a_missing_argument_that_changes_nothing_is_refused(self) -> None:
        self.sample.ours("void slow(int v);\nvoid passes_on(int v);\nvoid passes_on(int v)\n{\n\tslow(v);\n}\n")
        self.assertEqual(self.sample.verdict("passes_on"), "equal")
        self.sample.ours("int third(int a, int b, int c);\nextern int variable[4];\nint third(int a, int b, int c)\n{\n\t(void)b;\n\tvariable[3] = c;\n\treturn a;\n}\n")
        self.assertEqual(self.sample.verdict("third"), "equal")

    def test_numbers_of_64_bits(self) -> None:
        text = "s64 wide_sum(s64 a, s64 b);\ns64 wide_sum(s64 a, s64 b)\n{\n\treturn %s;\n}\n"
        self.assertEqual(self.verdict("wide_sum", text % "a + b"), "equal")
        self.assertEqual(self.verdict("wide_sum", text % "(a & ~0xffffffffLL) + (b & ~0xffffffffLL) + (u32)(a + b)"), "DIVERGES")

    def test_a_structure_of_eight_bytes_comes_back_through_a_pointer(self) -> None:
        text = "struct two { int a, b; };\nstruct two pair(int v);\nstruct two pair(int v)\n{\n\treturn (struct two){ v, v + %d };\n}\n"
        self.assertEqual(self.verdict("pair", text % 1), "equal")
        self.assertEqual(self.verdict("pair", text % 2), "DIVERGES")

    def test_a_store_that_puts_back_the_same_value_is_seen(self) -> None:
        text = "extern int variable[2];\nvoid rests(int v);\nvoid rests(int v)\n{\n\tvariable[0] = v;\n%s}\n"
        self.assertEqual(self.verdict("rests", text % "\tvariable[1] = 5;\n"), "equal")
        self.assertEqual(self.verdict("rests", text % ""), "DIVERGES")

    def test_a_function_that_never_ends_is_short(self) -> None:
        self.sample.ours("void spins(void);\nvoid spins(void)\n{\n\tfor (;;)\n\t\t;\n}\n")
        report = self.sample.trial("spins", cases=1).report
        self.assertEqual((report.verdict, report.cases), ("SHORT", 0))

    def test_every_case_of_a_table_is_taken_or_the_verdict_is_partial(self) -> None:
        text = "int choose(u32 v);\nint choose(u32 v)\n{\n\tswitch (v) {\n\tcase 0:\n\t\treturn 10;\n\tcase 1:\n\t\treturn %d;\n\tcase 2:\n\t\treturn 30;\n\t}\n\treturn 0;\n}\n"
        self.assertEqual(self.verdict("choose", text % 21), "equal")
        self.assertEqual(self.verdict("choose", text % 22), "DIVERGES")
        self.sample.ours((text % 21).replace("u32 v", "u32 only").replace("(v)", "(only)"))
        self.sample.write("rom/eur/ranges.txt", "parameter only 0 1 : the callers pass a flag\n")
        report = self.sample.trial("choose").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(" ".join(report.reasons), r"never seen: 0x\w+ case 2 .*never executed")

    def test_an_outcome_said_infeasible_and_reached_is_refused(self) -> None:
        self.sample.ours("int choose(u32 v);\nint choose(u32 v)\n{\n\treturn v == 0 ? 10 : v == 1 ? 21 : v == 2 ? 30 : 0;\n}\n")
        self.assertEqual(self.sample.verdict("choose"), "equal")
        first = self.sample.functions["choose"] + 12
        self.sample.write("rom/eur/infeasible.txt", f"choose {first + 4:#010x} taken : nobody passes one\n")
        report = self.sample.trial("choose").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(report.reasons[0], "is said infeasible and is reached")

    def test_every_seed_must_give_its_cases(self) -> None:
        self.sample.ours("int choose(u32 v);\nint choose(u32 v)\n{\n\treturn v == 0 ? 10 : v == 1 ? 21 : v == 2 ? 30 : 0;\n}\n")
        with patch("bench.judge.Search.run", side_effect=[Findings(valid=count) for count in (900, 3, 900, 900)]):
            self.assertEqual(self.sample.verdict("choose", cases=500), "SHORT")

    def test_with_real_callees_a_named_one_can_be_simulated(self) -> None:
        text = "void slow(int v);\nint calls_slow(int v);\nint calls_slow(int v)\n{\n\tslow(v%s);\n\treturn v + 1;\n}\n"
        self.sample.ours(text % "")
        whole = self.sample.trial("calls_slow", "real", 60).report
        cut = self.sample.trial("calls_slow", "real", 600, ["slow"]).report
        self.assertEqual((whole.cases, cut.verdict, cut.stopped_at), (60, "equal", ["slow"]))
        self.sample.ours(text % " + 1")
        self.assertEqual(self.sample.trial("calls_slow", "real", 600, ["slow"]).report.verdict, "DIVERGES")
        self.assertEqual(self.sample.trial("calls_slow", "real", 60).report.verdict, "DIVERGES")

    def test_two_runs_give_the_same_report(self) -> None:
        self.sample.ours("int choose(u32 v);\nint choose(u32 v)\n{\n\treturn v == 0 ? 10 : v == 1 ? 21 : v == 2 ? 30 : 0;\n}\n")
        shown = []
        for _ in range(2):
            trial = self.sample.trial("choose")
            shown.append((replace(trial.report, seconds=0.0), trial.kept))
        self.assertEqual(shown[0], shown[1])

    def test_only_what_new_processors_replay_is_covered(self) -> None:
        self.sample.ours("int choose(u32 v);\nint choose(u32 v)\n{\n\treturn v == 0 ? 10 : v == 1 ? 21 : v == 2 ? 30 : 0;\n}\n")
        subject = self.sample.judge().subject("choose", "simulated")
        search = Search(subject, 1)
        for _ in range(50):
            search.step()
        self.assertTrue(subject.coverage.seen)
        search.found.pool = search.found.pool[:1]
        search.confirm()
        self.assertLess(subject.confirmed.seen, subject.coverage.seen)

    def test_new_processors_do_not_pile_up(self) -> None:
        self.sample.ours("int above(int v);\nint above(int v)\n{\n\treturn v;\n}\n")
        subject = self.sample.judge().subject("above", "real")
        held = []
        for _ in range(5):
            for _ in range(32):
                subject.renew()
            held.append(int(Path("/proc/self/statm").read_text().split()[1]))
        self.assertLess(held[-1] - held[1], held[1] // 4)

    def test_the_last_page_is_nowhere(self) -> None:
        self.sample.ours("void rests(int v);\nvoid rests(int v)\n{\n\t(void)v;\n}\n")
        subject = self.sample.judge().subject("rests", "simulated")
        for address in (0xFFFFF000, 0xFFFFFC98, 0xFFFFFFFC):
            case = replace(Search(subject, 1).inputs.fresh(), memory=((address, 1, 4),))
            self.assertEqual({subject.play(case).fault for _ in range(5)}, {"end of the memory"})
        self.assertIsNone(subject.play(replace(case, memory=((0xFFFFEFFC, 1, 4),))).fault)

    def test_a_case_leaves_nothing_to_the_next(self) -> None:
        self.sample.ours("int above(int v);\nint above(int v)\n{\n\treturn v;\n}\n")
        subject = self.sample.judge().subject("above", "real")
        case = Search(subject, 1).inputs.fresh()
        results = {subject.play(replace(case, registers=(value, 0, 0, 0))).result for value in (5, 6, 7)}
        self.assertEqual(len(results), 1)

    def test_a_case_leaves_no_register_of_another_mode_to_the_next(self) -> None:
        self.sample.ours("int other_mode(int v);\nint other_mode(int v)\n{\n\treturn v;\n}\n")
        subject = self.sample.judge().subject("other_mode", "real")
        case = Search(subject, 1).inputs.fresh()
        results = {subject.play(replace(case, registers=(value, 0, 0, 0))).result for value in (5, 6, 7)}
        self.assertEqual(len(results), 1)

    def test_a_difference_must_show_again_on_new_processors(self) -> None:
        self.sample.ours("int choose(u32 v);\nint choose(u32 v)\n{\n\treturn v == 0 ? 11 : v == 1 ? 21 : v == 2 ? 30 : 0;\n}\n")
        subject = self.sample.judge().subject("choose", "simulated")
        search = Search(subject, 1)
        held = subject.original
        case = replace(search.inputs.fresh(), registers=(0, 0, 0, 0))
        self.assertIsNotNone(again(subject, case))
        self.assertIsNone(again(subject, replace(case, registers=(1, 0, 0, 0))))
        self.assertIs(subject.original, held)


if __name__ == "__main__":
    unittest.main()
