from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.residue import Residue
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None


@bench_only
class Loads(unittest.TestCase):
    def loads(self, original: str) -> set[int]:
        sample = Sample(self)
        sample.original("f:\n.type f, %function\n    bx lr", {})
        inline = "\\n".join(each.strip() for each in original.splitlines())
        sample.ours(f'int f(void);\n__attribute__((naked)) int f(void)\n{{\n\t__asm__(".syntax unified\\n{inline}");\n}}\n')
        placed = sample.bench().program.place("f")
        return {address - placed.start for address, _ in Residue(placed).loads()}

    def test_one_bit_of_a_load_that_a_condition_guards_is_no_cut(self) -> None:
        bit = "cmp r0, #0\nldrbeq r1, [r2]\nmovne r1, #0\nlsreq r1, r1, #2\n%s r1, r1, #1\nadd r0, r0, r1\nbx lr"
        self.assertEqual(self.loads(bit % "andeq"), set())
        self.assertEqual(self.loads(bit.replace("andeq", "addeq") % "addeq"), {4})
        self.assertEqual(self.loads(bit.replace("movne r1, #0", "cmp r3, #0") % "andeq"), {4})
        self.assertEqual(self.loads("ldrb r1, [r2]\nand r3, r1, #1\nldr r0, [r0, r1]\nadd r0, r0, r3\nbx lr"), {0})


if __name__ == "__main__":
    unittest.main()
