from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.program import OURS
    from bench.residue import Residue
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None


@bench_only
class Loads(unittest.TestCase):
    def loads(self, original: str) -> set[int]:
        return {address for address, _ in self.read(original).loads()}

    def cuts(self, original: str) -> set[tuple[int, int]]:
        return self.read(original).cuts()

    def read(self, original: str) -> Residue:
        sample = Sample(self)
        sample.original("f:\n.type f, %function\n    bx lr", {})
        inline = "\\n".join(each.strip() for each in original.splitlines())
        sample.ours(f'int f(void);\n__attribute__((naked)) int f(void)\n{{\n\t__asm__(".syntax unified\\n{inline}");\n}}\n')
        placed = sample.bench().program.place("f")
        self.assertEqual(placed.start, OURS)
        return Residue(placed)

    def test_one_bit_of_a_load_that_a_condition_guards_is_no_cut(self) -> None:
        bit = "cmp r0, #0\nldrbeq r1, [r2]\nmovne r1, #0\nlsreq r1, r1, #2\n%s r1, r1, #1\nadd r0, r0, r1\nbx lr"
        self.assertEqual(self.loads(bit % "andeq"), set())
        self.assertEqual(self.loads(bit.replace("andeq", "addeq") % "addeq"), {OURS + 4})
        self.assertEqual(self.loads(bit.replace("movne r1, #0", "cmp r3, #0") % "andeq"), {OURS + 4})
        self.assertEqual(self.loads("ldrb r1, [r2]\nand r3, r1, #1\nldr r0, [r0, r1]\nadd r0, r0, r3\nbx lr"), {OURS})

    def test_a_product_of_halves_and_a_cut_of_a_byte_are_read(self) -> None:
        self.assertEqual(self.cuts("smulbb r0, r1, r2\nbx lr"), {(OURS, 16)})
        self.assertEqual(self.cuts("and r1, r1, #255\nadd r0, r0, r1\nbx lr"), {(OURS, 8)})
        self.assertEqual(self.cuts("and r1, r1, #127\nadd r0, r0, r1\nbx lr"), set())


if __name__ == "__main__":
    unittest.main()
