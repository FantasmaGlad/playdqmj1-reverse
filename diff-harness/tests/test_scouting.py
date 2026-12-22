import unittest
from collections import Counter
from types import SimpleNamespace
from unittest import mock

from harness.battle import scouting
from harness.battle.rules.cast import Trait
from harness.report import Difference, Divergence


class FakeMatch:
    def __init__(self, *amounts, differences=(), departs=False):
        self.departs = departs
        self.stage = SimpleNamespace(deeds=SimpleNamespace(amounts=amounts))
        self.counts, self.seen = Counter(), {}
        self.differences, self.attempts, self.turns = differences, [], []

    def start(self, _battle):
        pass

    def departed(self, case, place):
        return [Divergence(case, place, (), "lowest_wit_only")] if self.departs else []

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

    def test_a_vector_that_departs_from_the_game_is_kept(self):
        outcome = scouting.play_situation(FakeMatch("-70", departs=True), "ordinary", range(3))
        cases = [one.case for one in outcome.divergences]
        self.assertEqual(cases, ["ordinary:0", "ordinary:1", "ordinary:2"])

    def test_a_wounded_prey_is_struck_before_the_attempt(self):
        match = FakeMatch("-70")
        scouting.play_situation(match, "wounded", range(1))
        self.assertEqual((len(match.turns), len(match.attempts)), (1, 1))

    def test_the_share_and_the_roll_are_compared_on_their_own(self):
        for kind, name in (("share", "share"), ("roll", "succeeded")):
            for answer, divergences in (("7", 0), ("8", 1)):
                match = mock.MagicMock(counts=Counter())
                match.departed.return_value = []
                match.driver.fields.return_value = {name: answer}
                with mock.patch.object(scouting, "odds") as game:
                    game.share.return_value, game.roll.return_value = 7, {name: "7"}
                    outcome = scouting.play_situation(match, kind, range(1))
                self.assertEqual(len(outcome.divergences), divergences)

    def test_no_random_scout_acts_twice(self):
        attempts = map(scouting.SITUATIONS["random"].attempts, range(200))
        scouts = [scout for attempt in attempts for scout in attempt.battle.teams[0]]
        self.assertFalse(any(scout.traits & Trait.DOUBLE_ACTION for scout in scouts))
