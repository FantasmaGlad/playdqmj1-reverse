import unittest
from types import SimpleNamespace

from harness.battle import formulas
from harness.battle.model import Mode
from harness.battle.skills import IDLE_FORMULAS, ITEMS, SKILLS, Catalog

IDLE_SKILL, STEALING_SKILL = 7, 110
STEALING_FORMULA = min(formulas.STEALING_FORMULAS)
LISTED = {IDLE_SKILL: min(IDLE_FORMULAS), STEALING_SKILL: STEALING_FORMULA}
ALL_KNOWN = "1" * (len(SKILLS) + len(ITEMS))


class FakeDriver:
    def __init__(self, flags=ALL_KNOWN):
        rows = (f"{LISTED.get(id, 1)},0,0,2,3" for id in SKILLS)
        self.replies = {"skills": " ".join(rows), "itemrules": "1,0", "actions": flags}

    def ask(self, request):
        return self.replies[request]


def match(flags=ALL_KNOWN):
    driver = FakeDriver(flags)
    return SimpleNamespace(driver=driver, catalog=Catalog(driver))


class VectorTest(unittest.TestCase):
    def test_every_active_skill_is_played_in_every_mode_where_it_may_be(self):
        own = match()
        active = set(SKILLS) - {IDLE_SKILL}
        played = set()
        for number in range(len(active) * len(Mode)):
            battle, order = formulas._skill_vector(own, number)
            played.add((order.id, battle.mode))
        self.assertEqual({id for id, _ in played}, active)
        forbidden = {(STEALING_SKILL, Mode.SOLO)}
        self.assertEqual(played, {(id, mode) for id in active for mode in Mode} - forbidden)

    def test_a_skill_the_core_loses_is_still_played(self):
        lost = match("0" * len(ALL_KNOWN))
        self.assertEqual(lost.catalog.active_skills, match().catalog.active_skills)


class KnownActionTest(unittest.TestCase):
    def played(self, flags):
        outcome = formulas.play_known_actions(match(flags), range(len(formulas.ACTIONS)))
        self.assertEqual(outcome.counts, {"known": len(ALL_KNOWN)})
        return [(one.case, one.text()) for one in outcome.divergences]

    def test_the_actions_are_the_256_skills_and_the_19_items(self):
        self.assertEqual((len(SKILLS), len(ITEMS), len(formulas.ACTIONS)), (256, 19, 275))
        self.assertEqual(self.played(ALL_KNOWN), [])

    def test_each_action_the_core_does_not_play_is_a_divergence(self):
        for number, name in ((0, "skill 0"), (221, "skill 221"), (256, "item 0"), (274, "item 18")):
            flags = f"{ALL_KNOWN[:number]}0{ALL_KNOWN[number + 1 :]}"
            expected = f"known:{number}", f"action: {name}: expected 1, got 0"
            self.assertEqual(self.played(flags), [expected])

    def test_a_short_list_of_actions_is_a_divergence(self):
        self.assertEqual([case for case, _ in self.played(ALL_KNOWN[:-1])], ["known:274"])
