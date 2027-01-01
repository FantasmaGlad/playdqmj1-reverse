from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from tests.needs import bench_only

try:
    from bench import keys
    from bench.errors import Refused
    from bench.ours import ENTRY
    from bench.results import Results
    from bench.search import Search
    from bench.written import Written
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

LOADS = {"u8": "ldrb", "u16": "ldrh", "u32": "ldr"}
ONE_OF = "cmp r0, #103\n    cmpne r0, #125\n    moveq r0, #1\n    movne r0, #0\n    bx lr"
TRIPLED = "cmp r0, #{end}\n    movhs r0, #0\n    addlo r0, r0, r0, lsl #1\n    addlo r0, r0, #1\n    bx lr"
FIRST_APART = """cmp r0, #40
    movhs r0, #0
    bxhs lr
    cmp r0, #3
    add r0, r0, r0, lsl #1
    add r0, r0, #1
    addls r0, r0, #100
    bx lr"""
PLAIN = "add r0, r0, #3\n    bx lr"
HEAD = "struct s { int a; %s b; };\nint f(const struct s *p);\n"
BODY = "int f(const struct s *p)\n{\n%s}\n"
CHAIN = BODY % "\treturn p->b == 103 || p->b == %s || p->b == 125;\n"
SWITCH = BODY % "\tswitch (p->b) {\n\tcase 103:\n\tcase 114:\n\tcase 125:\n\t\treturn 1;\n\t}\n\treturn 0;\n"
ADDED = {
    "a chain": CHAIN % "114",
    "a switch": SWITCH,
    "a macro": "#define BASE 110\n#define KIND (BASE + 4)\n" + CHAIN % "KIND",
    "an enumeration": "enum kind { FIRST = 112, SECOND, THIRD };\n" + CHAIN % "THIRD",
    "a helper": "static inline int is_kind(u32 v)\n{\n\treturn v == 114;\n}\n" + (CHAIN % "114").replace("p->b == 114", "is_kind(p->b)"),
    "a constant": "static const int kind = 114;\n" + CHAIN % "kind",
}
GUARDED = BODY % "\t%s t%s = { %s };\n\n\tif (p->b >= %d)\n\t\treturn 0;\n%s\treturn %s;\n"
APART = "\tif (p->b < 4)\n\t\treturn t[p->b] + 100;\n"
ANSWERED = "\tif (p->b <= 3)\n\t\treturn p->b * 3 + 101;\n"
HELPER = "static __attribute__((noipa)) int alone(u32 v)\n{\n%s}\n\n"
CASES = "\tswitch (v) {\n" + "".join(f"\tcase {rank}:\n\t\treturn other(v) + {rank * rank * 7};\n" for rank in range(8)) + "\t}\n\treturn 0;\n"
OTHER = "static __attribute__((noipa, unused)) int other(int v)\n{\n\treturn v;\n}\n\n"


def tripled(count: int, wrong: int | None = None) -> str:
    return ", ".join(str(rank * 3 + 1 + 50 * (rank == wrong)) for rank in range(count))


def table(kind: str = "static const u8", shape: str = "[40]", end: int = 40, apart: str = "", read: str = "t[p->b]", wrong: int | None = None) -> str:
    return GUARDED % (kind, shape, tripled(40, wrong), end, apart, read)


ROWS = ", ".join(["{ 7, 7, 7, 7 }"] * 10)


@bench_only
class Followed(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def given(self, original: str, text: str, kind: str = "u32") -> None:
        self.sample.original(f".type f, %function\nf:\n    {LOADS[kind]} r0, [r0, #4]\n    {original}", {"f": {"arguments": ["r0"]}})
        self.sample.ours(HEAD % kind + text)

    def told(self, mode: str = "simulated") -> tuple[str, list[str]]:
        report = self.sample.trial("f", mode).report
        return report.verdict, report.reasons

    def excuse(self, *lines: str) -> None:
        self.sample.write("rom/eur/justified.txt", "".join(f"{line} : no value of the game reaches it\n" for line in sorted(lines)))


class ValuesOfTheText(Followed):
    def test_a_value_that_the_compiler_folds_is_played(self) -> None:
        for kind in LOADS:
            for shape in ("a chain", "a switch"):
                self.given(ONE_OF, ADDED[shape], kind)
                for mode in ("simulated", "strict", "real"):
                    with self.subTest(kind=kind, shape=shape, mode=mode):
                        self.assertEqual(self.told(mode)[0], "DIVERGES")

    def test_a_value_is_played_wherever_it_is_written(self) -> None:
        for shape, text in ADDED.items():
            self.given(ONE_OF, text)
            with self.subTest(shape=shape):
                self.assertEqual(self.told("strict")[0], "DIVERGES")

    def test_the_values_of_a_text(self) -> None:
        text = Written(
            "enum { A = 1 << 4, B, C = -(B * 3) / 2 }; static const short held[] = { 300, 0b1100100000 };\n"
            "int far(int v) { return v + 5000; } int in(int v) { return v == 0x1F40 || v == 'z' || v == '\\n'; }\n"
            "int out(int v) { switch (v) { case 600 ... 900: return held[v]; } return in(v) + far(v) + v / 0 + 010 + C + (u8)(70 + B); }\n"
        )
        found = text.values(frozenset({"out"}), frozenset({"far"}))
        for value in (300, 800, 0x1F40, 122, 10, 600, 900, 8, -25, 87):
            with self.subTest(value=value):
                self.assertLessEqual({value - 1, value, value + 1}, found)
        self.assertNotIn(5000, found)


class TablesOfOurs(Followed):
    def test_each_bit_of_a_mask_is_played(self) -> None:
        original = "cmp r0, #3\n    cmpne r0, #25\n    moveq r0, #1\n    movne r0, #0\n    bx lr"
        self.given(original, BODY % "\treturn p->b < 32 && 0x02004008u >> p->b & 1;\n")
        self.assertEqual(self.told("strict")[0], "DIVERGES")

    def test_a_value_set_under_a_condition_is_not_taken_for_sure(self) -> None:
        code = r"cmp %0, #8\n\tmovhs %0, #0\n\tldrb %1, [%2, %0]\n\tcmp %0, #3\n\tldrhsb %1, [%2, %0]"
        text = '\tstatic const u8 t[10] = { 1 };\n\tint at = p->b, got;\n\n'
        text += f'\t__asm__("{code}" : "+r"(at), "=&r"(got) : "r"(t) : "cc");\n\treturn at + got;\n'
        self.given(PLAIN, BODY % text)
        self.assertEqual(len(self.sample.judge().subject("f", "simulated").mine.values.tables), 2)

    def test_two_fields_of_a_table_are_followed(self) -> None:
        rows = ", ".join(f"{{ {rank}, {2 * rank + 1} }}" for rank in range(40))
        text = "\tstatic const struct { s16 x, y; } t[40] = { %s };\n\n\tif (p->b >= 40)\n\t\treturn 0;\n\treturn t[p->b].y + t[p->b].x;\n"
        self.given(TRIPLED.format(end=40), BODY % (text % rows))
        self.assertEqual(self.told(), ("equal", []))

    def test_a_bound_that_does_not_guard_the_access_is_no_bound(self) -> None:
        for wrong, verdict in ((None, "equal"), (37, "DIVERGES")):
            self.given(FIRST_APART, table(apart=APART, wrong=wrong))
            for mode in ("simulated", "strict", "real"):
                with self.subTest(wrong=wrong, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)

    def test_a_justified_entry_hides_no_other(self) -> None:
        self.given(FIRST_APART, table(apart=ANSWERED), "u16")
        verdict, reasons = self.told()
        self.assertEqual((verdict, len(reasons)), ("PARTIAL", 1), reasons)
        self.assertRegex(reasons[0], r" f\+0x\w+ entry-0-3$")
        self.excuse(reasons[0].split(", ")[1])
        self.assertEqual(self.told(), ("equal", []))
        self.given(FIRST_APART, table(apart=ANSWERED, wrong=37), "u16")
        self.assertEqual(self.told()[0], "DIVERGES")

    def test_the_bytes_past_a_bound_are_named_and_can_be_justified(self) -> None:
        self.given(TRIPLED.format(end=30), table(end=30))
        mine = self.sample.judge().subject("f", "simulated").mine
        self.assertEqual([each.count for each in mine.values.tables.values()], [30])
        verdict, reasons = self.told()
        self.assertEqual((verdict, len(reasons)), ("PARTIAL", 1), reasons)
        self.assertRegex(reasons[0], r"never read, beside others that are: ours f [0-9a-f]{16} t\.\d+\+0x0 byte-30-39$")
        line = reasons[0].split(": ")[1]
        self.excuse(line)
        self.assertEqual(self.told(), ("equal", []))
        self.excuse(line.replace("byte-30-39", "byte-31-39"))
        self.assertRegex(self.told()[1][0], r"byte-30$")

    def test_a_byte_that_is_read_is_not_justified(self) -> None:
        text = table(shape="[10][4]", read="t[p->b >> 2][p->b & 3]").replace(tripled(40), ROWS)
        original = "cmp r0, #40\n    movhs r0, #0\n    movlo r0, #7\n    bx lr"
        self.given(original, text)
        self.assertEqual(self.told(), ("equal", []))
        mark = self.sample.judge().subject("f", "simulated").mark
        name = self.sample.judge().subject("f", "simulated").placed.objects[0][2]
        self.excuse(f"ours f {mark} {name}+0x0 byte-7")
        self.assertIn("is justified and is seen", self.told()[1][0])
        self.given(original, text.replace("7, 7 } };", "8, 7 } };"))
        self.assertEqual(self.told()[0], "DIVERGES")

    def test_an_index_into_the_stack_is_named(self) -> None:
        self.given(TRIPLED.format(end=40), table("const u8"))
        verdict, reasons = self.told()
        self.assertEqual((verdict, len(reasons)), ("PARTIAL", 1), reasons)
        self.assertRegex(reasons[0], r"^never seen in ours: 0x\w+, ours f [0-9a-f]{16} f\+0x\w+ stack-index$")
        self.assertEqual(self.told("strict"), (verdict, reasons))
        self.excuse(reasons[0].split(", ")[1])
        self.assertEqual(self.told(), ("equal", []))

    def test_an_index_that_writes_the_stack_is_named(self) -> None:
        text = BODY % "\tvolatile int t[2];\n\n\tt[0] = 0;\n\tt[1] = 0;\n\tt[p->b & 1] = 1;\n\treturn p->b + 2 + t[0] + t[1];\n"
        self.given(PLAIN, text)
        self.assertRegex(" ".join(self.told()[1]), r"f\+0x\w+ stack-index")


class SilentEqual(Followed):
    def alone(self, helper: str, call: str) -> None:
        self.given(PLAIN, OTHER + HELPER % helper + BODY % f"\treturn p->b + 3 + {call};\n")

    def test_what_is_not_followed_is_named(self) -> None:
        shapes = {
            "a table without an end": ('\treturn "\\1\\1\\1\\1\\1\\1\\1"[v];\n', "alone(p->b % 7) - 1"),
            "code that nothing reaches": ('\t__asm__ volatile("b 1f\\n\\tadd r0, r0, #1\\n1:");\n\treturn v;\n', "alone(p->b) - (int)p->b"),
        }
        for shape, (helper, call) in shapes.items():
            self.alone(helper, call)
            with self.subTest(shape=shape):
                verdict, reasons = self.told()
                self.assertEqual(verdict, "PARTIAL")
                self.assertRegex(reasons[0], r"^what these do in ours is not followed: 0x")

    def test_bytes_never_read_are_named(self) -> None:
        held = "\tstatic const u8 t[8] = { 1, 1, 1, 1, 1, 1, 1, 9 };\n\n"
        self.alone(held + "\treturn t[(v & 1) + (v >> 1 & 1) + (v >> 2 & 1) * 4];\n", "alone(p->b % 6) - 1")
        verdict, reasons = self.told()
        self.assertEqual(verdict, "PARTIAL", reasons)
        self.assertRegex(reasons[0], r"never read, beside others that are: .* byte-3,6-7$")

    def test_every_target_of_a_jump_is_reached(self) -> None:
        self.alone(CASES, "alone(p->b)")
        mine = self.sample.judge().subject("f", "simulated").mine
        self.assertEqual((mine.puzzles, len(mine.values.jumps)), (set(), 1))
        load = next(iter(mine.values.jumps.values()))[0]
        self.assertEqual(sorted(goal[2] for goal in mine.whole.goals if goal[1] == load and goal[2].startswith(ENTRY)), [f"entry-{rank}" for rank in range(8)])
        self.assertEqual(len(mine.values.targets(next(iter(mine.values.jumps)))), 8)

    def test_only_what_is_played_again_is_confirmed(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b + 3;\n")
        subject = self.sample.judge().subject("f", "simulated")
        goal = "ours", 1, "taken", 0
        subject.coverage.seen.add(goal)
        search = Search(subject, 1)
        search.judge(search.inputs.fresh())
        search.confirm()
        self.assertNotIn(goal, subject.confirmed.seen)
        subject.retire()

    def test_a_proof_falls_with_a_line_of_ours(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b + 3;\n")
        plan, report = {"seeds": [1]}, {"verdict": "equal", "touched": [], "reasons": []}
        for mode in ("simulated", "strict"):
            self.excuse()
            Results(self.sample.bench()).keep("f", mode, plan, report)
            self.assertIsNotNone(Results(self.sample.bench()).held("f", mode, plan))
            self.excuse("ours f 0123456789abcdef f+0x4 taken")
            with self.subTest(mode=mode):
                self.assertIsNone(Results(self.sample.bench()).held("f", mode, plan))

    def test_a_prototype_refused_in_one_mode_ends_the_simulated_proof(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b + 3;\n")
        plan, results = {"seeds": [1]}, Results(self.sample.bench())
        report = {"verdict": "equal", "touched": [], "reasons": [], "cases": 9}
        for verdict, cases in (("PARTIAL", 9), ("PROTOTYPE", 0)):
            results.keep("f", "simulated", plan, report)
            results.keep("f", "strict", plan, report | {"verdict": verdict})
            with self.subTest(verdict=verdict):
                self.assertEqual(results.cleared("f"), cases)

    def test_a_search_goes_on_for_the_outcomes_of_the_c(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b == 114 ? 117 : p->b + 3;\n")
        search = Search(self.sample.judge().subject("f", "simulated"), 1)
        subject = search.subject
        subject.coverage.seen |= subject.goals.outcomes
        self.assertTrue(subject.sought and search.is_lacking)
        subject.coverage.seen |= subject.sought
        self.assertFalse(search.is_lacking)

    def test_the_rules_of_a_proof_are_numbered(self) -> None:
        self.assertEqual(keys.RULES, 8)

    def test_a_program_that_starts_elsewhere_is_another(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b + 3;\n")
        placed = self.sample.bench().program.place("f")
        self.assertNotEqual(replace(placed, start=placed.start + 4).digest, placed.digest)

    def test_a_fault_outside_the_tree_is_refused(self) -> None:
        self.given(PLAIN, BODY % "\treturn p->b + 3;\n")
        tree = self.sample.bench().program.tree
        with self.assertRaisesRegex(Refused, "is outside the tree"):
            tree.compile_changed(Path("game/ours.c"), {Path("../beside.h"): ""})


del Followed

if __name__ == "__main__":
    unittest.main()
