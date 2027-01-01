from __future__ import annotations

import unittest
from unittest.mock import PropertyMock, patch

from tests.corpus import PAIRS, Pair
from tests.needs import bench_only
from tests.test_corpus import Judged

try:
    from bench.aim import Mine
    from bench.subject import Subject
    from tests.sample import Limits
except ModuleNotFoundError:
    Subject = None


def named(name: str) -> Pair:
    return next(each for each in PAIRS if each.name == name)


@bench_only
class Renewed(Judged):
    def _subject(self, pair: Pair, mode: str) -> Subject:
        self._report(pair, pair.right, "simulated")
        subject = self.sample.judge().subject("g" if pair.kind == "word" else "f", mode)
        self.addCleanup(subject.retire)
        return subject

    def _seen_while_aimed_at(self, name: str, mode: str) -> None:
        subject = self._subject(named(name), mode)
        side = Mine(subject)
        asked = [(address, wanted) for address in (*side.gauge.aims, *side.gauge.entries) for wanted in side.wanted(address)]
        self.assertTrue(asked)
        subject.coverage.seen |= subject.sought
        subject.renew()
        self.assertTrue(all(side.is_met(address, wanted) and side.is_glimpsed(address, wanted) for address, wanted in asked))
        self.assertEqual(list(side.setters()), [])

    def test_an_outcome_seen_while_it_is_aimed_at_is_met(self) -> None:
        for name in ("clamped", "added plain int", "table of masks"):
            with self.subTest(name):
                self._seen_while_aimed_at(name, "simulated")

    def test_with_real_callees_the_last_outcome_may_be_seen_while_it_is_aimed_at(self) -> None:
        self._seen_while_aimed_at("table of masks", "real")

    def test_processors_renewed_at_each_case_stop_nothing(self) -> None:
        worn = patch("bench.memory.Memory.is_worn", PropertyMock(return_value=True))
        with worn, patch("bench.aim.MOST_PLAYS", 6), patch("bench.aim.MOST_SOFT_PLAYS", 6):
            pair = named("table of masks")
            self._report(pair, pair.right, "simulated")
            for mode in ("simulated", "real"):
                self.assertIn(self.sample.trial("f", mode, 20, limits=Limits(1, 15.0, 0)).report.verdict, ("equal", "SHORT", "PARTIAL"))


if __name__ == "__main__":
    unittest.main()
