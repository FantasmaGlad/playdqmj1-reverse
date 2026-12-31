from __future__ import annotations

import unittest

from tests.needs import bench_only
from tests.verdicts import MODES

try:
    from bench.judge import Report
    from bench.spans import Cut, Place
    from bench.subject import Subject
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

HEAD = """struct s { int a; u32 b; u32 c; u16 h; u16 n; u16 kind; s16 power; };
int f(struct s *p);
u32 get(void);
"""
PLACES = f".type get, %function\nget:\n    mov r0, #1\n    bx lr\n.set variable, {VARIABLE:#x}\n.type f, %function\nf:\n"
OPEN = "    push {r4, lr}\n    mov r4, r0\n"
CLOSE = "    moveq r0, #1\n    movne r0, #0\n    pop {r4, pc}\n    .ltorg\n"
QUOTIENT = "    ldr r0, [r4, #4]\n    ldr r1, =0x51eb851f\n    umull r2, r0, r1, r0\n    lsr r0, r0, #5\n"
RATE = QUOTIENT.replace("ldr r0, [r4, #4]", "ldrh r0, [r4, #12]\n    ldrh r2, [r4, #14]\n    mul r0, r2, r0")
STORE, LOAD = "    strh r0, [r4, #16]\n", "    ldrh r1, [r4, #16]\n"
ATTACK = """    bl get
    ldr r1, =0xcccccccd
    umull r2, r3, r0, r1
    lsr r3, r3, #3
    add r3, r3, r3, lsl #2
    sub r0, r0, r3, lsl #1
    add r0, r0, #95
    ldrh r1, [r4, #12]
    mul r0, r1, r0
    ldr r1, =0x51eb851f
    umull r2, r3, r0, r1
    lsr r3, r3, #5
    strh r3, [r4, #18]
    ldrsh r0, [r4, #18]
    cmp r0, #0
    movne r0, #1
    strne r0, [r4, #8]
    mov r0, #0
    pop {r4, pc}
    .ltorg
"""
CASES = "    cmp r1, #14\n    cmpne r1, #41\n    moveq r0, #5\n    streq r0, [r4]\n    mov r0, #0\n    pop {r4, pc}\n    .ltorg\n"
KEPT = "\tu32 k = %s;\n\n\tp->kind = k;\n%s"
SWITCH = "\tswitch (%s) {\n\tcase 14:\n\tcase 41:\n\t\tp->a = 5;\n\t}\n\treturn 0;\n"
STRUCK = "\tu32 percent = get() %% 10 + 95;\n\tint amount = p->h * percent / 100;\n\n\tp->power = amount;\n\tif (%s)\n\t\tp->c = 1;\n\treturn 0;\n"


def equal_to(value: int) -> str:
    return f"    cmp r1, #{value}\n{CLOSE}"


BACK = {
    "back-100": (OPEN + QUOTIENT + STORE + LOAD + equal_to(14), KEPT % ("p->b / 100", "\treturn %s == 14;\n"), "p->kind", "k"),
    "back-case": (OPEN + QUOTIENT + STORE + LOAD + CASES, KEPT % ("p->b / 100", SWITCH), "p->kind", "k"),
    "back-zero": (OPEN + QUOTIENT + STORE + LOAD + equal_to(0), KEPT % ("p->b / 100", "\treturn %s == 0;\n"), "p->kind", "k"),
    "back-rate": (OPEN + RATE + STORE + LOAD + equal_to(14), KEPT % ("(u32)(p->h * p->n) / 100", "\treturn %s == 14;\n"), "p->kind", "k"),
    "back-attack": (OPEN + ATTACK, STRUCK, "p->power", "amount"),
}
PRODUCTS = ("back-rate", "back-attack")
CASES = {"simulated": 1500, "strict": 2000, "real": 3000}


@bench_only
class Kept(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def subject(self, original: str, text: str) -> Subject:
        self.sample.original(PLACES + original, {"f": {"arguments": ["r0"]}}, {"variable": VARIABLE})
        self.sample.ours(f"{HEAD}int f(struct s *p)\n{{\n{text}}}\n")
        return self.sample.judge().subject("f", "simulated")


@bench_only
class Verdict(Kept):
    names: tuple[str, ...] = ()

    def reports(self) -> list[tuple[str, str, str, Report]]:
        found = []
        for name in self.names:
            original, text, right, wrong = BACK[name]
            for side, read in (("right", right), ("wrong", wrong)):
                self.subject(original, text % read)
                found += [(name, mode, side, self.sample.trial("f", mode, CASES[mode]).report) for mode in MODES]
        return found


@bench_only
class Quotients(Verdict):
    names = tuple(name for name in BACK if name not in PRODUCTS)

    def test_a_cut_that_goes_through_a_field_is_judged_in_each_mode(self) -> None:
        for name, mode, side, report in self.reports():
            with self.subTest(name=name, mode=mode, side=side):
                self.assertEqual(report.verdict, "equal" if side == "right" else "DIVERGES", report.reasons)


@bench_only
class Products(Verdict):
    names = PRODUCTS

    def test_a_cut_that_no_case_reaches_is_named_where_outcomes_are(self) -> None:
        for name, mode, side, report in self.reports():
            with self.subTest(name=name, mode=mode, side=side):
                if mode == "real":
                    self.assertEqual(report.verdict, "equal", report.reasons)
                    continue
                self.assertEqual(report.verdict, "PARTIAL", report.reasons)
                self.assertTrue(any(each.startswith("never seen: ") and each.endswith("above-0") for each in report.reasons), report.reasons)


@bench_only
class Followed(Kept):
    def cuts(self, before: str, between: str, store: str, load: str) -> list[Cut]:
        text = "\tp->kind = p->b / 100;\n\treturn p->kind == 14;\n"
        subject = self.subject(OPEN + before + QUOTIENT + store + between + load + equal_to(14), text)
        found = {reach.cut for height in subject.above.values() for _, reach, _ in height.names if not reach.cut.is_lent}
        return sorted(found, key=lambda cut: cut.width)

    def asked(self, before: str, between: str = "", store: str = STORE, load: str = LOAD) -> list[int]:
        return [cut.width for cut in self.cuts(before, between, store, load)]

    def test_a_cell_is_followed_from_its_store_to_its_load(self) -> None:
        for between in ("", "    strh r2, [r4, #18]\n", "    str r2, [r4, #12]\n", "    ldr r2, [r4, #8]\n"):
            with self.subTest(between=between):
                self.assertEqual(self.asked("", between), [16])

    def test_a_cell_is_forgotten_once_it_may_have_changed(self) -> None:
        lost = {
            "another pointer": "    str r2, [r3]\n", "another pointer, one byte": "    strb r2, [r3, #1]\n", "an index": "    strh r2, [r4, r3]\n",
            "the second byte": "    strb r2, [r4, #17]\n",
            "several registers": "    stm r3, {r1, r2}\n", "two registers": "    strd r2, r3, [r1]\n", "a swap": "    swp r2, r2, [r3]\n",
            "a call": "    bl get\n", "a new base": "    ldr r4, [r4, #8]\n", "a base that moves": "    add r4, r4, #0\n",
            "a base that a store moves": "    strh r2, [r4, #2]!\n", "a store under a condition": "    cmp r2, #0\n    strne r2, [r3]\n",
        }
        for name, between in lost.items():
            with self.subTest(name=name):
                self.assertEqual(self.asked("", between), [])

    def test_a_second_store_takes_the_place_of_the_first(self) -> None:
        first, = self.cuts("", "", STORE, LOAD)
        for later in (0, 1):
            with self.subTest(later=later):
                found, = self.cuts("", ("    strh r2, [r4, #16]\n", "    str r2, [r4, #16]\n")[later], STORE, LOAD)
                self.assertEqual((found.at - first.at, isinstance(found.source, Place)), (4 + 4 * later, bool(later)))

    def test_a_fixed_address_is_followed_through_any_register(self) -> None:
        first, store, load = "    ldr r3, =variable\n", "    strh r0, [r3, #4]\n", "    ldrh r1, [r2, #2]\n"
        self.assertEqual(self.asked(first, "    ldr r2, =variable + 2\n    mov r3, #0\n    strh r3, [r2]\n", store, load), [16])
        self.assertEqual(self.asked(first, "    ldr r2, =variable + 2\n    strh r3, [r2, #2]\n", store, load), [])

    def test_a_load_of_a_kept_cell_still_answers_to_a_wider_one(self) -> None:
        subject = self.subject(OPEN + QUOTIENT + STORE + LOAD + equal_to(14), "\tp->kind = p->b / 100;\n\treturn p->kind == 14;\n")
        self.assertEqual({reach.cut.is_lent for height in subject.above.values() for reach in height.reaches}, {False, True})

    def test_a_device_does_not_keep_what_it_is_given(self) -> None:
        self.assertEqual(self.asked("    mov r3, #0x04000000\n", "", "    strh r0, [r3, #4]\n", "    ldrh r1, [r3, #4]\n"), [])

    def test_the_width_of_the_load_decides(self) -> None:
        self.assertEqual(self.asked("", "", "    str r0, [r4, #16]\n"), [16])
        self.assertEqual(self.asked("", "", "    str r0, [r4, #16]\n", "    ldrb r1, [r4, #16]\n"), [8])
        self.assertEqual(self.asked("", "", STORE, "    ldrb r1, [r4, #16]\n"), [8])
        self.assertEqual(self.asked("", "    bl get\n    str r0, [r4, #16]\n"), [16])
        self.assertEqual(self.asked("", "", STORE, "    ldr r1, [r4, #16]\n"), [])
        self.assertEqual(self.asked("", "", "    str r0, [r4, #16]\n", "    ldrh r1, [r4, #18]\n"), [])


if __name__ == "__main__":
    unittest.main()
