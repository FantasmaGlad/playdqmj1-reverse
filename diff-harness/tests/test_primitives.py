import struct
import unittest

from harness.arm.addresses import Memory, Routine
from harness.arm.machine import RETURN, RETURN_ONE
from harness.core.driver import parse_fields
from harness.primitives import DRAWS, KINDS, PAYLOAD_SIZE, Primitives, play_primitives

SLOT_SIZE = 0xA644
ACCEPTS_AN_EMPTY_PAYLOAD = (
    0xE2801070, 0xE59F2020, 0xE3A03000, 0xE491C004, 0xE183300C, 0xE2522001, 0x1AFFFFFB,
    0xE3530000, 0x03A00001, 0x13A00000, 0xE12FFF1E, PAYLOAD_SIZE // 4,
)
PROGRAM = {
    Routine.GAME_SEED: RETURN, Routine.GAME_DRAW: RETURN_ONE, Routine.BATTLE_DRAW: RETURN_ONE,
    Routine.ANSI_SEED: RETURN, Routine.ANSI_DRAW: RETURN_ONE,
    Routine.SAVE_CHECKSUM: RETURN_ONE, Routine.SAVE_VALIDATE: ACCEPTS_AN_EMPTY_PAYLOAD,
}


def arm9():
    image = bytearray(max(PROGRAM) - Memory.MAIN + 0x100)
    for address, words in PROGRAM.items():
        struct.pack_into(f"<{len(words)}I", image, address - Memory.MAIN, *words)
    return bytes(image)


class FakeDriver:
    def __init__(self, wrong_draw=None, whole="checksum=1 accepted=1"):
        self.wrong_draw, self.whole = wrong_draw, whole

    def ask(self, request):
        if request.startswith("save"):
            return bytes(SLOT_SIZE).hex()
        draws = ["2" if index == self.wrong_draw else "1" for index in range(DRAWS)]
        return " ".join(draws)

    def fields(self, request):
        intact = not any(bytes.fromhex(request.split()[1]))
        return parse_fields(self.whole if intact else "checksum=1 accepted=0")


class PrimitivesTest(unittest.TestCase):
    def differences(self, kind, **answers):
        own = Primitives(arm9(), FakeDriver(**answers))
        outcome = play_primitives(own, kind, range(1))
        self.assertTrue(outcome.counts)
        return [one.name for found in outcome.divergences for one in found.differences]

    def test_equal_primitives_conform(self):
        for kind in KINDS:
            self.assertEqual(self.differences(kind), [])

    def test_one_wrong_draw_of_any_generator_is_a_divergence(self):
        for kind in ("game", "solo", "synced", "ansi"):
            for index in (0, DRAWS - 1):
                self.assertEqual(self.differences(kind, wrong_draw=index), [f"draw {index}"])

    def test_a_wrong_answer_on_a_save_slot_is_a_divergence(self):
        self.assertEqual(self.differences("save", whole="checksum=2 accepted=1"), ["checksum"])
        self.assertEqual(self.differences("save", whole="checksum=1 accepted=0"), ["accepted"])
