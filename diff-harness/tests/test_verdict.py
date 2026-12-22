import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import mock

from harness import cli
from harness.battle.rules import RULES
from harness.battle.rules.script import Rule, perform
from harness.benches import BENCHES, Bench, Shard
from harness.gaps import Flaw, Gap, freeze, tally
from harness.report import Difference, Divergence, Outcome
from harness.verdict import SHOWN_CHANGES, Verdict, judge
from tests.test_cli import quietly
from tests.test_rules import FakeMatch

CASES = 6
FALLBACK = "easier"
FLAW = Flaw("late", "The core is late.")


def wrong(number, name="hp", actual="8", kind="case"):
    return Divergence(f"{kind}:{number}", "turn", (Difference(name, "9", actual),))


GAP = Gap((FLAW,), tally((wrong(1), wrong(4))))


def shards(name="fake"):
    return (Shard(name, "", range(start, start + 2)) for start in range(0, CASES, 2))


def locate(case):
    number = int(case.partition(":")[2])
    yield Shard("fake", "", range(number, number + 1), case)


def player(broken=(), raising=(), actual="8", departing=(), absent=()):
    def play(_shop, shard, _narrate):
        outcome = Outcome()
        for number in shard.numbers:
            if number in raising:
                raise RuntimeError(f"case {number} broke the bench")
            if number in absent:
                continue
            outcome.counts["cases"] += 1
            if number in broken:
                outcome.divergences.append(wrong(number, actual=actual))
            if number in departing:
                outcome.divergences.append(replace(wrong(number), fallback=FALLBACK))
        return outcome
    return play


def fake_bench(cut=shards, gap=None, name="fake", least=0, **habits):
    return Bench(
        name, "A bench without a ROM.", cut, locate, player(**habits),
        lambda counts: f"cases={counts['cases']}", ("cases",), {"cases": CASES}, gap,
        {"cases": least},
    )


def run(*benches, case=()):
    names = [bench.name for bench in benches]
    with (
        mock.patch.dict(cli.BENCHES, {bench.name: bench for bench in benches}),
        mock.patch.object(cli, "ProcessPoolExecutor", ThreadPoolExecutor),
        mock.patch.object(cli, "identify"), mock.patch.object(cli, "prepare"),
        mock.patch.object(cli.Materials, "gather"),
    ):
        return quietly(cli.main, ["a.nds", *names, "--jobs", "1", *case])


class NegativeControlTest(unittest.TestCase):
    def test_a_conforming_bench_exits_with_zero(self):
        code, output, _ = run(fake_bench())
        self.assertEqual(code, cli.CONFORMS)
        self.assertIn("fake OK cases=6 ", output)
        self.assertIn("\nconforms in ", output)

    def test_one_divergence_in_any_shard_exits_with_one(self):
        for number in range(CASES):
            code, output, _ = run(fake_bench(broken=(number,)))
            self.assertEqual(code, cli.DIVERGES)
            self.assertIn("fake DIVERGES", output)
            self.assertIn(f"case case:{number}, turn: hp: expected 9, got 8", output)
            self.assertIn("\ndiverges in ", output)

    def test_a_later_conforming_bench_does_not_hide_a_divergence(self):
        last = fake_bench(lambda: shards("last"), name="last")
        code, output, _ = run(fake_bench(broken=(1,)), last)
        self.assertEqual(code, cli.DIVERGES)
        self.assertIn("last OK", output)

    def test_an_exception_in_a_shard_is_never_a_success(self):
        with self.assertRaisesRegex(RuntimeError, "case 3 broke the bench"):
            run(fake_bench(raising=(3,)))

    def test_a_shard_that_is_not_played_exits_with_one(self):
        for cut in (lambda: iter(()), lambda: list(shards())[1:]):
            code, output, _ = run(fake_bench(cut))
            self.assertEqual(code, cli.DIVERGES)
            self.assertIn("fake INCOMPLETE", output)
            self.assertRegex(output, "cases: 6 due, [04] played")

    def test_a_replayed_case_gives_its_own_verdict(self):
        bench = fake_bench(broken=(3,), gap=GAP)
        self.assertEqual(run(bench, case=("--case", "case:2"))[0], cli.CONFORMS)
        self.assertEqual(run(bench, case=("--case", "case:3"))[0], cli.DIVERGES)

    def test_a_replay_that_compares_nothing_exits_with_two(self):
        bench = fake_bench(broken=(3,), absent=(2, 3))
        code, output, errors = run(bench, case=("--case", "case:2"))
        self.assertEqual(code, cli.UNAVAILABLE)
        self.assertIn("error: fake compares nothing in case case:2", errors)
        self.assertNotIn("conforms", output)

    def test_an_empty_case_never_runs_the_whole_bench(self):
        with mock.patch.object(cli, "_run_all") as whole, self.assertRaises(ValueError):
            run(fake_bench(), case=("--case", ""))
        whole.assert_not_called()

    def test_a_rule_that_plays_no_turn_is_a_divergence(self):
        outcome = perform(FakeMatch(), Rule("blow", lambda _: iter(()), ()))
        self.assertEqual([one.place for one in outcome.divergences], ["rule"])


class KnownGapTest(unittest.TestCase):
    def test_an_unchanged_gap_conforms_and_is_named(self):
        code, output, _ = run(fake_bench(broken=(1, 4), gap=GAP))
        self.assertEqual(code, cli.CONFORMS)
        self.assertIn("fake KNOWN_GAP cases=6 diverging=2 ", output)
        self.assertIn("known gap late: The core is late.", output)
        self.assertIn("conforms, except for the known gaps of fake (late)", output)

    def test_a_gap_that_widens_shrinks_or_closes_exits_with_one(self):
        for broken in ((1, 2, 4), (1,), ()):
            code, output, _ = run(fake_bench(broken=broken, gap=GAP))
            self.assertEqual(code, cli.DIVERGES)
            self.assertIn(f"case hp: 2 cases known to diverge, {len(broken)} do", output)

    def test_the_same_cases_with_another_value_exit_with_one(self):
        code, output, _ = run(fake_bench(broken=(1, 4), actual="7", gap=GAP))
        self.assertEqual(code, cli.DIVERGES)
        self.assertIn("case hp: 2 cases known to diverge, with other values", output)
        self.assertIn("case case:1, turn: hp: expected 9, got 7", output)

    def test_another_case_of_the_same_field_exits_with_one(self):
        code, output, _ = run(fake_bench(broken=(1, 3), gap=GAP))
        self.assertEqual(code, cli.DIVERGES)
        self.assertIn("with other values", output)

    def test_a_turn_replayed_more_easily_is_frozen_like_a_divergence(self):
        for gap, code in ((None, cli.DIVERGES), (Gap((FLAW,), {}), cli.DIVERGES)):
            self.assertEqual(run(fake_bench(departing=(2,), gap=gap))[0], code)
        known = tally((replace(wrong(2), fallback=FALLBACK),))
        self.assertEqual(set(known), {f"case {FALLBACK}"})
        code, output, _ = run(fake_bench(departing=(2,), gap=Gap((FLAW,), known)))
        self.assertEqual(code, cli.CONFORMS)
        self.assertIn(f"fake KNOWN_GAP cases=6 diverging=1 {FALLBACK}=1 ", output)
        self.assertEqual(run(fake_bench(gap=Gap((FLAW,), known)))[0], cli.DIVERGES)

    def test_a_changed_gap_shows_the_cases_of_the_change_only(self):
        found = [wrong(1), wrong(4)]
        self.assertEqual(GAP.suspects(found), [])
        found.append(wrong(2, name="mp"))
        self.assertEqual([one.case for one in GAP.suspects(found)], ["case:2"])

    def test_a_gap_in_another_field_or_kind_is_a_change(self):
        for other in (wrong(4, name="mp"), wrong(4, kind="other"), wrong(4, name="run")):
            self.assertEqual(len(list(GAP.changes([wrong(1), other]))), 2)

    def test_a_change_of_every_field_is_told_shortly(self):
        broken = [wrong(number, name=f"field {number}") for number in range(40)]
        _, told = judge(fake_bench(gap=GAP), Outcome(Counter(cases=CASES), broken), True)
        self.assertEqual(len(told), 1 + SHOWN_CHANGES + 1)
        self.assertEqual(told[-1], f"{41 - SHOWN_CHANGES} more changes of the gap")

    def test_the_freeze_does_not_depend_on_the_order_of_the_cases(self):
        self.assertEqual(freeze("a", "b"), freeze("b", "a"))
        self.assertNotEqual(freeze("a", "b"), freeze("a", "c"))

    def test_the_tally_counts_the_cases_of_each_kind_and_field(self):
        both = Difference("hp", "1", "2"), Difference("mp", "1", "2")
        found = [Divergence("a:1", "", both), Divergence("a:2", "", both[:1])]
        counted = {name: known.cases for name, known in tally(found).items()}
        self.assertEqual(counted, {"a hp": 2, "a mp": 1})


class DueTest(unittest.TestCase):
    def test_every_bench_says_how_much_is_due_and_refuses_an_empty_run(self):
        for name, bench in BENCHES.items():
            due = {**bench.due, **bench.least}
            self.assertTrue(due and all(count > 0 for count in due.values()), name)
            self.assertEqual(judge(bench, Outcome(), True)[0].conforms, False, name)
            self.assertFalse(bench.compares(Counter()), name)

    def test_a_least_due_accepts_more_and_refuses_less(self):
        for least, verdict in ((CASES - 1, "OK"), (CASES, "OK"), (CASES + 1, "INCOMPLETE")):
            _, output, _ = run(fake_bench(least=least))
            self.assertIn(f"fake {verdict}", output)

    def test_the_shards_of_a_bench_hold_each_case_that_is_due(self):
        units = {
            "formulas": ("vectors", "known"), "scouting": ("vectors",), "battles": ("battles",),
        }
        for name, counted in units.items():
            shards = list(BENCHES[name].shards())
            numbered = {(shard.part, number) for shard in shards for number in shard.numbers}
            self.assertEqual(len(numbered), sum(BENCHES[name].due[unit] for unit in counted))
            self.assertEqual(sum(len(shard.numbers) for shard in shards), len(numbered))
        self.assertEqual({shard.part for shard in BENCHES["rules"].shards()}, set(RULES))

    def test_only_two_verdicts_conform(self):
        self.assertEqual(
            [one for one in Verdict if one.conforms], [Verdict.OK, Verdict.KNOWN_GAP]
        )
