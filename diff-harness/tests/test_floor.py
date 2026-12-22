import unittest
from types import SimpleNamespace

from harness.arm.addresses import Data, Monster
from harness.arm.machine import RETURN, ArmFault, Machine
from harness.core.driver import parse_fields
from harness.roster import cases
from harness.roster.court import ACCEPTED, TeamCase
from harness.roster.floor import Floor
from harness.roster.monsters import NEWBORN, RATE_ROLLS, _Records
from harness.roster.tables import Enemy
from tests.test_roster import MEMBER, REPLIES, tables

RATE_DRAW = 0x02001000


class FakeField:
    given = {1: (50,) * 6, 4: (40, 90, 90, 90, 90, 90)}

    def given_base(self, sheet, _species):
        return self.given[sheet]

    def gift_base(self, sheet, _species, roll):
        return (60 - roll,) * 6 if sheet == 1 else (99,) * 6


class FakeArena:
    def can_be_scouted(self, sheet):
        return sheet == 4

    def recruit(self, _sheet, _species, roll):
        return SimpleNamespace(base=(95, 95, 95, 95, 95, 35 + roll))

    def slowly_raised(self, own, level):
        return SimpleNamespace(base=tuple(stat + level - own.level for stat in own.base))

    def lowest_base(self, _species, level):
        return (level,) * 6


class FloorTest(unittest.TestCase):
    def setUp(self):
        self.tables = tables()
        self.tables.species[1] = self.tables.species[1]._replace(ceilings=(100,) * 6)
        self.tables.enemies.append(Enemy(4, 1, 21, (0, 0, 0)))
        self.floor = Floor(self.tables, FakeField(), FakeArena())

    def base(self, **changes):
        return self.floor.base(MEMBER.changed(**changes))

    def test_a_recruit_starts_from_the_lowest_of_every_way_to_get_it(self):
        self.assertEqual(self.base(level=5), (60 - RATE_ROLLS + 1,) * 6)
        self.assertEqual(self.base(level=21), (40, 57, 57, 57, 57, 35))
        self.assertEqual(self.base(level=70), (89, 100, 100, 100, 100, 84))

    def test_a_level_below_every_origin_is_a_fault(self):
        with self.assertRaisesRegex(ArmFault, "no origin at level 4"):
            self.base(level=4)

    def test_a_bred_and_a_changing_monster_start_from_the_newborn(self):
        self.assertEqual(self.base(level=7, synthesis=1), (7,) * 6)
        self.assertEqual(self.base(species=2, level=30), NEWBORN)


class RateTest(unittest.TestCase):
    def setUp(self):
        machine = Machine()
        machine.write_words(RATE_DRAW, RETURN)
        self.records = _Records(machine, RATE_DRAW)
        self.records._rolls = {roll: (roll, 77) for roll in range(RATE_ROLLS)}

    def test_the_rate_is_imposed_at_the_draw_of_the_rate_only(self):
        with self.records.rated(3):
            self.records.seed((9, 9))
            self.records.machine.call(RATE_DRAW)
            self.assertEqual(self.records.machine.r32(Data.SOLO_GENERATOR), 3)
            self.records.seed((9, 9))
            self.records.machine.call(RATE_DRAW)
            self.assertEqual(self.records.machine.r32(Data.SOLO_GENERATOR), 9)

    def test_a_rate_that_is_never_drawn_is_a_fault(self):
        with self.assertRaisesRegex(ArmFault, "the rate 3 was never drawn"), self.records.rated(3):
            pass


class RecordTest(unittest.TestCase):
    def test_a_member_is_read_whole_in_the_memory_of_the_game(self):
        records = _Records(Machine(), RATE_DRAW)
        record = records.clear()
        known = bytes(range(30, 0, -1))
        records.machine.write(record + Monster.SKILLS, known)
        records.machine.write(record + Monster.RESISTANCES, bytes(range(1, 33)))
        member = records.member(record)
        self.assertEqual(member.skills, tuple(range(1, 31)))
        self.assertEqual(member.resistances, tuple(range(1, 29)))


class RangeDriver:
    def __init__(self, low, high):
        self.reply = f"low={low} high={high}"

    def fields(self, _request):
        return parse_fields(self.reply)

    def ask_all(self, requests):
        derived = f"{','.join('1' * 28)}/4,6"
        return [f"accepted={derived} {derived} {derived}" for _ in requests]


class WornRoster(cases.Roster):
    def __init__(self, driver):
        self.driver = driver
        self.renew()

    def renew(self):
        self.worn, self.ranges = 0, {}

    def bred(self, _part, _parts):
        self.worn += 1
        self._check_range("recruit-1", MEMBER, ((1, 1), (9, 9)))
        yield TeamCase(f"lineage-{self.worn}-0", ACCEPTED, MEMBER.changed(level=self.worn))


def play_bred(roster, only=None):
    return cases.play_roster(roster, "bred", 0, only, lambda _: None)


class RangeControlTest(unittest.TestCase):
    def play(self, low="1,1", high="9,9"):
        return play_bred(WornRoster(RangeDriver(low, high)))

    def test_a_part_does_not_depend_on_the_parts_played_before(self):
        roster = WornRoster(RangeDriver("1,1", "9,9"))
        self.assertEqual(play_bred(roster).notes, play_bred(roster).notes)

    def test_the_range_of_each_forged_member_is_compared(self):
        for low, wrong in (("1,1", 0), ("0,1", 1)):
            roster = WornRoster(RangeDriver(low, "9,9"))
            forger = SimpleNamespace(
                range_of=lambda _: ((1, 1), (9, 9)),
                forgeries=lambda member, bounds: iter((("level", member),)),
            )
            for member in (MEMBER, MEMBER.changed(synthesis=2)):
                self.assertEqual(len(list(roster._forged(forger, member))), 1)
            self.assertEqual(set(roster.ranges), {"range-recruit-1", "range-bred-1"})
            self.assertEqual({len(found) for found in roster.ranges.values()}, {wrong})

    def test_the_tables_are_counted_and_judged_with_the_bench(self):
        wrong = REPLIES | {"species": REPLIES["species"].replace("900", "950")}
        for replies, cases_found in ((REPLIES, []), (wrong, ["species-1"])):
            driver = SimpleNamespace(ask=replies.__getitem__)
            roster = SimpleNamespace(tables=tables(), driver=driver)
            outcome = cases.play_tables(roster, None)
            self.assertEqual(outcome.counts, {"species": 4, "groups": 31})
            self.assertEqual([one.case for one in outcome.divergences], cases_found)
            self.assertEqual(+cases.play_tables(roster, "species-1").counts, {"species": 1})
            self.assertEqual(+cases.play_tables(roster, "species-9").counts, {})

    def test_a_range_that_differs_reaches_the_verdict_of_the_bench(self):
        self.assertEqual(self.play().divergences, [])
        for bounds in ({"low": "0,1"}, {"high": "9,8"}):
            outcome = self.play(**bounds)
            self.assertEqual([one.case for one in outcome.divergences], ["range-recruit-1"])
            self.assertEqual(outcome.counts["ranges"], 1)

    def test_a_replay_counts_the_case_it_names_and_nothing_else(self):
        for only, counted in (
            ("range-recruit-1", {"ranges": 1}), ("lineage-1-0", {"accepted": 1}),
            ("range-nobody", {}), ("lineage-1-9999", {}),
        ):
            outcome = play_bred(WornRoster(RangeDriver("0,1", "9,9")), only)
            self.assertEqual(+outcome.counts, counted)
            self.assertEqual(len(outcome.divergences), counted.get("ranges", 0))
