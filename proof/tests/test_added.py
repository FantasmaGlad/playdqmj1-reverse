from __future__ import annotations

import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.above import ABOVE
    from bench.search import Search
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

ORIGINAL = """
.type asks, %function
asks:
    bx lr
.type plain, %function
plain:
    add r0, r0, #3
    bx lr
.type field, %function
field:
    ldr r0, [r0, #4]
    add r0, r0, #3
    bx lr
.type answered, %function
answered:
    push {r4, lr}
    bl asks
    add r0, r0, #3
    pop {r4, pc}
.type pair, %function
pair:
    add r0, r0, r1
    bx lr
.type counts, %function
counts:
    subs r0, r0, #1
    bne counts
    bx lr
.type spills, %function
spills:
    cmp r0, #5
    moveq r4, #0
    add r0, r0, #3
    bx lr
.type picked, %function
picked:
    sub r0, r0, #300
    cmp r0, #4
    addls pc, pc, r0, lsl #2
    b 9f
    b 1f
    b 2f
    b 3f
    b 9f
    b 1f
1:  mov r0, #11
    bx lr
2:  mov r0, #29
    bx lr
3:  mov r0, #5
    bx lr
9:  mov r0, #0
    bx lr
"""
ONE = {"arguments": ["r0"]}
FLOWS = {
    "asks": ONE, "counts": ONE, "spills": ONE, "plain": ONE, "field": ONE, "answered": ONE, "pair": {"arguments": ["r0", "r1"]},
    "picked": {**ONE, "jumps": [{"address": 8, "cases": 5, "first": 16, "lowest": 300}]},
}
PLAIN = "int plain(int v);\n%sint plain(int v)\n{\n%s\treturn v + 3;\n}\n"
FIELD = "struct s { int a, b; };\nint field(const struct s *p);\nint field(const struct s *p)\n{\n%s\treturn p->b + 3;\n}\n"
ANSWERED = "int asks(int v);\nint answered(int v);\nint answered(int v)\n{\n\tint got = asks(v);\n\n%s\treturn got + 3;\n}\n"
PAIR = "int pair(int v, int w);\nint pair(int v, int w)\n{\n%s\treturn v + w;\n}\n"
PICKED = "int picked(int v);\nint picked(int v)\n{\n\tswitch (v) {\n\tcase 300:\n\tcase 304:\n\t\treturn 11;\n\tcase 301:\n\t\treturn 29;\n\tcase 302:\n\t\treturn 5;\n%s\t}\n\treturn 0;\n}\n"
AWAY = "\t\treturn 0;\n"
HELPER = "static __attribute__((noinline)) int odd(int v)\n{\n\treturn v == 0x1f5 ? 9 : v;\n}\n\n"
SWITCH = "\tswitch (v) {\n" + "".join(f"\tcase {500 + rank}:\n\t\treturn asked({rank});\n" for rank in range(7)) + "\t}\n"
ASKED = "static __attribute__((noinline)) int asked(int v)\n{\n\treturn v * 77;\n}\n\n"
SHAPES = {
    "an equality": ("plain", PLAIN % ("", "\tif (v == 0x1f5)\n" + AWAY)),
    "a bound above": ("plain", PLAIN % ("", "\tif (v > 0x31f5)\n" + AWAY)),
    "a bound below": ("plain", PLAIN % ("", "\tif (v < -0x31f5)\n" + AWAY)),
    "a bound that few values pass": ("plain", PLAIN % ("", "\tif (v > 0x7ffffff3)\n" + AWAY)),
    "sixteen bits": ("plain", PLAIN % ("", "\tif (v == 0xbee5)\n" + AWAY)),
    "thirty-two bits": ("plain", PLAIN % ("", "\tif (v == 0x12345678)\n" + AWAY)),
    "thirty-two bits with their sign": ("plain", PLAIN % ("", "\tif ((u32)v == 0x89abcdefu)\n" + AWAY)),
    "a switch": ("plain", PLAIN % (ASKED, SWITCH)),
    "a static helper": ("plain", (PLAIN % (HELPER, "")).replace("return v + 3", "return odd(v) + 3")),
    "a sum without a branch": ("plain", (PLAIN % ("", "")).replace("v + 3", "v + 3 + (v == 0x1f5)")),
    "a half of the word": ("plain", PLAIN % ("", "\tif ((u16)v == 0x1f5)\n" + AWAY)),
    "a product": ("plain", PLAIN % ("", "\tif (v * 5 == 0x1f5 * 5)\n" + AWAY)),
    "a field": ("field", FIELD % ("\tif (p->b == 0x1f5)\n" + AWAY)),
    "a pointer that is null": ("field", FIELD % ("\tif (!p)\n" + AWAY)),
    "an answer": ("answered", ANSWERED % ("\tif (got == 0x1f5)\n" + AWAY)),
    "two values at once": ("pair", PAIR % ("\tif (v == 0x1f5 && w == 0x2e75)\n" + AWAY)),
    "a value that only a sum gives": ("pair", PAIR % ("\tif (v * 7 + w * 3 == 0x12345679)\n" + AWAY)),
    "either value": ("pair", PAIR % ("\tif (v == 0x1f5 || v == 0x2e75)\n" + AWAY)),
    "a case of a table": ("picked", PICKED % "\tcase 303:\n\t\treturn 7;\n"),
    "a case past the table": ("picked", PICKED % "\tcase 305:\n\t\treturn 7;\n"),
}
TWICE = "static __attribute__((noinline)) int often(int v)\n{\n\tswitch (v) {\n" + "".join(
    f"\tcase {rank}:\n\t\treturn {rank * rank * 7 + rank};\n" for rank in range(10)
) + "\t}\n\treturn v;\n}\n\n"
MASKED = "static const u8 held[3] = { 9, 4, 7 };\nstatic __attribute__((noipa)) int alone(u32 v)\n{\n\treturn held[v & 15];\n}\n\n"
RIGHT = {
    "plain": PLAIN % ("", ""), "field": FIELD % "", "answered": ANSWERED % "", "pair": PAIR % "", "picked": PICKED % "",
}
ALONE = "static __attribute__((noipa)) int alone(u32 v)\n{\n\treturn %s;\n}\n\n"
CARRIES = "(int)(((unsigned long long)v + v * 5) >> 32) + (int)v"
UNBRANCHED = {"zero": ("v == 3", ""), "negative": ("(int)v >> 31", ""), "carry": (CARRIES, " - (v * (v + 1) & 15)")}
NEVER = PLAIN % ("", "\tif ((u32)v * ((u32)v + 1) & 1)\n" + AWAY)


@bench_only
class AddedByOurs(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS)

    def test_the_right_program_is_equal(self) -> None:
        for name, text in RIGHT.items():
            self.sample.ours(text)
            for mode in ("simulated", "strict", "real"):
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(self.sample.trial(name, mode).report.reasons, [])

    def test_a_case_that_ours_adds_is_a_difference(self) -> None:
        for shape, (name, text) in SHAPES.items():
            self.sample.ours(text)
            with self.subTest(shape=shape):
                self.assertEqual(self.sample.verdict(name, cases=2_500), "DIVERGES")

    def test_an_added_equality_is_seen_in_every_mode(self) -> None:
        for shape in ("an equality", "a field", "an answer"):
            name, text = SHAPES[shape]
            self.sample.ours(text)
            for mode in ("strict", "real"):
                with self.subTest(shape=shape, mode=mode):
                    self.assertEqual(self.sample.verdict(name, mode, 2_500), "DIVERGES")


@bench_only
class OutcomesOfOurs(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS)
        self.sample.ours(NEVER)

    def reasons(self, mode: str = "simulated") -> list[str]:
        return self.sample.trial("plain", mode, 800).report.reasons

    def excuse(self, *lines: str) -> None:
        self.sample.write("rom/eur/justified.txt", "".join(f"{line} : one of two neighbours is even\n" for line in sorted(lines)))

    def test_an_outcome_never_taken_names_its_place(self) -> None:
        for mode in ("simulated", "strict"):
            told = self.reasons(mode)
            self.assertEqual(len(told), 2, told)
            self.assertIn("1 more, which most often follow from these", told[1])
            self.assertRegex(told[0], r"^never seen in ours: 0x026000\w\w, ours plain [0-9a-f]{16} plain\+0x\w+ (taken|passed)$")

    def test_a_result_without_a_branch_that_never_changes_is_named(self) -> None:
        for outcome, (result, rest) in UNBRANCHED.items():
            text = PLAIN % (ALONE % result, "")
            self.sample.ours(text.replace("return v + 3", f"return v + 3 + alone(v * (v + 1) & 15){rest}"))
            with self.subTest(outcome=outcome):
                told = self.reasons()
                self.assertEqual(len(told), 1, told)
                self.assertRegex(told[0], rf"alone\+0x\w+ {outcome}$")

    def test_an_outcome_is_justified_for_one_object(self) -> None:
        line = self.reasons()[0].split(", ")[1]
        self.excuse(line)
        for mode in ("simulated", "strict"):
            self.assertEqual(self.reasons(mode), [])
        self.sample.ours(NEVER.replace("(u32)v + 1", "(u32)v + 5"))
        told = self.reasons()
        self.assertIn("is justified for another object", told[0])
        self.assertIn("never seen in ours", told[1])

    def test_a_line_that_serves_nothing_is_refused(self) -> None:
        line = self.reasons()[0].split(", ")[1]
        seen = line.replace("taken", "PASSED").replace("passed", "taken").replace("PASSED", "passed")
        for other, cause in ((seen, "is justified and is seen"), (line.replace("plain+0x", "plain+0x7"), "there is no such outcome")):
            self.excuse(line, other)
            told = self.reasons()
            self.assertEqual(len([each for each in told if cause in each]), 1, told)

    def test_a_line_that_follows_from_another_is_refused(self) -> None:
        line = self.reasons()[0].split(", ")[1]
        subject = self.sample.judge().subject("plain", "simulated")
        never = [goal for goal in subject.mine.whole.goals if " ".join(subject.mine.told(goal)) != " ".join(line.split()[3:])]
        others = [" ".join((*line.split()[:3], *subject.mine.told(goal))) for goal in never]
        causes, raised = [], []
        for goal, other in zip(never, others, strict=True):
            self.excuse(line, other)
            told = raised if goal[2].startswith(ABOVE) else causes
            told += [each.partition(" is justified and ")[2] for each in self.reasons()]
        self.assertEqual(sorted(causes), ["follows from the other lines"] + ["is seen"] * 2)
        self.assertEqual(sorted(raised), ["follows from the other lines", "is seen"])

    def test_a_lost_bit_follows_from_the_side_that_it_needs(self) -> None:
        mine = self.sample.judge().subject("plain", "simulated").mine
        test = next(goal[1] for goal in mine.whole.goals if goal[2] == f"{ABOVE}1")
        reader = min(at for at, lasts in mine.whole.feeds.items() if test in lasts)
        kept = {}
        for side in ("taken", "passed"):
            goals = mine.walk(frozenset({("ours", reader, side, test)})).goals
            kept[side] = {goal[2] for goal in goals if goal[1] == test and goal[2].startswith(ABOVE)}
        self.assertEqual(sorted(map(sorted, kept.values())), [[f"{ABOVE}0"], [f"{ABOVE}1"]])

    def test_a_table_is_read_no_further_than_its_end(self) -> None:
        self.sample.ours(PLAIN % (MASKED, "\tif (alone(v < 0 ? 0 : v > 2 ? 2 : v) == 5)\n\t\treturn 0;\n"))
        told = self.reasons()
        self.assertEqual([each for each in told if "entry-" in each], [])

    def test_the_cases_that_no_value_picks_are_named_together(self) -> None:
        self.sample.ours(PLAIN % (TWICE, "\tif (often(v * (v + 1) & 15) == 12345)\n\t\treturn 0;\n"))
        told = self.reasons()
        self.assertRegex(told[1], r"often\+0x\w+ entry-1,3,5,7,9$")
        lines = [each.split(", ")[1] for each in told[:2]]
        self.excuse(*lines)
        self.assertEqual(self.reasons(), [])
        self.excuse(lines[0], lines[1].replace("entry-1,3,", "entry-1-3,"))
        self.assertIn("is justified and is seen", self.reasons()[0])
        self.excuse(lines[0], lines[1].replace("entry-1,3,", "entry-3,"))
        self.assertRegex(self.reasons()[0], r"often\+0x\w+ entry-1$")

    def test_an_outcome_behind_another_is_counted(self) -> None:
        deeper = "\tif ((u32)v * ((u32)v + 1) & 1) {\n\t\tif (v > 900)\n\t\t\treturn asked(v);\n\t\treturn 0;\n\t}\n"
        self.sample.ours(PLAIN % (ASKED, deeper))
        told = self.reasons()
        self.assertEqual(len(told), 2, told)
        self.assertRegex(told[1], r"[2-9] more, which most often follow from these")


@bench_only
class FalseDifferences(unittest.TestCase):
    COUNTS = "int counts(int v);\nint counts(int v)\n{\n\tdo\n\t\t__asm__ volatile(\"nop\");\n\twhile (%s);\n\treturn v;\n}\n"
    SPILLS = "int spills(int v);\nint spills(int v)\n{\n\treturn v + %d;\n}\n"

    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS)

    def compare(self, name: str, text: str, value: int) -> tuple[str | None, str | None]:
        self.sample.ours(text)
        subject = self.sample.judge().subject(name, "simulated")
        verdict = subject.compare(replace(Search(subject, 1).inputs.fresh(), registers=(value, 0, 0, 0)))
        return verdict.difference, verdict.discarded

    def test_a_loop_longer_than_the_original_is_not_endless(self) -> None:
        self.assertEqual(self.compare("counts", self.COUNTS % "--v", 80_000), (None, None))
        self.assertEqual(self.compare("counts", self.COUNTS % "1", 80_000), ("ours: endless", None))

    def test_a_case_where_the_original_loses_a_register_is_left_aside(self) -> None:
        lost = "the original loses a saved register or the stack"
        self.assertEqual(self.compare("spills", self.SPILLS % 3, 5), (None, lost))
        self.assertEqual(self.compare("spills", self.SPILLS % 3, 6), (None, None))
        self.assertIsNotNone(self.compare("spills", self.SPILLS % 4, 6)[0])


if __name__ == "__main__":
    unittest.main()
