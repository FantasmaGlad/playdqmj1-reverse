from __future__ import annotations

import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.carried import part_of_row, row_of_part
    from bench.judge import Plan, Report
    from bench.search import Budget, Search
    from bench.storm import Trials
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

HANDLED = """
.type wide_limit, %function
wide_limit:
    subs r2, r0, r2
    sbcs r3, r1, r3
    movlt r0, #0
    movge r0, #1
    bx lr
.type store_if, %function
store_if:
    cmp r1, #0
    strne r0, [r1]
    bx lr
.type past_limit, %function
past_limit:
    mul r3, r0, r1
    asr r3, r3, #12
    cmp r3, r2
    movgt r0, #1
    movle r0, #0
    bx lr
.type half_product, %function
half_product:
    smulbb r0, r0, r1
    bx lr
.type half_word, %function
half_word:
    ldrh r0, [r0]
    bx lr
.type twice_past, %function
twice_past:
    lsl r0, r0, #1
    cmp r0, #5
    movge r0, #1
    movlt r0, #0
    bx lr
.type put_back, %function
put_back:
    ldr r1, [r0]
    str r1, [r0]
    bx lr
.type far_limit, %function
far_limit:
    ldr r2, =0x12345678
    add r0, r0, r1
    cmp r0, r2
    movge r0, #1
    movlt r0, #0
    bx lr
    .ltorg
.type halved, %function
halved:
    lsrs r2, r0, #1
    cmpeq r1, #5
    moveq r0, #7
    movne r0, #0
    bx lr
.type level, %function
level:
    ldrb r0, [r0, #1]
    cmp r0, #7
    movhi r0, #7
    bx lr
"""
FLOWS = {
    "wide_limit": {"arguments": ["r0", "r1", "r2", "r3"], "result": ["bool"]},
    "store_if": {"arguments": ["r0", "r1"]},
    "past_limit": {"arguments": ["r0", "r1", "r2"], "result": ["bool"]},
    "half_product": {"arguments": ["r0", "r1"]},
    "half_word": {"arguments": ["r0"], "result": ["u16"]},
    "twice_past": {"arguments": ["r0"], "result": ["bool"]},
    "put_back": {"arguments": ["r0"]},
    "far_limit": {"arguments": ["r0", "r1"], "result": ["bool"]},
    "halved": {"arguments": ["r0", "r1"]},
    "level": {"arguments": ["r0"], "result": ["u8"]},
}


@bench_only
class Comparisons(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(HANDLED, FLOWS)

    def check(self, name: str, right: str, wrong: str) -> None:
        self.sample.ours(right)
        report = self.sample.trial(name).report
        self.assertEqual(report.verdict, "equal", report.reasons)
        self.sample.ours(wrong)
        self.assertEqual(self.sample.verdict(name), "DIVERGES")

    def test_the_equality_of_two_wide_numbers_is_reached(self) -> None:
        text = "bool wide_limit(s64 a, s64 b);\nbool wide_limit(s64 a, s64 b)\n{\n\treturn a %s b;\n}\n"
        self.check("wide_limit", text % ">=", text % ">")

    def test_two_wide_numbers_are_equal_by_both_halves(self) -> None:
        self.sample.ours("bool wide_limit(s64 a, s64 b);\nbool wide_limit(s64 a, s64 b)\n{\n\treturn a >= b;\n}\n")
        subject = self.sample.judge().subject("wide_limit", "simulated")
        high, case = self.sample.functions["wide_limit"] + 4, Search(subject, 1).inputs.fresh()
        for registers, distance in (((7, 1, 5, 1), 2), ((5, 1, 5, 1), 0), ((5, 1, 6, 1), -1), ((5, 2, 5, 1), 1 << 32)):
            subject.play(replace(case, registers=registers))
            self.assertEqual(subject.watch.distances[high], [distance])

    def test_a_null_pointer_is_given_where_the_original_tests_it(self) -> None:
        text = "void store_if(int v, int *to);\nvoid store_if(int v, int *to)\n{\n\t%s*to = v;\n}\n"
        self.check("store_if", text % "if (to)\n\t\t", text % "")

    def test_the_exact_limit_of_a_computed_value_is_reached(self) -> None:
        text = "bool past_limit(int a, int b, int c);\nbool past_limit(int a, int b, int c)\n{\n\treturn a * b >> 12 %s c;\n}\n"
        self.check("past_limit", text % ">", text % ">=")

    def test_an_equality_that_no_draw_would_find_is_solved(self) -> None:
        text = "bool far_limit(int a, int b);\nbool far_limit(int a, int b)\n{\n\treturn a + b %s 0x12345678;\n}\n"
        self.check("far_limit", text % ">=", text % ">")

    def test_a_product_of_halves_is_not_a_product_of_words(self) -> None:
        text = "int half_product(int a, int b);\nint half_product(int a, int b)\n{\n\treturn %sa * %sb;\n}\n"
        self.check("half_product", text % ("(s16)", "(s16)"), text % ("", "(s16)"))

    def test_a_word_read_at_the_address_of_a_half_word_is_refused(self) -> None:
        text = "u16 half_word(const u16 *at);\nu16 half_word(const u16 *at)\n{\n\treturn *(const %s *)at;\n}\n"
        self.check("half_word", text % "u16", text % "volatile u32")

    def test_an_equality_is_noted_before_the_comparison_that_it_allows(self) -> None:
        text = "int halved(unsigned v, int w);\nint halved(unsigned v, int w)\n{\n\treturn v >> 1 == 0 && w == %d ? 7 : 0;\n}\n"
        self.check("halved", text % 5, text % 6)

    def test_an_equality_never_reached_is_partial_until_it_is_explained(self) -> None:
        self.sample.ours("bool twice_past(int v);\nbool twice_past(int v)\n{\n\treturn (int)((u32)v << 1) >= 5;\n}\n")
        report = self.sample.trial("twice_past").report
        at = f"{self.sample.functions['twice_past'] + 4:#010x}"
        self.assertEqual((report.verdict, report.reasons), ("PARTIAL", [f"comparisons never seen at equality: {at}"]))
        self.sample.write("rom/eur/infeasible.txt", f"twice_past {at} equal : a double is never odd\n")
        self.assertEqual(self.sample.verdict("twice_past"), "equal")

    def test_an_equality_said_impossible_and_reached_is_refused(self) -> None:
        self.sample.ours("bool past_limit(int a, int b, int c);\nbool past_limit(int a, int b, int c)\n{\n\treturn a * b >> 12 > c;\n}\n")
        start = self.sample.functions["past_limit"]
        for at, cause in ((start + 8, "is reached"), (start + 4, "has no such outcome")):
            self.sample.write("rom/eur/infeasible.txt", f"past_limit {at:#010x} equal : it seems so\n")
            report = self.sample.trial("past_limit").report
            self.assertEqual(report.verdict, "PARTIAL")
            self.assertRegex(report.reasons[0], cause)

    def test_a_cell_that_one_side_reads_needs_three_cases(self) -> None:
        found = [Trials(valid, is_one_sided=is_one_sided).is_unproved for is_one_sided, valid in ((True, 2), (True, 3), (False, 0), (False, 1))]
        self.assertEqual(found, [True, False, True, False])

    def test_a_store_that_never_changes_memory_is_partial(self) -> None:
        self.sample.ours("void put_back(volatile int *at);\nvoid put_back(volatile int *at)\n{\n\t*at = *at;\n}\n")
        report = self.sample.trial("put_back").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("stores never seen to change memory", report.reasons[0])

    def test_a_bound_holds_for_every_value_of_its_field(self) -> None:
        self.sample.ours("int level(const u8 *at);\nint level(const u8 *at)\n{\n\treturn at[1];\n}\n")
        self.assertEqual(self.sample.verdict("level"), "DIVERGES")
        self.sample.write("rom/eur/domains.txt", "* 0x02300000 4 0x40000 1 2 7 : its only writer stops at seven\n")
        report = self.sample.trial("level").report
        self.assertEqual((report.verdict, report.reached), ("PARTIAL", 1))
        self.assertEqual(report.touched, ["* 0x02300000 4 262144 1 2 7"])


CALLING = f"""
.type callee, %function
callee:
    bx lr
.type rereads, %function
rereads:
    push {{r4, lr}}
    ldr r4, =variable
    ldr r0, [r4]
    bl callee
    ldr r0, [r4]
    add r0, r0, #1
    pop {{r4, pc}}
    .ltorg
.type keeps, %function
keeps:
    push {{r4, lr}}
    ldr r4, =variable
    ldr r4, [r4]
    mov r0, r4
    bl callee
    mov r0, r4
    pop {{r4, pc}}
    .ltorg
.type stores_first, %function
stores_first:
    push {{r4, lr}}
    ldr r4, =variable
    str r0, [r4, #4]
    bl callee
    pop {{r4, pc}}
    .ltorg
.set variable, {VARIABLE:#x}
"""


@bench_only
class ReadingsAfterACall(unittest.TestCase):
    REREADS = "extern int variable;\nvoid callee(int v);\nint rereads(void);\nint rereads(void)\n{\n%s\n}\n"
    KEEPS = "extern int variable;\nvoid callee(int v);\nint keeps(void);\nint keeps(void)\n{\n%s\n}\n"

    def setUp(self) -> None:
        self.sample = Sample(self)
        flows = {"callee": {"arguments": ["r0"], "result": ["r0"]}}
        self.sample.original(CALLING, flows, {"variable": VARIABLE})

    def test_the_order_and_the_number_of_calls(self) -> None:
        text = "extern int variable[2];\nvoid callee(int v);\nvoid stores_first(int v);\nvoid stores_first(int v)\n{\n%s}\n"
        self.sample.ours(text % "\tvariable[1] = v;\n\tcallee(v);\n")
        self.assertEqual(self.sample.verdict("stores_first"), "equal")
        for wrong in ("\tcallee(v);\n\tvariable[1] = v;\n", "\tvariable[1] = v;\n\tcallee(v);\n\tcallee(v);\n", "\tvariable[1] = v;\n"):
            self.sample.ours(text % wrong)
            with self.subTest(wrong=wrong):
                self.assertEqual(self.sample.verdict("stores_first"), "DIVERGES")

    def test_a_value_kept_instead_of_being_read_again_is_refused(self) -> None:
        self.sample.ours(self.REREADS % "\tint v = variable;\n\n\tcallee(v);\n\treturn v + 1;")
        self.assertEqual(self.sample.verdict("rereads"), "equal")
        report = self.sample.trial("rereads", "strict").report
        self.assertEqual(report.verdict, "DIVERGES")
        self.assertRegex(report.reasons[0], r"^strict rereads variable\+0x0 0x0200\w+ is not justified$")
        self.sample.ours(self.REREADS % "\tcallee(variable);\n\treturn variable + 1;")
        self.assertEqual(self.sample.verdict("rereads", "strict"), "equal")

    def test_a_value_read_again_instead_of_being_kept_is_refused(self) -> None:
        self.sample.ours(self.KEEPS % "\tcallee(variable);\n\treturn variable;")
        self.assertEqual(self.sample.verdict("keeps", "strict"), "DIVERGES")

    def test_a_justified_difference_hides_no_other(self) -> None:
        kept = "\tint v = variable;\n\n\tcallee(v);\n\treturn v + 1;"
        self.sample.ours(self.REREADS % kept)
        site = self.sample.trial("rereads", "strict").report.reasons[0].split()[3]
        self.sample.write("rom/eur/justified.txt", f"strict rereads variable+0x0 {site} : the callee writes nothing\n")
        self.assertEqual(self.sample.verdict("rereads", "strict"), "equal")
        self.sample.write("rom/eur/justified.txt", f"strict rereads variable+0x4 {site} : the callee writes nothing\n")
        self.assertEqual(self.sample.verdict("rereads", "strict"), "DIVERGES")

    def of_four_seeds(self, *blind: int) -> Report:
        plan, parts = Plan((1, 2, 3, 4), Budget(200, 100.0), 200), []
        for seed in plan.seeds:
            with patch("bench.storm.Strict._value", side_effect=lambda _turn, held, _size: held) if seed in blind else nullcontext():
                parts.append(part_of_row(row_of_part(self.sample.judge().play("rereads", "strict", plan, seed))))
        return self.sample.judge().conclude("rereads", "strict", plan, parts).report

    def test_what_one_seed_of_strict_sees_holds_for_the_four(self) -> None:
        self.sample.ours(self.REREADS % "\tint v = variable;\n\n\tcallee(v);\n\treturn v + 1;")
        for blind in ((), (1, 2, 4)):
            with self.subTest(blind=blind):
                self.sample.write("rom/eur/justified.txt", "")
                report = self.of_four_seeds(*blind)
                self.assertEqual((report.verdict, len(report.reasons), report.counts["strict"]), ("DIVERGES", 1, 1), report.reasons)
                self.assertRegex(report.reasons[0], r"^strict rereads variable\+0x0 0x0200\w+ is not justified$")
                line = report.reasons[0].removesuffix(" is not justified")
                self.sample.write("rom/eur/justified.txt", f"{line} : the callee writes nothing\n")
                self.assertEqual((again := self.of_four_seeds(*blind)).verdict, "equal", again.reasons)
        self.sample.write("rom/eur/justified.txt", "")
        self.sample.ours(self.REREADS % "\tcallee(variable);\n\treturn variable + 1;")
        self.assertEqual((report := self.of_four_seeds(1, 2, 4)).verdict, "equal", report.reasons)
        report = self.of_four_seeds(1, 2, 3, 4)
        self.assertEqual((report.verdict, len(report.reasons)), ("PARTIAL", 1), report.reasons)

    def test_a_comparison_stopped_by_the_clock_is_short(self) -> None:
        self.sample.ours(self.REREADS % "\tcallee(variable);\n\treturn variable + 1;")
        with patch("bench.judge.MOST_WORK", -1):
            self.assertEqual(self.sample.verdict("rereads", "strict"), "SHORT")

    def test_a_justification_without_a_difference_is_refused(self) -> None:
        self.sample.ours(self.REREADS % "\tcallee(variable);\n\treturn variable + 1;")
        start = self.sample.functions["rereads"]
        self.sample.write("rom/eur/justified.txt", f"strict rereads variable+0x0 {start + 12:#010x} : it was so before\n")
        report = self.sample.trial("rereads", "strict").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("never seen", report.reasons[0])


STACKED = """
.type fill, %function
fill:
    mov r1, #1
    str r1, [r0]
    str r1, [r0, #4]
    str r1, [r0, #8]
    bx lr
.type use, %function
use:
    bx lr
.type gives, %function
gives:
    push {r4, lr}
    sub sp, sp, #12
    stm sp, {r0, r1, r2}
    mov r0, sp
    bl use
    add sp, sp, #12
    pop {r4, pc}
.type receives, %function
receives:
    push {r4, lr}
    sub sp, sp, #12
    mov r0, sp
    bl fill
    ldm sp, {r0, r1, r2}
    sub r0, r0, r1
    add r0, r0, r2, lsl #1
    add sp, sp, #12
    pop {r4, pc}
"""


@bench_only
class ObjectsOnTheStack(unittest.TestCase):
    GIVES = "void use(const int *at);\nvoid gives(int x, int y, int z);\nvoid gives(int x, int y, int z)\n{\n\tint v[3] = { x, %s };\n\n\tuse(v);\n}\n"
    RECEIVES = "void fill(int *at);\nint receives(void);\nint receives(void)\n{\n\tint v[3];\n\n\tfill(v);\n\treturn v[0] - v[%d] + 2 * v[%d];\n}\n"

    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(STACKED, {
            "fill": {"arguments": ["r0"]}, "use": {"arguments": ["r0"]}, "gives": {"arguments": ["r0", "r1", "r2"]}, "receives": {},
        })

    def ranges(self, *lines: str) -> None:
        self.sample.write("rom/eur/ranges.txt", "".join(f"{line} : a position holds three words\n" for line in sorted(lines)))

    def test_an_array_longer_than_its_pointer_says_is_never_equal(self) -> None:
        self.sample.ours(self.GIVES % "z, y")
        report = self.sample.trial("gives").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("buffer use 0 <bytes> is needed", report.reasons[0])
        self.ranges("buffer use 0 12")
        self.assertEqual(self.sample.verdict("gives"), "DIVERGES")
        self.sample.ours(self.GIVES % "y, z")
        self.assertEqual(self.sample.verdict("gives"), "equal")

    def test_an_array_filled_by_a_callee_needs_its_size(self) -> None:
        self.sample.ours(self.RECEIVES % (1, 2))
        self.assertEqual(self.sample.verdict("receives"), "SHORT")
        self.ranges("buffer fill 0 12")
        self.assertEqual(self.sample.verdict("receives"), "equal")
        self.sample.ours(self.RECEIVES % (2, 1))
        self.assertEqual(self.sample.verdict("receives"), "DIVERGES")

    def test_a_size_that_aims_at_no_pointer_is_refused(self) -> None:
        self.sample.ours(self.GIVES % "y, z")
        for line in ("buffer use 1 12", "buffer gives 0 12"):
            self.ranges(line)
            with self.assertRaisesRegex(Exception, "does not aim at a pointer"):
                self.sample.trial("gives")


if __name__ == "__main__":
    unittest.main()
