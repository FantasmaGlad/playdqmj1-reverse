import struct
import unittest
from types import SimpleNamespace

from harness.arm.addresses import (
    CRITICAL_HITS,
    LOST_ACTIONS,
    MISSED_TARGETS,
    RESULT_SIZE,
    Battle,
    Combatant,
    Data,
    Memory,
    Routine,
)
from harness.arm.machine import RETURN, ArmFault
from harness.battle.image import TABLE_POINTERS, BattleImage
from harness.battle.model import Mode
from harness.battle.settlement import SETTLING
from harness.battle.stage import NoTarget, Stage

OVERLAY_SIZE = 0x80000
SINGLE = SimpleNamespace(whole_side=False)
CATALOG = SimpleNamespace(
    is_group_weapon=lambda _: False, skill=lambda _: SINGLE, item=lambda _: SINGLE
)
ALWAYS, LINKED = 0xEA000000, 0xEB000000
FALLEN = 1
DAMAGE = 1


def branch(kind, source, target):
    return kind | (target - source - 8) >> 2 & 0xFFFFFF


def program(*pieces):
    overlay = bytearray(OVERLAY_SIZE)
    for address, words in pieces:
        struct.pack_into(f"<{len(words)}I", overlay, address - Memory.OVERLAY, *words)
    return Stage(BattleImage(b"", bytes(overlay), dict.fromkeys(TABLE_POINTERS, b"")), CATALOG)


def aiming_at(target, slot):
    start, end = Routine.PICK_TARGET, Routine.PICK_TARGET_END
    chosen = Stage._combatant(slot, Combatant.CHOSEN_TARGET)
    pick = 0xE59F1008, 0xE3A02000 | target, 0xE5C12000, branch(ALWAYS, start + 12, end), chosen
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


class WinnerTest(unittest.TestCase):
    def settled(self, result, mode=Mode.ARENA, fallen=()):
        code = 0xE3A00000 | result, 0xE5C4003C, 0xEAFFFFFE
        stage = program((Routine.SETTLE_BATTLE, code))
        stage._mode = mode
        stage.machine.w16(Data.BATTLE + Battle.ACTIVITY, SETTLING)
        for slot in range(8):
            up = slot in (0, 4) and slot not in fallen
            stage.machine.w8(stage._combatant(slot, Combatant.STANDING), 0 if up else FALLEN)
        return stage._winner()

    def test_the_winner_is_the_result_the_game_writes(self):
        for result, winner in ((0x10, "0"), (0x20, "1"), (0x80, "draw")):
            self.assertEqual(self.settled(result), {"winner": winner})
        self.assertEqual(self.settled(0x40), {"winner": "unknown result 0x40"})

    def test_a_running_battle_has_no_winner(self):
        self.assertEqual(program()._winner(), {"winner": "none"})

    def test_only_the_modes_without_a_common_result_hide_a_double_fall(self):
        for mode in Mode:
            for fallen in ((4,), (0, 4)):
                hidden = mode in (Mode.WIFI_A, Mode.WIFI_B) and len(fallen) == 2
                shown = self.settled(0x10, mode, fallen)
                self.assertEqual(shown, {} if hidden else {"winner": "0"})


class BagTest(unittest.TestCase):
    def test_the_stock_is_read_from_the_bag_of_the_game(self):
        stage = program()
        stage._mode = Mode.SOLO
        stage._bag.fill({0: 3, 4: 2, 9: 1})
        stage._foe_stock = {5: 2}
        self.assertEqual(stage._stock(), {"stock0": "0x3,4x2,9x1", "stock1": "5x2"})
        before = stage.save()
        stage.machine.w8(Data.BAG, 0)
        self.assertEqual(stage._stock()["stock0"], "0x3,4x1,9x1")
        stage.restore(before)
        self.assertEqual(stage._stock()["stock0"], "0x3,4x2,9x1")

    def test_only_the_solo_mode_shows_the_stock_of_the_foes(self):
        stage = program()
        stage._foe_stock = {5: 2}
        self.assertEqual(stage._stock(), {"stock0": ""})

    def test_a_stock_larger_than_the_bag_is_refused(self):
        program()._bag.fill({4: 16})
        with self.assertRaisesRegex(ArmFault, "17 items do not fit in the 16 places"):
            program()._bag.fill({4: 16, 5: 1})


class AnnouncementTest(unittest.TestCase):
    def announced(self, *sites, strike=False):
        calls = [(site, (branch(LINKED, site, Routine.ANNOUNCE),)) for site in sites]
        stage = program(*calls, (Routine.APPLY_SKILL, RETURN))
        stage.machine.write(Data.BATTLE + Battle.ACTOR, bytes((1, 5, 0)))
        result = struct.pack("<IBxh", 1, DAMAGE, 70)
        stage.machine.write(Data.RESULTS + 5 * RESULT_SIZE, result)
        for site in sites:
            stage.machine.run_span(site, site + 4, 0)
        for _ in range(2 if strike else 0):
            stage.machine.call(Routine.APPLY_SKILL)
        return {name: told for name, told in stage.deeds.shown().items() if told}

    def test_each_lost_action_names_its_actor_and_its_cause(self):
        for site, cause in LOST_ACTIONS.items():
            self.assertEqual(self.announced(site), {"lost": f"1:{cause}"})

    def test_each_miss_names_its_target_and_its_cause(self):
        for site, cause in MISSED_TARGETS.items():
            self.assertEqual(self.announced(site), {"missed": f"5:{cause}"})

    def test_a_critical_hit_marks_the_next_strike_only(self):
        self.assertEqual(self.announced(strike=True), {"amounts": "-70,-70"})
        for site in CRITICAL_HITS:
            self.assertEqual(self.announced(site), {})
            marked = self.announced(site, strike=True)
            self.assertEqual(marked, {"amounts": "-70,-70", "criticals": "1"})

    def test_another_announcement_is_not_a_deed(self):
        self.assertEqual(self.announced(0x021B3A78), {})
