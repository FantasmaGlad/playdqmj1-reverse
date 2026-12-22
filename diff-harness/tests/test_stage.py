import struct
import unittest
from types import SimpleNamespace

from harness.arm.addresses import Combatant, Memory, Routine
from harness.arm.machine import RETURN, ArmFault
from harness.battle.stage import TABLE_POINTERS, BattleImage, NoTarget, Stage

OVERLAY_SIZE = 0x80000
CATALOG = SimpleNamespace(is_group_weapon=lambda _: False)


def jump(source, target):
    return 0xEA000000 | (target - source - 8) >> 2 & 0xFFFFFF


def program(*pieces):
    overlay = bytearray(OVERLAY_SIZE)
    for address, words in pieces:
        struct.pack_into(f"<{len(words)}I", overlay, address - Memory.OVERLAY, *words)
    return Stage(BattleImage(b"", bytes(overlay), dict.fromkeys(TABLE_POINTERS, b"")), CATALOG)


def aiming_at(target, slot):
    start, end = Routine.PICK_TARGET, Routine.PICK_TARGET_END
    chosen = Stage._combatant(slot, Combatant.CHOSEN_TARGET)
    pick = 0xE59F1008, 0xE3A02000 | target, 0xE5C12000, jump(start + 12, end), chosen
    return program((start, pick), (end, RETURN))


class PickTest(unittest.TestCase):
    def test_a_target_among_the_fighters_is_accepted(self):
        for target in range(8):
            aiming_at(target, 2).machine.call(Routine.PICK_TARGET, 2)

    def test_a_target_outside_of_the_fighters_is_named(self):
        with self.assertRaisesRegex(NoTarget, "slot 5 finds no target and aims at slot 255"):
            aiming_at(255, 5).machine.call(Routine.PICK_TARGET, 5)

    def test_the_absence_of_a_target_is_a_fault_like_the_others(self):
        self.assertTrue(issubclass(NoTarget, ArmFault))
