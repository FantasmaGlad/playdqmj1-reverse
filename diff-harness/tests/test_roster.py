import unittest

from harness.roster.court import ACCEPTED, TeamCase, try_cases
from harness.roster.monsters import Member
from harness.roster.tables import RosterTables

REPLIES = {
    "species": "0,0,0,0,0,0,0,0,0,0 1,2,3,10,900,1200,5,5,5,5 2,8,0,11,9,9,9,9,9,9 3,8,0,12,9,9,9,9,9,9",
    "enemies": "0,0,0,0,0 1,5,20,0,0 2,9,21,0,0 3,3,22,23,0",
    "skillsets": " ".join(["0" + ",0" * 20] + [f"100,{n % 30}" + ",0" * 19 for n in range(1, 31)]),
    "items": "0,0,0,0 1,0,26,24 2,3,0,0",
}
MEMBER = Member(
    species=1, level=5, synthesis=0, groups=((10, 3), (0, 0), (0, 0)), weapon=2,
    traits=frozenset((1, 3)), stats=(9, 8, 7, 6, 5, 4), resistances=(1,) * 28, skills=(4, 6),
)


class FakeDriver:
    def __init__(self, replies):
        self.replies, self.requests = replies, []

    def ask_all(self, requests):
        self.requests = list(requests)
        return self.replies


class TablesTest(unittest.TestCase):
    def setUp(self):
        self.tables = RosterTables(REPLIES.__getitem__)

    def test_stats_are_bounded_by_the_highest_stat(self):
        self.assertEqual(self.tables.species[1].ceilings, (900, 999, 5, 5, 5, 5))

    def test_a_changing_species_shares_the_sheets_of_its_family(self):
        one, changing = self.tables.species[1], self.tables.species[2]
        self.assertEqual([sheet.id for sheet in self.tables.origins(one)], [1])
        self.assertEqual([sheet.id for sheet in self.tables.origins(changing)], [2, 3])

    def test_a_foreign_group_is_neither_native_nor_taught(self):
        foreign = self.tables.foreign_groups(self.tables.species[1])
        self.assertEqual(set(range(1, 31)) - set(foreign), {10, 20, 24})

    def test_only_trait_codes_are_granted_traits(self):
        self.assertEqual(self.tables.granted_traits, frozenset(range(1, 28)))


class CourtTest(unittest.TestCase):
    def test_a_case_line_holds_what_the_core_test_reads(self):
        line = TeamCase("x", ACCEPTED, MEMBER).line()
        self.assertEqual(line, f"ok 1 5 0 10:3,0:0,0:0 2 5 9,8,7,6,5,4 {'1' * 28} 4,6")

    def test_a_wrong_verdict_and_a_wrong_derivation_are_seen(self):
        derived = f"{','.join('1' * 28)}/4,6"
        good = f"accepted={derived} {derived} {derived}"
        for reply in ("refused=0:stats", good.replace("4,6", "4", 1), good.replace("1", "2", 1)):
            outcome = try_cases(FakeDriver([reply]), [TeamCase("x", ACCEPTED, MEMBER)], [MEMBER])
            self.assertEqual([one.case for one in outcome.divergences], ["x"])
        outcome = try_cases(FakeDriver([good]), [TeamCase("x", ACCEPTED, MEMBER)], [MEMBER])
        self.assertEqual((outcome.divergences, outcome.counts["accepted"]), ([], 1))

    def test_a_forged_member_is_expected_at_its_own_place(self):
        cases = [TeamCase(str(index), "level", MEMBER.changed(level=99)) for index in range(3)]
        driver = FakeDriver(["refused=0:level", "refused=1:level", "refused=1:level"])
        outcome = try_cases(driver, cases, [MEMBER])
        self.assertEqual([one.case for one in outcome.divergences], ["2"])
        self.assertEqual(outcome.counts["refused"], 3)
        self.assertTrue(driver.requests[1].split(";")[1].startswith("1 99 "))
