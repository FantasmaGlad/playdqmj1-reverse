import unittest

from harness.arm.addresses import (
    COMBATANT_SIZE,
    EFFECTS,
    HEADWIND,
    INTERCEPTION,
    SEALED,
    STAGES,
    Battle,
    Combatant,
    Data,
)
from harness.arm.machine import Machine
from harness.battle import observed, snapshot
from harness.report import compare


def record(slot, offset=0):
    return Data.COMBATANTS + slot * COMBATANT_SIZE + offset


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()
        for slot in (2, 3, 5, 6, 7):
            self.machine.w8(record(slot, Combatant.STANDING), snapshot.ABSENT)
        self.before = snapshot.observe(self.machine)

    def changed(self):
        after = snapshot.observe(self.machine)
        return {one.name: one.actual for one in compare(self.before, after)}

    def set_bits(self, address, bits, value):
        self.machine.w8(address, self.machine.r8(address) | value << bits)

    def test_only_present_fighters_are_shown(self):
        slots = {name.split(".")[0] for name in self.before if name[0].isdigit()}
        self.assertEqual(slots, {"0", "1", "4"})

    def test_every_field_of_a_fighter_is_shown(self):
        shown = {name.split(".")[1] for name in self.before if name.startswith("4.")}
        stats = "alive hp mp attack defense agility wisdom tension learned".split()
        self.assertEqual(shown, {*stats, *EFFECTS, *STAGES})
        self.assertEqual((len(EFFECTS), len(STAGES)), (27, 4))

    def test_every_stat_is_seen_apart(self):
        for name, offset in snapshot.STATS.items():
            self.machine.w16(record(1, offset), 321)
            self.assertEqual(self.changed(), {f"1.{name}": "321"})
            self.machine.w16(record(1, offset), 0)

    def test_every_effect_is_seen_apart(self):
        for name, bits in EFFECTS.items():
            with self.subTest(name):
                self.setUp()
                self.set_bits(record(4, bits.offset), bits.shift, 1)
                self.assertEqual(self.changed(), {f"4.{name}": "1:0"})
                if bits.turns_width:
                    self.set_bits(record(4, bits.turns_offset), bits.turns_shift, 1)
                    self.assertEqual(self.changed(), {f"4.{name}": "1:1"})

    def test_every_stage_is_signed(self):
        for name, bits in STAGES.items():
            with self.subTest(name):
                self.setUp()
                self.machine.w8(record(0, bits.offset), 0xE0)
                self.assertEqual(self.changed(), {f"0.{name}": "-2:0"})

    def test_venom_hides_poison(self):
        self.machine.w8(record(0, EFFECTS["Poison"].offset), 3 << EFFECTS["Poison"].shift)
        self.assertEqual(self.changed(), {"0.Poison": "2:0"})

    def test_the_state_of_each_side_is_seen_apart(self):
        for side in (0, 1):
            for name, bits in (("headwind", HEADWIND), ("sealed", SEALED)):
                self.setUp()
                self.set_bits(Data.BATTLE + bits.offset + side, bits.shift, 1)
                self.assertEqual(self.changed(), {f"side{side}.{name}": "1"})
            self.setUp()
            self.machine.w8(Data.BATTLE + Battle.INTERCEPTORS + 2 * side, 1)
            self.assertEqual(self.changed(), {})
            self.set_bits(Data.BATTLE + INTERCEPTION.offset + side, INTERCEPTION.shift, 1)
            self.assertEqual(self.changed(), {f"side{side}.interceptor": "1"})

    def test_both_generators_are_seen_apart(self):
        self.machine.write_words(Data.SOLO_GENERATOR, (1, 2))
        self.assertEqual(self.changed(), {"solo": "1:2"})
        self.machine.write_words(Data.SYNCED_GENERATOR, (3, 4))
        self.assertEqual(self.changed(), {"solo": "1:2", "synced": "3:4"})

    def test_a_record_line_keeps_what_differs_from_rest(self):
        self.machine.w16(record(0, Combatant.HP), 40)
        self.machine.w8(record(4, EFFECTS["Sleep"].offset), 1 << EFFECTS["Sleep"].shift)
        self.machine.w8(Data.BATTLE + HEADWIND.offset, 1 << HEADWIND.shift)
        line = observed.describe(snapshot.observe(self.machine), 7)
        self.assertEqual(line, "40 0 - 0 - - | 0 0 - 0 - - | 7 | 4 Sleep 1:0, side 0 headwind")
        text = observed.render({"one": [line, line], "two": []})
        self.assertEqual(observed.parse(text), {"one": [line, line], "two": []})
