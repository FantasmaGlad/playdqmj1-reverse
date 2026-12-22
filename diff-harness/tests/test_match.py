import unittest
from collections import Counter
from random import Random
from types import SimpleNamespace
from unittest import mock

from harness.arm.machine import ArmFault
from harness.battle import campaign, match
from harness.battle.model import Mode, Order
from harness.battle.rules.cast import fighter, versus
from harness.battle.stage import EndlessTurn, NoTarget, Verdict
from harness.core.driver import DriverFault, parse_fields
from harness.report import Difference, Divergence, Outcome

SEEN = {
    "0.hp": "9", "4.hp": "0", "solo": "1:2", "synced": "0:0", "amounts": "-9", "criticals": "0",
    "lost": "4:Sleep", "missed": "4:Evaded", "stock0": "4x1", "winner": "none",
}
TURN = Order(0, 4, 0), Order(4, 4, 218)


def reply(**changes):
    fields = {**SEEN, "events": "3", **changes}
    return " ".join(f"{name}={value}" for name, value in fields.items())


class FakeDriver:
    def __init__(self, replies):
        self.replies, self.asked = replies, []

    def ask(self, request):
        self.asked.append(request)
        return self.replies.get(request.split()[0], "ok")

    def fields(self, request):
        return parse_fields(self.ask(request))


class FakeStage:
    def __init__(self, sharp=None, dull=None, verdict=None, dull_verdict=None):
        self.restored, self.dull_verdict = None, dull_verdict
        self.results = {False: sharp or SEEN, True: dull or SEEN}
        self.verdict, self.lineup, self.deeds = verdict, [], SimpleNamespace(performed=[0])
        self.seen = SEEN

    def save(self):
        return "moment"

    def restore(self, moment):
        self.restored = moment

    def play(self, _orders, dull=False):
        result = self.results[dull]
        if isinstance(result, Exception):
            raise result
        self.seen = result

    def observe(self):
        return self.seen

    def scout(self):
        self.lineup = [(4, 0, 0), (2, 0, 4), (0, 0, 4), (6, 0, 0), (1, 0, 4)]
        return self.seen

    def standing_members(self, side):
        return [4 * side + member for member in range(3)]

    def ignore(self, *_):
        pass

    plan_scouting = seed = ignore

    def choose(self, *_, dull=False):
        verdict = self.dull_verdict if dull and self.dull_verdict else self.verdict
        if isinstance(verdict, Exception):
            raise verdict
        return verdict

    score = choose


def played(answer=None, **results):
    driver = FakeDriver({"turn": answer or reply()})
    own = match.Match(FakeStage(**results), driver, None, {})
    return own, own.play(*TURN)


class TurnTest(unittest.TestCase):
    def test_an_equal_turn_conforms_without_a_fallback(self):
        own, differences = played()
        self.assertEqual((differences, own.departed("7", "turn 1")), ((), []))

    def test_every_altered_field_is_a_divergence(self):
        for name in SEEN:
            _, differences = played(reply(**{name: "7"}))
            self.assertEqual([one.name for one in differences], [name])

    def test_an_absent_or_unexpected_field_is_a_divergence(self):
        _, differences = played("events=1 0.hp=9")
        self.assertEqual({one.name for one in differences}, set(SEEN) - {"0.hp"})
        _, differences = played(reply(extra="1"))
        self.assertEqual([one.name for one in differences], ["extra"])

    def test_only_a_field_the_game_cannot_show_may_be_unseen(self):
        for name in SEEN:
            without = {other: value for other, value in SEEN.items() if other != name}
            _, differences = played(sharp=without, dull=without)
            self.assertEqual(differences == (), name in match.SOMETIMES_UNSEEN, name)

    def test_a_turn_that_conforms_with_the_lowest_wit_departs_with_both_values(self):
        own, differences = played(sharp={**SEEN, "4.hp": "5"})
        self.assertEqual(differences, ())
        departed = Divergence("7", "turn 1", (Difference("4.hp", "5", "0"),), match.LOWEST_WIT)
        self.assertEqual(own.departed("7", "turn 1"), [departed])
        self.assertEqual(own.departed("7", "turn 2"), [])

    def test_a_turn_without_a_target_departs_under_its_own_name(self):
        own, differences = played(sharp=NoTarget("slot 1 aims at slot 255"))
        self.assertEqual(differences, ())
        (departed,) = own.departed("7", "turn 1")
        self.assertEqual(departed.fallback, match.NO_TARGET)
        self.assertIn("slot 1 aims at slot 255", departed.text())

    def test_a_fallback_that_differs_is_a_plain_divergence(self):
        wrong = {**SEEN, "4.hp": "5"}
        for sharp in (wrong, NoTarget("slot 1 aims at slot 255")):
            own, differences = played(sharp=sharp, dull=wrong)
            self.assertEqual([one.name for one in differences], ["4.hp"])
            self.assertEqual(own.departed("7", "turn 1"), [])

    def test_no_other_fault_of_the_game_code_is_swallowed(self):
        for fault in (ArmFault("stray read"), EndlessTurn("no end"), DriverFault("stopped")):
            with self.assertRaisesRegex(type(fault), str(fault)):
                played(sharp=fault)


class MindTest(unittest.TestCase):
    def judged(self, **changes):
        verdict = Verdict(5, 4, 120, {"solo": "1:2", "synced": "0:0"})
        fields = {"skill": 5, "target": 4, "score": 120, "missing": 0, **verdict.generators}
        text = " ".join(f"{name}={value}" for name, value in {**fields, **changes}.items())
        driver = FakeDriver({"choose": text, "score": text})
        own = match.Match(FakeStage(verdict=verdict), driver, None, {})
        return own.judge(0, 1), own.judge_skill(0, 1, 0, 5)

    def test_a_choice_and_a_score_are_compared_field_by_field(self):
        self.assertEqual(self.judged(), ((), ()))
        for name in ("skill", "target", "score", "missing", "solo", "synced"):
            for differences in self.judged(**{name: "7"}):
                self.assertEqual([one.name for one in differences], [name])


class ChoiceTest(unittest.TestCase):
    def judged(self, sharp, dull):
        driver = FakeDriver({"choose": "skill=5 target=4 score=120 missing=0 solo=1:2 synced=0:0"})
        own = match.Match(FakeStage(verdict=sharp, dull_verdict=dull), driver, None, {})
        return own.judge(0, 1), own.departed("7", "turn 1 mind"), own.stage.restored

    @staticmethod
    def aimed(target):
        return Verdict(5, target, 120, {"solo": "1:2", "synced": "0:0"})

    def test_a_choice_that_conforms_at_its_own_wit_is_not_replayed(self):
        self.assertEqual(self.judged(self.aimed(4), None), ((), [], None))

    def test_a_target_of_the_lowest_wit_departs_with_both_values(self):
        differences, departed, restored = self.judged(self.aimed(6), self.aimed(4))
        self.assertEqual((differences, restored), ((), "moment"))
        wrong = (Difference("target", "6", "4"),)
        expected = Divergence("7", "turn 1 mind", wrong, match.CHOICE_LOWEST_WIT)
        self.assertEqual(departed, [expected])

    def test_a_choice_without_a_target_departs_under_its_own_name(self):
        lost = NoTarget("slot 0 aims at slot 255")
        differences, (departed,), _ = self.judged(lost, self.aimed(4))
        self.assertEqual((differences, departed.fallback), ((), match.CHOICE_NO_TARGET))

    def test_a_choice_wrong_at_every_wit_is_a_plain_divergence(self):
        for sharp in (self.aimed(6), NoTarget("slot 0 aims at slot 255")):
            differences, departed, _ = self.judged(sharp, self.aimed(5))
            self.assertEqual((differences, departed), ((Difference("target", "5", "4"),), []))


class ScoutTest(unittest.TestCase):
    def test_an_attempt_is_compared_field_by_field(self):
        for name in (None, *SEEN):
            fields = {**SEEN, name: "7"} if name else SEEN
            text = " ".join(f"{key}={value}" for key, value in fields.items())
            own = match.Match(FakeStage(), FakeDriver({"scout": text}), None, {})
            differences = own.scout(4, 100, 0, (1, 2))
            self.assertEqual([one.name for one in differences], [name] if name else [])


    def test_the_core_is_given_the_scouts_in_the_order_the_game_drew(self):
        driver = FakeDriver({"scout": " ".join(f"{key}={value}" for key, value in SEEN.items())})
        match.Match(FakeStage(), driver, None, {}).scout(4, 100, 3, (1, 2))
        self.assertEqual(driver.asked[-1], "scout 4 100 3 2 0 1")


class QuestionTest(unittest.TestCase):
    def asked(self, mode, prepared=False):
        own = mock.MagicMock()
        own.catalog.active_skills = [9]
        own.stage.is_prepared.return_value = prepared
        own.stage.standing_members.side_effect = lambda side: [4 * side]
        battle, counts = versus((fighter(),), (fighter(),), mode), Counter()
        for number in range(40):
            campaign.Commander(own, battle, Random(number)).question_a_mind(counts)
        self.assertEqual(counts["choices"], own.judge.call_count)
        self.assertEqual(counts["scores"], own.judge_skill.call_count)
        return own.judge.call_args_list, own.judge_skill.call_args_list

    def test_each_turn_questions_one_mind(self):
        choices, scores = self.asked(Mode.ARENA)
        self.assertEqual((len(choices), len(scores)), (40, 0))
        minds = {(slot, tactic) for slot in (0, 4) for tactic in range(4)}
        self.assertEqual({call.args for call in choices}, minds)

    def test_the_foes_of_a_solo_battle_are_asked_for_a_score(self):
        choices, scores = self.asked(Mode.SOLO)
        self.assertEqual(len(choices) + len(scores), 40)
        self.assertEqual({call.args[0] for call in choices}, {0})
        self.assertEqual({(call.args[0], call.args[3]) for call in scores}, {(4, 9)})

    def test_a_fighter_whose_action_is_prepared_is_not_questioned(self):
        self.assertEqual(self.asked(Mode.ARENA, prepared=True), ([], []))


class LoopTest(unittest.TestCase):
    def loop(self, lineup, standing):
        stage = SimpleNamespace(lineup=lineup, standing_members=lambda side: standing[side])
        return campaign._is_known_loop(SimpleNamespace(stage=stage))

    def test_only_the_two_known_loops_are_known(self):
        both, one = ([0], [4]), ([0], [])
        self.assertTrue(self.loop([(0, campaign.RELEASED_REVIVAL, 1)], both))
        self.assertTrue(self.loop([(3, 12, 0), (0, 1, 4)], one))
        self.assertFalse(self.loop([(3, 12, 0), (0, 1, 4)], both))
        self.assertFalse(self.loop([(0, 1, 4)], one))

    def test_an_unknown_loop_and_a_fault_of_a_battle_are_divergences(self):
        for fault in (EndlessTurn("no end"), ArmFault("stray read"), DriverFault("stopped")):
            outcome = self.battle(turn=fault)
            found = [(one.case, one.fallback) for one in outcome.divergences]
            self.assertEqual(found, [("7", "")])
            self.assertIn(str(fault), outcome.divergences[0].text())

    def battle(self, turn=(), mind=(), departed=()):
        own = mock.MagicMock(longest_log=0, counts={})
        own.departed.side_effect = lambda *_: list(departed)
        own.play.side_effect = [(), turn, *[()] * campaign.TURNS]
        own.stage.standing_members.return_value = [0]
        own.stage.lineup = []
        with mock.patch.object(campaign, "_battle"), mock.patch.object(campaign, "Commander"):
            campaign.Commander.return_value.question_a_mind.return_value = mind
            return campaign.play_battle(own, 7)

    def test_a_difference_in_a_later_turn_or_in_a_mind_is_a_divergence(self):
        wrong = (Difference("4.hp", "1", "2"),)
        self.assertEqual(self.battle().divergences, [])
        for answers, place in (({"turn": wrong}, "turn 2"), ({"mind": wrong}, "turn 1 mind")):
            found = self.battle(**answers).divergences
            self.assertEqual([(one.place, one.differences) for one in found], [(place, wrong)])

    def test_a_turn_that_departs_from_the_game_is_kept_with_the_battle(self):
        departed = Divergence("7", "turn 1", (), match.LOWEST_WIT)
        self.assertEqual(set(self.battle(departed=(departed,)).divergences), {departed})

    def test_a_known_loop_is_frozen_with_its_battle_and_its_turn(self):
        with mock.patch.object(campaign, "_is_known_loop", return_value=True):
            outcome = self.battle(turn=EndlessTurn("no end"))
        (loop,) = outcome.divergences
        self.assertEqual((loop.case, loop.place, loop.fallback), ("7", "turn 2", campaign.ENDLESS))
        self.assertEqual(outcome.counts[campaign.ENDLESS], 1)

    def test_a_choice_that_departs_is_kept_when_its_turn_never_ends(self):
        departed = Divergence("7", "turn 1 mind", (), match.CHOICE_LOWEST_WIT)
        found = self.battle(turn=EndlessTurn("no end"), departed=(departed,)).divergences
        self.assertEqual(found.count(departed), 3)

    def test_every_battle_of_a_shard_is_played(self):
        with (
            mock.patch.object(campaign, "ConditionMeter"),
            mock.patch.object(campaign, "play_battle", return_value=Outcome()) as play,
        ):
            campaign.play_battles(None, range(3, 8))
        self.assertEqual([call.args[1] for call in play.call_args_list], [3, 4, 5, 6, 7])
