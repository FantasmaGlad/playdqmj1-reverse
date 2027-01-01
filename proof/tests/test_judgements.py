from __future__ import annotations

import unittest
from unittest.mock import patch

from tests.needs import bench_only
from tests.test_doubts import FLOWS, ORIGINAL

try:
    from bench.case import Case
    from bench.judge import PLANS
    from bench.search import Findings, Kept, Search
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None


@bench_only
class Judgements(unittest.TestCase):
    RIGHT = "extern int variable[8];\nvoid clears(void);\nvoid clears(void)\n{\n\tvariable[0] = 0;\n}\n"

    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        self.sample.ours(self.RIGHT)

    def test_a_search_stopped_by_the_clock_is_short(self) -> None:
        with patch("bench.judge.Search.run", side_effect=lambda _budget: Findings(valid=1500, is_cut_short=True)):
            self.assertEqual(self.sample.verdict("clears"), "SHORT")

    def test_what_does_not_repeat_is_not_equal(self) -> None:
        run = Search.run

        def shaken(search: Search, budget: object) -> Findings:
            found = run(search, budget)
            found.counts["unstable"] += 1
            return found

        with patch("bench.judge.Search.run", shaken):
            report = self.sample.trial("clears").report
        self.assertEqual((report.verdict, report.reasons), ("PARTIAL", ["4 cases do not repeat on new processors"]))

    def test_the_last_replay_is_on_new_processors_and_its_differences_count(self) -> None:
        self.sample.ours(self.RIGHT.replace("variable[0] = 0", "variable[0] = 1"))
        subject = self.sample.judge().subject("clears", "simulated")
        search = Search(subject, 1)
        search.found.pool = [Kept(search.inputs.fresh(), [])]
        held, compare, used = subject.original, subject.compare, []

        def followed(case: Case) -> object:
            used.append(subject.original)
            return compare(case)

        with patch.object(subject, "compare", followed):
            search.confirm()
        self.assertEqual(len(search.found.differences), 1)
        self.assertTrue(used)
        self.assertNotIn(held, used)

    def test_coverage_comes_from_the_last_replay_alone(self) -> None:
        with patch("bench.search.Search.confirm", return_value=None):
            report = self.sample.trial("clears").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(" ".join(report.reasons), "never executed")

    def test_the_plans_that_make_a_proof(self) -> None:
        self.assertGreaterEqual(min(plan.least for plan in PLANS.values()), 500)


if __name__ == "__main__":
    unittest.main()
