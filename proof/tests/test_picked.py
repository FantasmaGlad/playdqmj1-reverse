from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ENDS = "    moveq r0, #1\n    movne r0, #0\n"
ORIGINAL = f"""
.type ask, %function
ask:
    bx lr
.type answer, %function
answer:
    push {{r4, lr}}
    bl ask
    ldr r1, =0x3ffe
    tst r0, r1
{ENDS}    pop {{r4, pc}}
    .ltorg
.type open_answer, %function
open_answer:
    push {{r4, lr}}
    bl ask
    sub r0, r0, #3
    bic r0, r0, #2
    bics r0, r0, #0x1000
{ENDS}    pop {{r4, pc}}
.type open_argument, %function
open_argument:
    sub r0, r0, #3
    bic r0, r0, #2
    bics r0, r0, #0x1000
{ENDS}    bx lr
.type argument, %function
argument:
    ldr r1, =0x3ffe
    tst r0, r1
{ENDS}    bx lr
    .ltorg
.type aimed, %function
aimed:
    ldr r1, =0x3ffe
    and r0, r0, r1
    cmp r0, #0x100
{ENDS}    bx lr
    .ltorg
"""
ONE = {"arguments": ["r0"], "result_read": "yes"}
TEXTS = {"answer": ("ask(v)", 0), "argument": ("v", 0), "aimed": ("v", 0x100)}
TEXT = "int ask(int v);\nint %s(int v);\nint %s(int v)\n{\n\treturn (%s & %#x) == %#x;\n}\n"
RIGHT = 0x3FFE
WRONG = (0x7FFE, 0xBFFE, 0x80003FFE, 0x1FFE, 0x3FFF, 0x3FFC, 0x3DFE)
MODES = ("simulated", "strict", "real")


@bench_only
class Picked(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, dict.fromkeys(("ask", *TEXTS, "open_answer", "open_argument"), ONE), {"variable": VARIABLE})

    def verdict(self, name: str, mask: int, mode: str) -> str:
        source, aimed = TEXTS[name]
        self.sample.ours(TEXT % (name, name, source, mask, aimed))
        return self.sample.verdict(name, mode, 3_000)

    def check(self, name: str) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict(name, RIGHT, mode), "equal")
            for mask in WRONG:
                with self.subTest(mode=mode, mask=hex(mask)):
                    self.assertEqual(self.verdict(name, mask, mode), "DIVERGES")

    def test_a_wide_mask_on_an_answer(self) -> None:
        self.check("answer")

    def test_a_wide_mask_on_an_argument(self) -> None:
        self.check("argument")

    def test_a_wide_mask_compared_with_a_constant(self) -> None:
        self.check("aimed")

    def asked(self, text: str) -> set[int]:
        self.sample.ours(text)
        mine = self.sample.judge().subject("answer", "simulated").mine
        names = {name for each in mine.fine.values() for name in each.wanted.values()}
        return {int(name.removeprefix("mask-")) for name in names if name.startswith("mask-")}

    def test_each_bit_that_the_value_can_hold_is_asked_alone(self) -> None:
        source, aimed = TEXTS["answer"]
        self.assertEqual(self.asked(TEXT % ("answer", "answer", source, 0x7FFE, aimed)), set(range(1, 15)))
        held = "extern %s variable[4];\nint answer(int v);\nint answer(int v)\n{\n\treturn variable[v & 3] %s & ~2) == 1;\n}\n"
        for kind, before, wanted in (("u32", "", 32), ("u16", "", 16), ("u8", "", 8), ("s16", "", 15), ("u32", "/ 10 ", 0)):
            with self.subTest(kind=kind, before=before):
                text = held.replace("return variable[v & 3]", "return (variable[v & 3]") % (kind, before)
                self.assertEqual(self.asked(text), set(range(wanted)) - {1})

    def test_two_neighbours_of_an_original_that_forgets_a_bit(self) -> None:
        for name in ("open_answer", "open_argument"):
            for mode in MODES:
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(self.pair(name, "k == 3 || k == 5 || k == 0x1003 || k == 0x1005", mode), "equal")
                    self.assertEqual(self.pair(name, "k == 3 || k == 5", mode), "DIVERGES")

    def pair(self, name: str, told: str, mode: str) -> str:
        source = "ask(v)" if name == "open_answer" else "v"
        self.sample.ours(f"int ask(int v);\nint {name}(int v);\nint {name}(int v)\n{{\n\tint k = {source};\n\n\treturn {told};\n}}\n")
        return self.sample.verdict(name, mode, 3_000)


if __name__ == "__main__":
    unittest.main()
