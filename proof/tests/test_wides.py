from __future__ import annotations

import random
import unittest
from types import SimpleNamespace

from tests.needs import bench_only

try:
    from capstone import arm

    from bench.gamemap import HELPERS
    from bench.held import Fixed
    from bench.inputs import Inputs
    from bench.pairs import wides_given
    from bench.subject import Subject
    from bench.wides import words_of_wides
    from bench.written import Written
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

ORIGINAL = """
.type joins, %function
joins:
    eor r0, r0, r1
    bx lr
"""
JOINS = "%sint joins(s64 v);\nint joins(s64 v)\n{\n\treturn %s(int)v ^ (int)(v >> 32);\n}\n"
WIDE = 0x123456789ABCDEF0
WRITTEN = {
    "a constant": ("", "v == 0x123456789abcdef0LL ? 5 : ", WIDE),
    "a macro": ("#define WIDE ((s64)0x12345678 << 32 | 0x9abcdef0u)\n", "v == WIDE ? 5 : ", WIDE),
    "a helper": ("static inline int is_wide(s64 v)\n{\n\treturn v == 0x123456789abcdef0LL;\n}\n", "is_wide(v) ? 5 : ", WIDE),
    "a decimal": ("static inline int is_share(s64 v)\n{\n\tunion { double share; s64 bits; } held = { 0.8 };\n\n\treturn v == held.bits;\n}\n", "is_share(v) ? 5 : ", 0x3FE999999999999A),
}


@bench_only
class Wides(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {"joins": {"arguments": ["r0", "r1"]}})

    def test_the_wide_integers_and_the_decimals_of_the_c_are_drawn_whole(self) -> None:
        for shape, (head, test, wide) in WRITTEN.items():
            self.sample.ours(JOINS % (head, test))
            subject = Subject(self.sample.bench(), "joins", self.sample.state, False)
            with self.subTest(shape=shape):
                self.assertIn(wide, subject.wides)
                inputs, halves = Inputs(subject, random.Random(1)), (wide & 0xFFFFFFFF, wide >> 32)
                case, played = inputs.fresh(), False
                for _ in range(3000):
                    case = inputs.mutated(case, [], [])
                    played = played or tuple(each & 0xFFFFFFFF for each in case.registers[:2]) == halves
                self.assertTrue(played)
                self.assertEqual(self.sample.verdict("joins"), "DIVERGES")
        self.assertEqual(self.right(), "equal")

    def test_both_numbers_of_a_call_of_the_kit_are_read(self) -> None:
        held = {arm.ARM_REG_R0: 5, arm.ARM_REG_R1: 6, arm.ARM_REG_R2: 7, arm.ARM_REG_R3: 8}
        call = SimpleNamespace(operands=[SimpleNamespace(type=arm.ARM_OP_IMM, imm=HELPERS["__aeabi_dmul"])])
        self.assertEqual(wides_given(call, lambda register: Fixed(held[register])), {6 << 32 | 5, 8 << 32 | 7})

    def test_a_short_decimal_is_drawn_with_both_signs(self) -> None:
        found = words_of_wides(Written("float out(void) { return 0.5f; }\n"), frozenset({"out"}), frozenset())
        self.assertLessEqual({0x3F000000, 0x3F000000 - (1 << 31)}, found)

    def right(self) -> str:
        self.sample.ours(JOINS % ("", ""))
        return self.sample.verdict("joins")


if __name__ == "__main__":
    unittest.main()
