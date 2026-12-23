import unittest
from collections import Counter
from random import Random
from types import SimpleNamespace
from unittest import mock

from harness.arm.machine import ArmFault
from harness.battle import campaign, match
from harness.battle.model import Mode, Order
from harness.battle.rules.cast import fighter, versus
from harness.battle.stage import EndlessTurn
from harness.battle.thinking import Verdict
from harness.core.driver import DriverFault, parse_fields
from harness.report import Difference, Outcome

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
    def __init__(self, seen=SEEN, verdict=None, strays=0, aims=(), holds=()):
        self.restored, self.strays, self.aimed_by = 0, strays, 11
        self.verdict, self.lineup, self.deeds = verdict, [], SimpleNamespace(performed=[0])
        self.seen, self.aims, self.verdicts = seen, dict(aims), dict(holds)

    def save(self):
        return "moment"

    def restore(self, _moment):
        self.restored += 1

    def play(self, _orders):
        if isinstance(self.seen, Exception):
            raise self.seen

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

    def choose(self, *_):
        return self.verdict

    score = choose

    def aim(self, _slot, skill):
        return self.aims[skill]

    def holds(self, _slot, _tactic, _skill, condition):
        return self.verdicts[condition]

    def draws(self):
        return 9


def played(answer=None, **stage):
    driver = FakeDriver({"turn": answer or reply()})
    own = match.Match(FakeStage(**stage), driver, None, {})
    return own, own.play(*TURN)


class TurnTest(unittest.TestCase):
    def test_an_equal_turn_conforms(self):
        own, differences = played(strays=2)
        self.assertEqual((differences, own.counts["turns"]), ((), 1))
        self.assertEqual(own.counts[match.STRAYS], 2)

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
            _, differences = played(seen=without)
            self.assertEqual(differences == (), name in match.SOMETIMES_UNSEEN, name)

    def test_no_fault_of_the_game_code_is_swallowed(self):
        for fault in (ArmFault("stray read"), EndlessTurn("no end"), DriverFault("stopped")):
            with self.assertRaisesRegex(type(fault), str(fault)):
                played(seen=fault)


class MindTest(unittest.TestCase):
    def judged(self, **changes):
        verdict = Verdict(5, 4, 120, {"solo": "1:2", "synced": "0:0"})
        fields = {"skill": 5, "target": 4, "score": 120, "missing": 0, **verdict.generators}
        text = " ".join(f"{name}={value}" for name, value in {**fields, **changes}.items())
        driver = FakeDriver({"choose": text, "score": text})
        own = match.Match(FakeStage(verdict=verdict), driver, None, {})
        return own.judge(0, 1), own.judge_skill(0, 1, 5)

    def test_a_choice_and_a_score_are_compared_field_by_field(self):
        self.assertEqual(self.judged(), ((), ()))
        for name in ("skill", "target", "score", "missing", "solo", "synced"):
            for differences in self.judged(**{name: "7"}):
                self.assertEqual([one.name for one in differences], [name])


class WeighTest(unittest.TestCase):
    def weighed(self, answer, holds):
        stage = FakeStage(holds=holds)
        own = match.Match(stage, FakeDriver({"verdicts": answer}), None, {})
        return own, own.weigh(2, 1, 9)

    def test_each_condition_is_compared_with_its_draws_from_the_same_state(self):
        own, differences = self.weighed("4=1:0 28=0:0", {4: True, 28: False})
        self.assertEqual(differences, ())
        self.assertEqual(own.driver.asked, ["verdicts 2 1 9"])
        self.assertEqual(own.stage.restored, 2)
        for answer in ("4=0:0 28=0:0", "4=1:1 28=0:0"):
            _, differences = self.weighed(answer, {4: True, 28: False})
            self.assertEqual([one.name for one in differences], ["4"])

    def test_a_condition_that_weighs_a_score_has_no_verdict(self):
        id = min(match.WEIGHED)
        _, differences = self.weighed(f"{id}=1:0", {})
        self.assertEqual(differences, ())


class AimTest(unittest.TestCase):
    def aimed(self, answer):
        stage = FakeStage(aims={1: 4, 9: 6}, strays=1)
        own = match.Match(stage, FakeDriver({"aim": answer}), None, {})
        return own, own.aim(2, (1, 9))

    def test_the_target_and_the_draws_of_each_skill_are_compared(self):
        own, differences = self.aimed("4:9 6:9")
        self.assertEqual(differences, ())
        self.assertEqual(own.driver.asked, ["aim 2 1 9"])
        self.assertEqual((own.counts["routine 11"], own.counts[match.STRAYS]), (2, 2))
        self.assertEqual(own.stage.restored, 3)
        for answer, name in (("5:9 6:9", "aim 1"), ("4:9 6:8", "aim 9")):
            _, differences = self.aimed(answer)
            self.assertEqual([one.name for one in differences], [name])

    def test_a_missing_answer_is_a_fault(self):
        with self.assertRaises(ValueError):
            self.aimed("4:9")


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

    def test_the_foes_of_a_solo_battle_are_asked_for_a_choice_or_a_score(self):
        choices, scores = self.asked(Mode.SOLO)
        self.assertEqual(len(choices) + len(scores), 40)
        self.assertEqual({call.args[0] for call in choices}, {0, 4})
        self.assertEqual({(call.args[0], call.args[2]) for call in scores}, {(4, 9)})

    def test_a_fighter_whose_action_is_prepared_is_not_questioned(self):
        self.assertEqual(self.asked(Mode.ARENA, prepared=True), ([], []))


    def test_the_aims_are_asked_of_a_standing_fighter(self):
        own = mock.MagicMock()
        own.catalog.active_skills = [*range(1, 12), 110, 111]
        own.stage.standing_members.side_effect = lambda side: [4 * side]
        for mode, offered in ((Mode.ARENA, 13), (Mode.SOLO, 11)):
            counts = Counter()
            commander = campaign.Commander(own, versus((fighter(),), (fighter(),), mode), Random(1))
            with mock.patch.object(campaign, "AIMS", offered):
                commander.question_aims(counts)
            slot, skills = own.aim.call_args.args
            self.assertIn(slot, (0, 4))
            self.assertEqual((len(set(skills)), counts["aims"]), (offered, offered))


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

    def battle(self, turn=(), mind=(), aims=(), weighed=()):
        own = mock.MagicMock(longest_log=0, counts={})
        own.play.side_effect = [(), turn, *[()] * campaign.TURNS]
        own.stage.standing_members.return_value = [0]
        own.stage.lineup = []
        with mock.patch.object(campaign, "_battle"), mock.patch.object(campaign, "Commander"):
            campaign.Commander.return_value.question_a_mind.return_value = mind
            campaign.Commander.return_value.question_aims.return_value = aims
            campaign.Commander.return_value.question_conditions.return_value = weighed
            return campaign.play_battle(own, 7)

    def test_a_difference_in_a_later_turn_or_in_a_question_is_a_divergence(self):
        wrong = (Difference("4.hp", "1", "2"),)
        self.assertEqual(self.battle().divergences, [])
        for answers, place in (
            ({"turn": wrong}, "turn 2"), ({"mind": wrong}, "turn 1 mind"),
            ({"aims": wrong}, "turn 1 mind"), ({"weighed": wrong}, "turn 1 mind"),
        ):
            found = self.battle(**answers).divergences
            self.assertEqual([(one.place, one.differences) for one in found], [(place, wrong)])

    def test_a_known_loop_is_frozen_with_its_battle_and_its_turn(self):
        with mock.patch.object(campaign, "_is_known_loop", return_value=True):
            outcome = self.battle(turn=EndlessTurn("no end"))
        (loop,) = outcome.divergences
        self.assertEqual((loop.case, loop.place, loop.fallback), ("7", "turn 2", campaign.ENDLESS))
        self.assertEqual(outcome.counts[campaign.ENDLESS], 1)

    def test_every_battle_of_a_shard_is_played(self):
        with (
            mock.patch.object(campaign, "ConditionMeter"),
            mock.patch.object(campaign, "play_battle", return_value=Outcome()) as play,
        ):
            campaign.play_battles(None, range(3, 8))
        self.assertEqual([call.args[1] for call in play.call_args_list], [3, 4, 5, 6, 7])
