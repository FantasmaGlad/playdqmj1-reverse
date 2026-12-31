from __future__ import annotations

import random
import unittest
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.checks import remarks_on
    from bench.inputs import Inputs
    from bench.subject import Subject
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

SHARE = 0x3FE999999999999A
ORIGINAL = """
.type __aeabi_i2d, %function
__aeabi_i2d:
    mov r1, #0
    bx lr
.type __aeabi_dmul, %function
__aeabi_dmul:
    eor r0, r0, r2
    eor r1, r1, r3
    bx lr
.type __aeabi_d2iz, %function
__aeabi_d2iz:
    eor r0, r0, r1
    bx lr
.type keeps, %function
keeps:
    push {r4, lr}
    bl __aeabi_i2d
    bl __aeabi_d2iz
    pop {r4, pc}
.type scales, %function
scales:
    push {r4, lr}
    bl __aeabi_i2d
    mov r2, r0
    mov r3, r1
    ldr r0, =0x9999999a
    ldr r1, =0x3fe99999
    bl __aeabi_dmul
    bl __aeabi_d2iz
    pop {r4, pc}
    .ltorg
.type weighs, %function
weighs:
    push {r4, lr}
    mov r0, r2
    bl __aeabi_i2d
    mov r2, r0
    mov r3, r1
    ldr r0, =0x9999999a
    ldr r1, =0x3fe99999
    bl __aeabi_dmul
    bl __aeabi_d2iz
    pop {r4, pc}
    .ltorg
"""
WORDS = {"result": ["word"], "result_read": "yes"}
WIDE = {**WORDS, "result_high": ["word"], "result_high_read": "yes"}
FLOWS = {
    "__aeabi_i2d": {"arguments": ["r0"], **WIDE},
    "__aeabi_dmul": {"arguments": ["r0", "r1", "r2", "r3"], **WIDE},
    "__aeabi_d2iz": {"arguments": ["r0", "r1"], **WORDS},
    "keeps": {"arguments": ["r0"], **WORDS},
    "scales": {"arguments": ["r0"], **WORDS},
    "weighs": {"arguments": ["r0", "r1", "r2"], **WORDS},
}
KEEPS = "int keeps(int share);\nint keeps(int share)\n{\n\treturn (double)share;\n}\n"
SCALES = "int scales(int share);\nint scales(int share)\n{\n\treturn share * 0.8;\n}\n"
WEIGHS = "int weighs(s64 unused, int share);\nint weighs(s64 unused, int share)\n{\n\t(void)unused;\n\treturn share * 0.8;\n}\n"


@bench_only
class Floating(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS)
        helpers = {name: address for name, address in self.sample.functions.items() if name.startswith("__aeabi_")}
        pure = tuple(("arm9", address) for address in helpers.values())
        for place, held in (("bench.gamemap.PURE", pure), ("bench.pairs.PURE", pure), ("bench.symbols.HELPERS", helpers)):
            patched = patch(place, held)
            patched.start()
            self.addCleanup(patched.stop)

    def test_the_prototypes_are_those_of_the_convention(self) -> None:
        self.sample.ours(SCALES)
        bench = self.sample.bench()
        self.assertEqual([str(each) for each in remarks_on(bench, ["scales"])], [])

    def test_a_conversion_that_the_compiler_drops_is_no_difference(self) -> None:
        self.sample.ours(KEEPS)
        self.assertEqual(self.sample.verdict("keeps"), "equal")

    def test_the_order_of_two_factors_is_no_difference(self) -> None:
        self.sample.ours(SCALES)
        self.assertEqual(self.sample.verdict("scales"), "equal")

    def test_a_false_constant_or_sign_is_seen(self) -> None:
        for fault in ("0.6", "-0.8", "0.8000000000000002", "(double)0.8f"):
            self.sample.ours(SCALES.replace("0.8", fault))
            self.assertEqual(self.sample.verdict("scales"), "DIVERGES", fault)

    def test_a_function_that_the_tree_does_not_name_is_still_called(self) -> None:
        listed = self.sample.tree / "rom/eur/arm9.sym"
        kept = [line for line in listed.read_text().splitlines(keepends=True) if "__aeabi_dmul" not in line]
        listed.write_text("".join(kept))
        self.sample.ours(SCALES)
        self.assertEqual(self.sample.verdict("scales"), "equal")

    def test_a_constant_in_two_words_is_played_whole(self) -> None:
        self.sample.ours(WEIGHS.replace("0.8", "0.6"))
        inputs = Inputs(Subject(self.sample.bench(), "weighs", self.sample.state, False), random.Random(1))
        case, played = inputs.fresh(), set()
        for _ in range(3000):
            case = inputs.mutated(case, [(0x02100000, 4), (0x02100004, 4)], [])
            cells = {address: value for address, value, _ in case.memory}
            answers = zip(case.answers, case.answers[1:], strict=False)
            fills = {fill[at : at + 8] for fill in case.fills for at in range(0, len(fill), 8)}
            pairs = {"registers": case.registers[:2], "memory": (cells.get(0x02100000), cells.get(0x02100004))}
            halves = SHARE & 0xFFFFFFFF, SHARE >> 32
            played |= {name for name, pair in pairs.items() if pair == halves}
            played |= {"answers"} if halves in answers else set()
            played |= {"fills"} if SHARE.to_bytes(8, "little") in fills else set()
        self.assertEqual(played, {"registers", "memory", "answers", "fills"})
