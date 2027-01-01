from __future__ import annotations

import unittest
from pathlib import Path

from tests.needs import bench_only

try:
    from capstone import arm

    from bench.decode import Code
    from bench.errors import Refused
    from bench.flags import CARRY, ZERO, flags_of, holds
    from bench.gamemap import GameMap
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

ORIGINAL = """
.type weighs, %function
weighs:
    rsbs r3, r1, #0
    rscs r2, r2, r0, asr #31
    blt 1f
    cmp r0, r1, lsl #2
    cmpne r0, #3
    bhi 1f
    movs r0, r0, lsr #1
    bcs 1f
    adds r0, r0, r1, ror #8
    moveq r0, #7
1:  bx lr
    .word 0x12345678
.type picks, %function
picks:
    cmp r0, #1
    addls pc, pc, r0, lsl #2
    b 9f
    b 1f
    b 2f
1:  strb r1, [r0, #2]
    bx lr
2:  str r1, [sp, #-4]!
    add sp, sp, #4
9:  bx lr
"""


@bench_only
class Decoding(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.lost = [{"address": 44, "size": 4, "name": "unknown"}]
        self.jump = [{"address": 4, "cases": 2, "first": 12, "lowest": 0}]
        self.place({"weighs": {"unreached": self.lost}, "picks": {"jumps": self.jump}})

    def place(self, flows: dict) -> None:
        self.sample.original(ORIGINAL, flows)
        self.bench = self.sample.bench()

    def code(self, name: str) -> Code:
        module, address = self.bench.symbols.by_name[name].place
        function = self.bench.game.function((module, address))
        assert function is not None
        return Code(function, self.bench.images.part(module, address, function.size))

    def test_a_word_that_the_map_does_not_explain_is_refused(self) -> None:
        self.place({"weighs": {}, "picks": {"jumps": self.jump}})
        with self.assertRaisesRegex(Refused, r"0x0200002c is not explained by flow\.json"):
            self.code("weighs")

    def test_every_case_of_a_jump_is_followed(self) -> None:
        code = self.code("picks")
        start = code.function.address
        self.assertEqual(len(code.instructions), 10)
        self.assertEqual([target - start for target, _ in code.instructions[start + 4].edges], [12, 16, 8])
        self.assertNotIn(start + 28, code.reachable(frozenset({(start + 16, "taken")})))
        self.assertEqual({at - start for at in code.stores()}, {20})

    def test_the_instructions_that_set_the_flags_of_a_choice(self) -> None:
        code = self.code("weighs")
        flags, start = flags_of(code), code.function.address
        self.assertEqual({at - start for at in flags.feeds}, {4, 12, 16, 24, 32})
        self.assertEqual({at - start for at in flags.lows}, {0})
        self.assertEqual({at - start for at in flags.setters}, {0, 4, 12, 16, 32})
        self.assertEqual({at - start for at in flags.equalities(code, frozenset())}, {4, 12, 16, 32})
        self.assertNotIn(start + 12, flags.equalities(code, frozenset({(start + 12, "equal")})))

    def test_the_distance_from_equality(self) -> None:
        setters = flags_of(self.code("weighs")).setters
        start = self.code("weighs").function.address
        values = {arm.ARM_REG_R0: 0x80000000, arm.ARM_REG_R1: 0x100, arm.ARM_REG_R2: 5}
        near = {at - start: setter.distance(values.__getitem__, CARRY) for at, setter in setters.items()}
        self.assertEqual(near, {0: -0x100, 4: -6, 12: 0x7FFFFC00, 16: 0x7FFFFFFD, 32: -0x7FFFFFFF})
        self.assertEqual(setters[start + 4].distance(values.__getitem__, 0), -7)

    def test_a_condition_and_its_opposite(self) -> None:
        for flags in range(0, 1 << 32, 1 << 28):
            for first, second in ((arm.ARM_CC_EQ, arm.ARM_CC_NE), (arm.ARM_CC_HI, arm.ARM_CC_LS), (arm.ARM_CC_GT, arm.ARM_CC_LE)):
                self.assertNotEqual(holds(first, flags), holds(second, flags))
        self.assertTrue(holds(arm.ARM_CC_LS, ZERO | CARRY))

    def test_the_cases_of_a_jump_start_a_way(self) -> None:
        bench = self.sample.bench()
        function = bench.game.function(("arm9", self.sample.functions["picks"]))
        code = Code(function, bench.images.part("arm9", function.address, function.size))
        self.assertEqual({at - function.address for at in code.starts()}, {0, 8, 12, 16})

    def test_the_kit_runs_with_the_routines_that_have_no_name(self) -> None:
        found = GameMap(Path(__file__).resolve().parents[2] / "map").pure()
        self.assertEqual(found, ((0x02025274, 0x02025B48), (0x02025CE4, 0x020262CC), (0x020262D4, 0x020271C0), (0x020273E8, 0x02027D34)))


if __name__ == "__main__":
    unittest.main()
