import unittest
from collections import Counter

from harness.battle import scouting
from harness.battle.rules.cast import Trait
from harness.report import Difference


class FakeStage:
    def __init__(self, amounts):
        self.amounts = amounts


class FakeMatch:
    def __init__(self, *amounts, differences=()):
        self.stage, self.counts, self.seen = FakeStage(amounts), Counter(), {}
        self.differences, self.attempts, self.turns = differences, [], []

    def start(self, _battle):
        pass

    def play(self, *orders):
        self.turns.append(orders)
        return ()

    def scout(self, *attempt):
        self.attempts.append(attempt)
        return self.differences


class ScoutingTest(unittest.TestCase):
    def test_every_vector_is_an_attempt_on_a_standing_foe(self):
        match = FakeMatch("-70")
        outcome = scouting.play_situation(match, "ordinary", range(3))
        self.assertEqual((outcome.counts["vectors"], outcome.divergences), (3, []))
        self.assertEqual({target for target, *_ in match.attempts}, {scouting.PREY})

    def test_a_situation_that_never_shows_is_a_divergence(self):
        outcome = scouting.play_situation(FakeMatch("-70"), "critical", range(3))
        self.assertEqual([one.place for one in outcome.divergences], ["witness"])
        replayed = scouting.play_situation(FakeMatch("-70"), "critical", range(1))
        self.assertEqual(replayed.divergences, [])

    def test_a_difference_names_its_vector(self):
        match = FakeMatch("-192", differences=(Difference("chance", "711", "274"),))
        outcome = scouting.play_situation(match, "critical", range(8, 9))
        self.assertEqual([one.case for one in outcome.divergences], ["critical:8"])

    def test_a_wounded_prey_is_struck_before_the_attempt(self):
        match = FakeMatch("-70")
        scouting.play_situation(match, "wounded", range(1))
        self.assertEqual((len(match.turns), len(match.attempts)), (1, 1))

    def test_no_random_scout_acts_twice(self):
        attempts = map(scouting.SITUATIONS["random"].attempts, range(200))
        scouts = [scout for attempt in attempts for scout in attempt.battle.teams[0]]
        self.assertFalse(any(scout.traits & Trait.DOUBLE_ACTION for scout in scouts))
