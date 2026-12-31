from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.bounds import Bounds
    from bench.errors import Refused
    from bench.held import Linear
    from bench.written import Written
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

LOADS = {"u8": "ldrb", "u16": "ldrh", "u32": "ldr"}
MODES = ("simulated", "strict", "real")
HEAD = "struct q { u8 x[114]; };\n#define MAX(a, b) ((a) > (b) ? (a) : (b))\nstruct s { int a; %s b; };\nint f(const struct s *p);\n"
KIND = "static inline u32 kind(u32 row, u32 col)\n{\n\treturn row * 16 + col;\n}\n"
BODY = "int f(const struct s *p)\n{\n%s}\n"
CHAIN = BODY % "\treturn p->b == 103 || %sp->b == 125;\n"
RANKS = BODY % "\tu32 k = p->b %s;\n\n\treturn %s;\n"
SAME = "cmp r0, #{}\n    cmpne r0, #{}\n    moveq r0, #1\n    movne r0, #0\n    bx lr"
ONLY = "cmp r0, #3\n    moveq r0, #1\n    movne r0, #0\n    bx lr"
SHIFTED, MOVED, DIVIDED = "lsr r0, r0, #4", "sub r0, r0, #100", "ldr r1, =0xcccccccd\n    umull r2, r0, r1, r0\n    lsr r0, r0, #3"
FAR = "ldr r1, =0x51eb851f\n    umull r2, r0, r1, r0\n    lsr r0, r0, #5"
LINEAR = "cmp r0, #40\n    movhs r0, #0\n    lsllo r0, r0, #1\n    addlo r0, r0, #100\n    bx lr"
MASKED = "cmp r0, #32\n    bxhs lr\n    ldr r1, =0x02000008\n    lsr r0, r1, r0\n    and r0, r0, #1\n    bx lr"
PICK = "static __attribute__((noipa)) int pick(const u8 *t, u32 v)\n{\n\treturn t[v];\n}\n"
HELD = "struct held { const u8 *t; };\nstatic __attribute__((noipa)) int pick(const struct held *at, u32 v)\n{\n\treturn at->t[v];\n}\n"
READ = "\t%s t[%d] = { %s };\n\n\tif (p->b >= 40)\n\t\treturn 0;\n\treturn %s;\n"


def ranks(*values: int) -> str:
    return " || ".join(f"k == {value}" for value in values)


def far(count: int, wrong: int | None = None) -> str:
    return ", ".join(str(100 + 2 * rank + 50 * (rank == wrong)) for rank in range(count))


@bench_only
class Fine(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def given(self, original: str, text: str, kind: str = "u32") -> None:
        code = f".type f, %function\nf:\n    {LOADS[kind]} r0, [r0, #4]\n    {original}\n    .ltorg"
        self.sample.original(code, {"f": {"arguments": ["r0"]}})
        self.sample.ours(HEAD % kind + text)

    def told(self, mode: str = "simulated") -> tuple[str, list[str]]:
        report = self.sample.trial("f", mode).report
        return report.verdict, report.reasons

    def excuse(self, name: str, *lines: str) -> None:
        self.sample.write(f"rom/eur/{name}.txt", "".join(f"{line} : no value of the game reaches it\n" for line in sorted(lines)))

    def mine(self, text: str) -> tuple:
        self.given("bx lr", text)
        found = self.sample.judge().subject("f", "simulated").mine
        return found, {name for each in found.fine.values() for name in each.wanted.values()}


class BitsOfOurs(Fine):
    def test_a_value_that_the_text_does_not_tell_is_found(self) -> None:
        for middle in ("sizeof(struct q)", "MAX(57, 19) * 2", "kind(7, 2)"):
            for kind in LOADS:
                self.given(SAME.format(103, 125), KIND + CHAIN % f"p->b == {middle} || ", kind)
                for mode in MODES:
                    with self.subTest(middle=middle, kind=kind, mode=mode):
                        self.assertEqual(self.told(mode)[0], "DIVERGES")

    def test_a_value_behind_a_computation_is_found(self) -> None:
        for before, computed, values in ((SHIFTED, ">> 4", (3, 9, 14)), (MOVED, "- 100", (3, 14, 25)), (DIVIDED, "/ 10", (3, 14, 25))):
            for kind in LOADS:
                for held, verdict in ((values[::2], "equal"), (values, "DIVERGES")):
                    self.given(f"{before}\n    {SAME.format(values[0], values[2])}", RANKS % (computed, ranks(*held)), kind)
                    for mode in MODES:
                        with self.subTest(computed=computed, kind=kind, held=held, mode=mode):
                            self.assertEqual(self.told(mode)[0], verdict)

    def test_a_value_that_is_only_found_by_steps(self) -> None:
        for held, verdict in (((3, 25), "equal"), ((3, 14, 25), "DIVERGES")):
            self.given(f"{FAR}\n    {SAME.format(3, 25)}", RANKS % ("/ 100", ranks(*held)))
            for mode in MODES:
                with self.subTest(held=held, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)

    def test_the_ranks_of_each_shape(self) -> None:
        shapes = {
            "p->b < 26 && 0x02004008u >> p->b & 1": {2, 3, 4, 13, 14, 15, 24, 25},
            "(1u << (p->b & 31) & 0x02004008) != 0": {2, 3, 4, 13, 14, 15, 24, 25, 26},
            "p->b < 32 && (int)(0x00000420u << p->b) < 0": {20, 21, 22, 25, 26, 27},
            "p->b < 8 ? 0x31415926u >> p->b * 4 & 15 : 0": set(range(0, 32, 4)),
            "p->b < 20 && (p->a ? 0x101u : 0x8001u) >> p->b & 1": {0, 1, 7, 8, 9, 14, 15, 16},
            "1 << (p->b & 31)": set(),
            "(0x02004008u >> (p->b & 31)) ^ (0x02004008u >> (p->b & 31) & 1)": set(range(26)),
            "(1u << (p->b & 31) & 0x02004008) ? (int)(1u << (p->b & 31)) : 0": {2, 3, 4, 13, 14, 15, 24, 25, 26},
        }
        for shape, wanted in shapes.items():
            with self.subTest(shape=shape):
                self.assertEqual(self.mine(BODY % f"\treturn {shape};\n")[1], {f"bit-{rank}" for rank in wanted})

    def test_a_mask_of_two_words_is_followed(self) -> None:
        text = BODY % "\treturn p->b < 48 && 0x%xull >> p->b & 1;\n"
        for mask, verdict in ((1 << 3 | 1 << 40, "equal"), (1 << 3 | 1 << 36 | 1 << 40, "DIVERGES")):
            self.given(SAME.format(3, 40), text % mask)
            for mode in MODES:
                with self.subTest(mask=mask, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)

    def test_a_rank_that_nothing_reaches_is_named_and_can_be_justified(self) -> None:
        odd = "mov r1, #1\n    orr r0, r1, r0, lsl #1\n    and r0, r0, #15\n    cmp r0, #3\n    cmpne r0, #9\n    moveq r0, #1\n    movne r0, #0\n    bx lr"
        text = "\tu32 k = (p->b * 2 | 1) & 15;\n\n\t__asm__(\"\" : \"+r\"(k));\n\treturn 0x208u >> k & 1;\n"
        self.given(odd, BODY % text)
        verdict, reasons = self.told()
        self.assertEqual((verdict, len(reasons)), ("PARTIAL", 1), reasons)
        self.assertRegex(reasons[0], r"^never seen in ours: 0x\w+, ours f [0-9a-f]{16} f\+0x\w+ bit-2,4,8$")
        self.excuse("justified", reasons[0].split(", ", 1)[1])
        self.assertEqual(self.told(), ("equal", []))
        self.excuse("justified", reasons[0].split(", ", 1)[1].replace("bit-2,", "bit-2-"))
        self.assertIn("is justified and is seen", self.told()[1][0])


class BitsOfTheOriginal(Fine):
    def test_a_rank_of_the_original_is_named_and_can_be_infeasible(self) -> None:
        even = MASKED.replace("cmp r0, #32\n    bxhs lr", "and r0, r0, #15\n    orr r0, r0, #1").replace("0x02000008", "0x00000208")
        self.given(even, BODY % "\tu32 k = (p->b & 15) | 1;\n\n\treturn k == 3 || k == 9;\n")
        verdict, reasons = self.told()
        site = self.sample.functions["f"] + 16
        self.assertEqual((verdict, reasons), ("PARTIAL", [f"never seen: {site:#010x} bit-{rank}" for rank in (2, 4, 8)]))
        lines = [f"f {site:#010x} bit-{rank}" for rank in (2, 4, 8)]
        self.excuse("infeasible", *lines)
        self.assertEqual(self.told(), ("equal", []))
        self.excuse("infeasible", *lines, f"f {site:#010x} bit-3")
        self.assertEqual(self.told()[1], [f"{site:#010x} bit-3 is said infeasible and is reached"])
        self.excuse("infeasible", f"f {site:#010x} bit-32")
        with self.assertRaises(Refused):
            self.sample.bench()

    def test_a_bit_that_the_c_forgets_is_found(self) -> None:
        text = BODY % "\tif (p->b >= 32)\n\t\treturn p->b;\n\treturn %s;\n"
        for held, verdict in (("p->b == 3 || p->b == 25", "equal"), ("p->b == 3", "DIVERGES")):
            self.given(MASKED, text % held)
            for mode in MODES:
                with self.subTest(held=held, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)


class OtherShapes(Fine):
    def test_two_values_that_differ_by_one_bit(self) -> None:
        for held, verdict in (((3,), "equal"), ((3, 5), "DIVERGES")):
            self.given(f"{DIVIDED}\n    {ONLY}", RANKS % ("/ 10", ranks(*held)))
            for mode in MODES:
                with self.subTest(held=held, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)
        self.assertEqual(self.mine(RANKS % ("/ 10", ranks(3, 5)))[1], {"same-0", "same-1"})
        self.given(f"{DIVIDED}\n    {ONLY}", RANKS % ("/ 10", ranks(3, 5)), "u16")
        self.assertEqual({len(each.wanted) for each in self.sample.judge().subject("f", "simulated").mine.fine.values()}, {2})
        for shape, wanted in (("(p->b & 0x140) != 0", {"mask-6", "mask-8"}), ("(p->b & 0x140) == 0x140", {"mask-6", "mask-8"}), ("(p->b & 3) == 2", set())):
            with self.subTest(shape=shape):
                self.assertEqual(self.mine(BODY % f"\treturn {shape};\n")[1], wanted)

    def test_the_end_of_a_range_is_played(self) -> None:
        within = "sub r0, r0, #3\n    cmp r0, #2\n    movls r0, #1\n    movhi r0, #0\n    bx lr"
        for end, verdict in ((5, "equal"), (6, "DIVERGES")):
            self.given(f"{DIVIDED}\n    {within}", RANKS % ("/ 10", f"k >= 3 && k <= {end}"))
            for mode in MODES:
                with self.subTest(end=end, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)
        mine, _ = self.mine(RANKS % ("/ 10", "k >= 3 && k <= 5"))
        self.assertEqual([goal[2] for goal in mine.whole.goals if goal[2] == "equal"], ["equal"])


class TablesOfHelpers(Fine):
    def test_a_table_of_the_stack_read_by_a_helper_is_named(self) -> None:
        shapes = {"given": (PICK, "pick(t, p->b)"), "held": (HELD, "pick(&(struct held){ t }, p->b)")}
        for shape, (helper, read) in shapes.items():
            for wrong, verdicts in ((None, {"PARTIAL"}), (37, {"PARTIAL", "DIVERGES"})):
                self.given(LINEAR, helper + BODY % (READ % ("const u8", 40, far(40, wrong), read)))
                for mode in MODES[:2]:
                    with self.subTest(shape=shape, wrong=wrong, mode=mode):
                        verdict, reasons = self.told(mode)
                        self.assertIn(verdict, verdicts)
                        self.assertRegex(reasons[0], "stack-index$|^result")
        self.given(LINEAR, helper + BODY % (READ % ("const u8", 40, far(40), read)))
        self.excuse("justified", self.told()[1][0].split(", ", 1)[1])
        self.assertEqual(self.told(), ("equal", []))

    def test_an_address_of_the_stack_is_followed_into_a_helper(self) -> None:
        for kind, count in (("const u8", 1), ("static const u8", 0)):
            mine, _ = self.mine(PICK + BODY % (READ % (kind, 40, far(40), "pick(t, p->b)")))
            with self.subTest(kind=kind):
                self.assertEqual(len(mine.values.stacked), count)

    def test_a_search_goes_on_until_a_table_is_read(self) -> None:
        self.given(LINEAR, PICK + BODY % (READ % ("static const u8", 40, far(40), "pick(t, p->b)")))
        report = self.sample.trial("f", "strict", 20).report
        self.assertEqual(report.verdict, "equal", report.reasons)

    def test_a_constant_table_read_by_a_helper_is_read_to_its_end(self) -> None:
        for wrong, verdict in ((None, "equal"), (37, "DIVERGES")):
            self.given(LINEAR, PICK + BODY % (READ % ("static const u8", 40, far(40, wrong), "pick(t, p->b)")))
            for mode in MODES:
                with self.subTest(wrong=wrong, mode=mode):
                    self.assertEqual(self.told(mode)[0], verdict)


class Analysis(Fine):
    def test_an_index_kept_by_one_of_two_ways_is_named(self) -> None:
        text = "\tu8 t[40];\n\tconst u8 *at = t;\n\n\t__asm__ volatile(\"\" : \"=m\"(t));\n\tif (p->a)\n\t\tat += p->b & 31;\n\treturn *at;\n"
        self.assertEqual(len(self.mine(BODY % text)[0].values.stacked), 1)

    def test_the_bounds_of_a_table(self) -> None:
        strict = r"cmp %0, #30\n\tldrlob %0, [%1, %0]"
        shapes = {
            "strict": (f'\tint at = p->b;\n\n\t__asm__("{strict}" : "+r"(at) : "r"(t) : "cc");\n\treturn at;\n', 30),
            "masked": ("\treturn t[p->b & 31];\n", 32),
        }
        for shape, (read, count) in shapes.items():
            mine, _ = self.mine(BODY % (f"\tstatic const u8 t[40] = {{ 1 }};\n{read}"))
            with self.subTest(shape=shape):
                self.assertEqual([each.count for each in mine.values.tables.values()], [count])

    def test_a_table_is_followed_by_a_rank_that_is_shifted(self) -> None:
        text = "\tstatic const u16 t[12] = { 1 };\n\n\tif (p->b >= 160)\n\t\treturn 0;\n\treturn t[p->b >> 4];\n"
        for given, counts in ((text, [10]), ("\treturn ((const u16 *)0x02100000)[p->b >> 4 & 7];\n", [])):
            mine, _ = self.mine(BODY % given)
            with self.subTest(given=given):
                self.assertEqual([(each.stride, each.count) for each in mine.values.tables.values()], [(2, count) for count in counts])

    def test_a_value_is_brought_back_to_its_field(self) -> None:
        self.assertEqual(Linear(1, sign=-1, add=31).root(6), 25)
        self.assertEqual(Linear(1, shift=4).moved(48), Linear(1, add=3, shift=4))
        self.assertEqual(Linear(1, shift=-4).moved(3), Linear(1, add=48, shift=-4))

    def test_the_order_of_the_operators(self) -> None:
        text = Written("int out(int v) { return v == 40 * 3 + 5 || v == 2000 - 300 - 20 || v == 3 << 2 + 6; }\n")
        found = text.values(frozenset({"out"}), frozenset())
        self.assertLessEqual({125, 1680, 768}, found)
        self.assertFalse({320, 1720, 18} & found)

    def test_a_line_names_ranks(self) -> None:
        self.given("bx lr", BODY % "\treturn p->b;\n")
        self.excuse("justified", "ours f 0123456789abcdef f+0x4 bit-2,4-6", "ours f 0123456789abcdef f+0x4 mask-3")
        self.assertEqual({each[2] for each in Bounds(self.sample.tree, self.sample.bench().game, self.sample.bench().symbols).ours["f"]}, {"bit-2,4-6", "mask-3"})


del Fine

if __name__ == "__main__":
    unittest.main()
