from __future__ import annotations

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.case import Call, Case, Outcome
    from bench.comparison import NOWHERE, UNALIGNED, Comparison
    from bench.flags import Operand
    from bench.judge import STRICT, Judge, Plan
    from bench.partly import endless_difference, undefined_difference
    from bench.search import Budget, Kept, Search
    from bench.spans import FORGOTTEN, MOST_REACHES, Cut, Span
    from tests.sample import Sample
    from tests.test_partly import FLOWS, LOOP, ORIGINAL, TURNS, VARIABLE
except ModuleNotFoundError:
    Sample = None

CELL = 0x02100000
HEAD = "struct s { int a; u32 b; };\nint f(const struct s *p);\n"
SHORT = "static inline bool is_kind(%s k)\n{\n\treturn k == 337 || k == 338;\n}\n"
LOCAL = "\t%s k = p->b / 10;\n\n\treturn k == 337 || k == 338;\n"


def body(text: str) -> str:
    return f"int f(const struct s *p)\n{{\n{text}}}\n"


def outcome(*writes: int, fault: str | None = None, **others: object) -> Outcome:
    log = [(0, CELL, 4, value) for value in writes]
    return Outcome(0, 0, True, {}, [], fault, False, log=log, base=dict.fromkeys(range(CELL, CELL + 4), 0), **others)


def case() -> Case:
    return Case((0,) * 4, (), (0,), (bytes(32),), (0,), 0)


@bench_only
class Undefined(unittest.TestCase):
    def test_a_memory_that_ours_never_leaves_is_a_difference(self) -> None:
        original = outcome(3, fault="undefined", is_cut=True)
        self.assertIsNone(undefined_difference(original, outcome(3, 5)))
        self.assertIn("ours never leaves the memory", undefined_difference(original, outcome(5)))

    def test_another_fault_of_ours_is_a_difference(self) -> None:
        original = outcome(3, fault="undefined", is_cut=True)
        self.assertIsNone(undefined_difference(original, outcome(3, fault="undefined", is_cut=True)))
        self.assertEqual(undefined_difference(original, outcome(3, fault="unaligned", is_cut=True)), "ours: unaligned")
        self.assertIn("before an undefined value", undefined_difference(original, outcome(4, fault="undefined", is_cut=True)))

    def test_a_call_that_ours_adds_or_lacks_is_a_difference(self) -> None:
        call = Call(1, 2, (), {})
        original = replace(outcome(fault="undefined", is_cut=True), events=[call])
        self.assertIn("ours 0", undefined_difference(original, outcome(fault="undefined", is_cut=True)))
        self.assertIn("ours 2", undefined_difference(original, replace(outcome(fault="undefined", is_cut=True), events=[call, call])))


@bench_only
class Endless(unittest.TestCase):
    def test_ours_that_returns_later_is_a_difference(self) -> None:
        original, ours = outcome(1, 2, fault="endless"), outcome(1, fault="endless")
        self.assertEqual(endless_difference(original, ours, lambda is_ours, _: outcome(1, 2) if is_ours else original), "ours: it returns where the original never ends")

    def test_ours_is_followed_up_to_eight_times_further(self) -> None:
        original, ours, asked = outcome(1, 2, fault="endless"), outcome(1, fault="endless"), []

        def longer(is_ours: bool, times: int) -> Outcome:
            asked.append((is_ours, times))
            return outcome(1, 2, 3, fault="endless") if times == 8 else ours

        self.assertIsNone(endless_difference(original, ours, longer))
        self.assertEqual(asked, [(True, 2), (True, 8)])
        self.assertIn("in a loop that never ends", endless_difference(original, ours, lambda *_: ours))


@bench_only
class Compared(unittest.TestCase):
    def subject(self, original: Outcome, ours: Outcome, **others: object) -> SimpleNamespace:
        given = {"early": None, "is_patient": False, "stopped": 0, "endless_left": 1, "long_cases_left": 0, "most_calls": 1, "is_bottomless": False}
        return SimpleNamespace(**given | {
            "settled": lambda case: (case, original), "play_ours": lambda *_: ours, "play": lambda *_: outcome(), "allow": lambda _: None,
            "cells": list, "cells_of_ours": lambda _: [], "layout": None, "watch": SimpleNamespace(now={1}),
            "coverage": SimpleNamespace(seen=set()), "glimpsed": SimpleNamespace(seen=set()),
        } | others)

    def test_an_access_out_of_line_is_excused_by_a_wild_pointer_only(self) -> None:
        original, ours = outcome(3, fault="undefined", is_cut=True), outcome(3, fault=UNALIGNED, is_cut=True)
        found = Comparison(self.subject(original, ours)).of(case())
        self.assertEqual((found.difference, found.discarded), ("ours: unaligned", None))
        found = Comparison(self.subject(replace(original, is_wild=True), ours)).of(case())
        self.assertEqual((found.difference, found.discarded), (None, NOWHERE))

    def test_a_case_that_ends_after_all_lifts_the_limit(self) -> None:
        for whole, is_patient in ((outcome(), True), (outcome(fault="endless", is_cut=False), False)):
            subject = self.subject(outcome(fault="endless"), outcome(), play=lambda *_, whole=whole: whole)
            Comparison(subject)._played(case())
            self.assertEqual(subject.is_patient, is_patient)


@bench_only
class Kinds(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        self.sample.ours(TURNS % LOOP)

    def test_a_case_that_only_guides_is_not_played_after_each_call(self) -> None:
        judge, given = self.sample.judge(), []
        pool = [Kept(case(), [], is_guide=True), Kept(replace(case(), poison=1), [])]
        found = SimpleNamespace(differences=[], pool=pool, counts={})
        with patch.object(Search, "run", return_value=found), patch.object(Judge, "_be_strict", side_effect=lambda _part, _subject, kept, _seed: given.extend(kept)):
            part = judge.play("turns", STRICT, Plan((1,), Budget(1, 1.0), 1), 1)
        self.assertEqual([each.poison for each in given], [1])
        self.assertEqual([each.case.poison for each in part.findings.pool], [1])

    def test_what_a_longer_replay_reaches_does_not_count(self) -> None:
        subject = self.sample.judge().subject("turns", "simulated")
        ended = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 5, 4),))
        compared, marks = [], iter(range(100))

        def settled() -> None:
            subject.climbs[1].now.add(("replay", next(marks)))

        with patch.object(subject, "_settle", side_effect=settled), patch("bench.comparison.endless_difference", side_effect=lambda _o, _m, longer: compared.append(longer(True, 2))):
            subject.compare(ended)
        self.assertEqual((len(compared), subject.climbs[1].now), (1, {("replay", 0)}))


@bench_only
class Forgotten(unittest.TestCase):
    def test_cuts_beyond_the_most_that_are_followed_are_named(self) -> None:
        spans = [Span().cut(Cut(4 * rank, Operand(1), 16)) for rank in range(1, MOST_REACHES + 2)]
        whole = spans[0]
        for each in spans[1:-1]:
            whole = whole.joined(each)
        self.assertNotIn(FORGOTTEN, {each.cut for each in whole.reaches})
        whole = whole.joined(spans[-1])
        for found in (whole, whole.left(4), whole.left(20).right(20, False), whole.plus(whole), whole.cut(Cut(80, Operand(1), 8))):
            self.assertIn(FORGOTTEN, {each.cut for each in found.reaches})


@bench_only
class Neighbours(unittest.TestCase):
    def test_a_cut_before_two_neighbours_is_refused(self) -> None:
        sample = Sample(self)
        for made in (lambda kind: SHORT % kind + body("\treturn is_kind(p->b / 10);\n"), lambda kind: body(LOCAL % kind)):
            sample.compiled(HEAD + made("u32"), {"f": {"arguments": ["r0"]}, "is_kind": {"arguments": ["r0"]}})
            for kind, verdict in (("u32", "equal"), ("u16", "DIVERGES")):
                with self.subTest(kind=kind, text=made(kind)):
                    sample.ours(HEAD + made(kind))
                    report = sample.trial("f").report
                    self.assertEqual(report.verdict, verdict, report.reasons)


if __name__ == "__main__":
    unittest.main()
