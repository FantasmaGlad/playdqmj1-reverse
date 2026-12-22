import unittest
from collections import Counter

from harness.battle.model import Order
from harness.battle.rules import RULES
from harness.battle.rules.cast import fighter, versus
from harness.battle.rules.script import Case, Rule, Until, perform
from harness.report import Difference

SEEN = {"0.hp": "9"}


class FakeStage:
    def standing_members(self, side):
        return [4 * side]

    def is_up(self, slot):
        return slot in (0, 4)

    def observe(self):
        return SEEN


class FakeMatch:
    def __init__(self, broken=()):
        self.stage, self.seen, self.counts = FakeStage(), SEEN, Counter()
        self.broken, self.played = broken, []

    def ignore(self, *_):
        pass

    start = keep = rewind = seed = replace_tables = ignore

    def events(self):
        return "events"

    def play(self, *orders):
        self.played.append(orders)
        return (Difference("0.hp", "9", "8"),) if len(self.played) in self.broken else ()


def rule(*witnesses, reached=lambda _: True):
    battle = versus((fighter(),), (fighter(),))
    turn = (Order(0, 4, 0), Order(1, 4, 0))
    setup = (Until(turn, reached),)
    case = Case(battle, (turn,), 3, setup, lambda _: ("hit",))
    return Rule("blow", lambda _: iter((case,)), witnesses)


class RuleTest(unittest.TestCase):
    def test_a_conforming_rule_counts_its_turns_and_completes_them(self):
        match = FakeMatch()
        outcome = perform(match, rule("hit"))
        self.assertEqual((outcome.counts["turns"], outcome.divergences), (4, []))
        self.assertEqual({order.actor for order in match.played[0]}, {0, 4})

    def test_a_divergence_names_the_turn_that_replays_it(self):
        outcome = perform(FakeMatch(broken=(3,)), rule("hit"))
        self.assertEqual([one.case for one in outcome.divergences], ["blow:3"])
        told = []
        again = perform(FakeMatch(broken=(3,)), rule("hit"), 3, told.append)
        self.assertEqual([one.case for one in again.divergences], ["blow:3"])
        self.assertEqual(len(told), 1)

    def test_a_rule_that_never_shows_an_outcome_diverges(self):
        outcome = perform(FakeMatch(), rule("hit", "missed"))
        self.assertEqual([one.text() for one in outcome.divergences], [
            "witness: missed: expected at least once, got never"
        ])

    def test_a_state_out_of_reach_is_a_divergence(self):
        outcome = perform(FakeMatch(), rule(reached=lambda _: False))
        self.assertIn("seeds never reach", outcome.divergences[0].text())

    def test_every_rule_has_its_own_name(self):
        self.assertEqual(len(RULES), 41)
