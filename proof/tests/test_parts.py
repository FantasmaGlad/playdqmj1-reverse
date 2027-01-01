from __future__ import annotations

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from tests.needs import bench_only

try:
    import capstone
    from bench.case import ENDLESS, UNDEFINED, Case, Outcome
    from bench.decode import Instruction
    from bench.deeper import DEEP, moving
    from bench.early import Early
    from bench.gamemap import HELPERS, GameMap
    from bench.inputs import wides_of
    from bench.partly import endless_difference, undefined_difference
    from bench.search import Search
    from bench.session import REPOSITORY
    from capstone import arm
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

SIGNATURES = {
    "dadd": "b246e127f32e616f", "d2f": "25e7ae93fab8ac1a", "d2iz": "14036486947565b0",
    "d2uiz": "96bb0ff03559d6bc", "i2d": "69dc1d09d73a5b10", "ui2d": "075aa10dd320235e",
    "dmul": "4d681b951095b3b0", "drsub": "6226e3d2274e6998", "dsub": "1045f2d26ab36002",
    "fadd": "65b498c6839f0b23", "dcmpgt": "cda559ea950f4f1f", "dcmple": "e14dbb96ff8cf45d",
    "dcmplt": "88224e3988e15284", "dcmpeq": "31b4df1cd84acb2b", "fcmpge": "b7bbd7c758a944e3",
    "fcmpgt": "8e22967951f62022", "fcmple": "70c63f5863bb3eba", "fcmplt": "4a13c790c5bb6bef",
    "fcmpeq": "312401af8734e078", "fdiv": "4e8aa5402769e8e4", "f2d": "1841a471f4d22ae3",
    "f2iz": "9f7e85f21ec206c2", "f2uiz": "a5596310d66cf7cc", "i2f": "a644e2b4c2962602",
    "ui2f": "64b853a44ad76e76", "fmul": "02a76397cb7225a6", "frsub": "deabd24c45a3c669",
    "fsub": "316a6b74f5fde3d9", "ddiv": "9a2e863554ea803e",
}
ACCUMULATING = (0xE1447180, 0xE14471A0, 0xE14471C0, 0xE14471E0, 0xE0E47190, 0xE0A47190)
ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type leaks, %function
leaks:
    push {{r4, lr}}
    sub sp, sp, #8
    ldr r1, =variable
    str sp, [r1, #16]
    mov r0, #0
    bl use
    ldr r0, [sp]
    add sp, sp, #8
    pop {{r4, pc}}
    .ltorg
.type never, %function
never:
    sub sp, sp, #8
    ldr r0, [sp]
    add sp, sp, #8
    bx lr
.type wide, %function
wide:
    eor r0, r0, r1
    bx lr
.set variable, {VARIABLE:#x}
"""
FLOWS = {"use": {"arguments": ["r0"]}, "leaks": {}, "never": {}, "wide": {"arguments": ["r0", "r1"]}}
OURS = {
    "leaks": "extern int *volatile variable[8];\nvoid use(int v);\nint leaks(void);\nint leaks(void)\n{\n\tint v[2];\n\n\tvariable[4] = v;\n\tuse(0);\n\treturn *(volatile int *)v;\n}\n",
    "never": "int never(void);\nint never(void)\n{\n\tint v[2];\n\n\t__asm__ volatile(\"\" : \"=m\"(v));\n\treturn v[0];\n}\n",
    "wide": "int wide(s64 v);\nint wide(s64 v)\n{\n\treturn v == 0x123456789abcdef0LL ? 5 : (int)v ^ (int)(v >> 32);\n}\n",
}
WIDE = 0x123456789ABCDEF0


def outcome(fault: str | None = None, value: int = 0, events: int = 0) -> Outcome:
    log = [(0, VARIABLE, 1, value)] if value else []
    happened = [SimpleNamespace(rank=rank) for rank in range(events)]
    return Outcome(0, 0, True, {}, happened, fault, False, is_cut=fault is not None, log=log, base={VARIABLE: 0})


@bench_only
class Prefixes(unittest.TestCase):
    def setUp(self) -> None:
        same = patch("bench.difference.same_event", return_value=True)
        self.addCleanup(same.stop)
        same.start()

    def test_a_c_that_ends_must_have_held_the_memory_of_the_original(self) -> None:
        self.assertIsNone(undefined_difference(outcome(UNDEFINED, 7), outcome(None, 7)))
        self.assertIsNotNone(undefined_difference(outcome(UNDEFINED, 7), outcome(None, 8)))

    def test_another_fault_of_ours_is_told(self) -> None:
        self.assertIsNone(undefined_difference(outcome(UNDEFINED, 7), outcome(UNDEFINED, 7)))
        self.assertEqual(undefined_difference(outcome(UNDEFINED, 7), outcome(ENDLESS, 8)), "ours: endless")
        self.assertIsNone(undefined_difference(outcome(UNDEFINED, 7), outcome(ENDLESS, 7)))

    def test_a_loop_that_only_ours_leaves_is_told(self) -> None:
        original, ours = outcome(ENDLESS, 7), outcome(ENDLESS)
        followers = {True: outcome(None, 7), False: original}
        told = endless_difference(original, ours, lambda is_ours, _: followers[is_ours])
        self.assertEqual(told, "ours: it returns where the original never ends")

    def test_events_that_the_original_never_reaches_are_told(self) -> None:
        original, ours = outcome(ENDLESS), outcome(ENDLESS, events=1)
        followers = {True: ours, False: original}
        self.assertIsNotNone(endless_difference(original, ours, lambda is_ours, _: followers[is_ours]))
        self.assertIsNone(endless_difference(ours, original, lambda is_ours, _: ours))


@bench_only
class Parts(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})

    def played(self, name: str) -> tuple:
        self.sample.ours(OURS[name])
        subject = self.sample.judge().subject(name, "simulated")
        self.addCleanup(subject.retire)
        return subject, Search(subject, 1).inputs.fresh()

    def test_an_address_that_escaped_is_not_a_reason_to_cut(self) -> None:
        subject, case = self.played("leaks")
        found = subject.settled(case)[1]
        self.assertEqual((found.fault, found.is_escaped, found.is_cut), (UNDEFINED, True, False))

    def test_a_block_counts_up_to_the_undefined_value(self) -> None:
        subject, case = self.played("never")
        self.assertTrue(subject.settled(case)[1].is_cut)
        start = self.sample.functions["never"]
        self.assertEqual({at for low, size in subject.original.blocks for at in range(low, low + size, 4)}, {start})

    def test_bounds_that_do_not_settle_are_never_a_cut(self) -> None:
        subject, case = self.played("never")
        with patch.object(subject, "repairs", SimpleNamespace(domains=(1,), is_unsettled=True, repaired=lambda case: replace(case, poison=1))):
            found = subject.settled(case)[1]
        self.assertFalse(found.is_cut)

    def test_the_sign_of_a_wide_integer_is_turned(self) -> None:
        subject, case = self.played("wide")
        self.assertIsInstance(case, Case)
        self.assertLessEqual({WIDE, WIDE ^ 1 << 63}, set(wides_of(subject)))


@bench_only
class Tables(unittest.TestCase):
    def test_every_accumulator_is_read(self) -> None:
        reader = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
        reader.detail = True
        early = SimpleNamespace(registers={arm.ARM_REG_R7: "r7", arm.ARM_REG_R4: "r4"})
        for word in ACCUMULATING:
            raw = next(reader.disasm(word.to_bytes(4, "little"), 0))
            with self.subTest(instruction=raw.mnemonic):
                self.assertEqual(Early._moves(early, Instruction(0, 4, raw.cc, raw))[0], {arm.ARM_REG_R7, arm.ARM_REG_R4})

    def test_each_helper_is_the_code_that_was_run_against_the_standard(self) -> None:
        game = GameMap(REPOSITORY / "map")
        found = {name.removeprefix("__aeabi_"): game.function(("arm9", address)) for name, address in HELPERS.items()}
        self.assertEqual({name: each.signature[:16] for name, each in found.items() if each is not None}, SIGNATURES)

    def test_an_access_that_takes_two_places_moves(self) -> None:
        way = 0x02600010, 0, -8
        self.assertEqual(moving({(DEEP, way, -4)}), set())
        self.assertEqual(moving({(DEEP, way, -4), (DEEP, way, 0)}), {way[0]})


if __name__ == "__main__":
    unittest.main()
