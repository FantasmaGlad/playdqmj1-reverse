from __future__ import annotations

import re
import unittest
from collections.abc import Callable, Iterator
from unittest.mock import patch

from tests.corpus import LOADS, PAIRS, Pair
from tests.needs import bench_only
from tests.verdicts import MODES, REFUSED, VERDICTS

try:
    from bench.judge import Report
    from tests.sample import VARIABLE, Limits, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

PARTS = 4
FEW = {"simulated": 40, "strict": 40, "real": 500}
CASES = {"simulated": 1500, "strict": 2000, "real": 3000}
ORDINARY, SLOW = [pair for pair in PAIRS if not pair.is_slow], [pair for pair in PAIRS if pair.is_slow]
LINE = re.compile(r"ours \w+ [0-9a-f]{16} \S+ (?P<outcome>\S+)$")


@bench_only
class Judged(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def _report(self, pair: Pair, text: str, mode: str) -> Report:
        name = "g" if pair.kind == "word" else "f"
        load = LOADS.get(pair.kind, "")
        self.sample.original(
            f".type {name}, %function\n{name}:\n    {load}\n    {pair.original}\n    .ltorg\n.set variable, {VARIABLE:#x}",
            {name: {} if pair.kind == "global" else {"arguments": ["r0", "r1"][: 1 + (pair.kind == "met")]}}, {"variable": VARIABLE},
        )
        self.sample.ours(pair.text(text))
        if not pair.is_long:
            return self.sample.trial(name, mode, CASES[mode]).report
        limits = Limits(None if text == pair.right else 1, 100.0 if pair.name == "loop that hangs" else 300.0, FEW[mode] if mode == "strict" else None)
        return self.sample.trial(name, mode, FEW[mode], limits=limits).report

    def _judged(self, pair: Pair, text: str, mode: str, admitted: Callable[[str], bool]) -> tuple[Report, frozenset[str]]:
        self.sample.write("rom/eur/justified.txt", "")
        report = self._report(pair, text, mode)
        found = [each for each in map(LINE.search, report.reasons) if each is not None and admitted(each["outcome"])]
        if not found:
            return report, frozenset()
        self.sample.write("rom/eur/justified.txt", "".join(sorted(f"{each[0]} : read against the instructions\n" for each in found)))
        return self._report(pair, text, mode), frozenset(each["outcome"] for each in found)

    def _both(self, pair: Pair, mode: str) -> Iterator[tuple[str, Report]]:
        right, excused = self._judged(pair, pair.right, mode, lambda outcome: bool(pair.lines) and outcome.startswith(pair.lines))
        yield "right", right
        yield "wrong", self._judged(pair, pair.wrong, mode, excused.__contains__)[0]

    def check(self, pair: Pair, mode: str, side: str, report: Report) -> None:
        told = VERDICTS.get(pair.name, REFUSED)[MODES.index(mode)]
        with self.subTest(pair=pair.name, mode=mode, side=side):
            self.assertEqual(report.verdict, "equal" if side == "right" else told, report.reasons)


@bench_only
class Corpus(Judged):
    part = 0

    def test_each_right_function_is_equal_and_each_wrong_one_has_its_verdict(self) -> None:
        for pair in ORDINARY[self.part :: PARTS]:
            for mode in MODES:
                for side, report in self._both(pair, mode):
                    self.check(pair, mode, side, report)


class SlowPair:
    pair: Pair
    mode: str

    def test_the_right_function_is_equal(self) -> None:
        self.check(self.pair, self.mode, "right", self._report(self.pair, self.pair.right, self.mode))

    def test_the_wrong_function_has_its_verdict(self) -> None:
        self.check(self.pair, self.mode, "wrong", self._report(self.pair, self.pair.wrong, self.mode))


@bench_only
class Named(Judged):
    def test_a_cut_that_no_case_shows_is_named(self) -> None:
        with patch("bench.inputs.RAISED", 0), patch("bench.aim.Rising.setters", return_value=()):
            for pair in (each for each in PAIRS if each.name.startswith(("cut", "bits", "one bit"))):
                with self.subTest(pair=pair.name):
                    self.sample.write("rom/eur/justified.txt", "")
                    report = self._report(pair, pair.wrong, "simulated")
                    self.assertTrue(report.verdict == "DIVERGES" or any("above-" in each for each in report.reasons), report.reasons)


@bench_only
class Unswept(Judged):
    def test_an_entry_left_without_its_line_is_never_equal(self) -> None:
        pair = next(each for each in PAIRS if each.name == "table of masks of a quotient")
        for mode in MODES:
            for text in (pair.right, pair.wrong):
                with self.subTest(mode=mode, side="right" if text == pair.right else "wrong"):
                    report = self._report(pair, text, mode)
                    found = [LINE.search(each) for each in report.reasons]
                    self.assertEqual(report.verdict, "PARTIAL", report.reasons)
                    self.assertTrue(found and all(each and each["outcome"].startswith("unswept:") for each in found), report.reasons)


@bench_only
class Undefined(Judged):
    def test_what_follows_an_undefined_value_is_told(self) -> None:
        for pair in (each for each in PAIRS if each.name.startswith("undefined")):
            with self.subTest(pair=pair.name):
                report = self._report(pair, pair.wrong, "simulated")
                self.assertGreater(report.counts["compared in part"], 0)
                self.assertEqual(bool(report.undefined), pair.kind == "global", report.undefined)


for rank in range(1, PARTS):
    globals()[f"Corpus{rank}"] = type(f"Corpus{rank}", (Corpus,), {"part": rank})
for slow in SLOW:
    for each in MODES:
        name = f"{slow.name} {each}".title().replace(" ", "")
        globals()[name] = bench_only(type(name, (SlowPair, Judged), {"pair": slow, "mode": each}))

if __name__ == "__main__":
    unittest.main()
