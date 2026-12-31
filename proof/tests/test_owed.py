from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.judge import holes_of
    from bench.mutants import Mutants
    from bench.subject import Subject
    from tests import test_systematic
    from tests.sample import VARIABLE, Sample
    from tests.test_lasts import SEARCH
    from tests.test_severed import body
    from tests.test_systematic import HEAD, STACKED
except ModuleNotFoundError:
    VARIABLE, Sample, Mutants = 0, None, object

ROWS = 200


@bench_only
class Owed(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.compiled(SEARCH % ROWS, {"find": {"arguments": ["r0"]}}, f".set rows, {VARIABLE:#x}")
        self.sample.ours(SEARCH % ROWS)

    def subject(self, *seen: tuple) -> Subject:
        subject = Subject(self.sample.bench(), "find", self.sample.state, False, is_played=False)
        subject.confirmed.seen |= set(seen)
        return subject

    @staticmethod
    def rows(subject: Subject, count: int, *met: int) -> set[tuple]:
        found = set()
        for is_ours, tables in ((False, subject.tables), (True, subject.mine.tables)):
            site = min(tables.sites)
            found |= {("row read", is_ours, site, VARIABLE + 4 * rank) for rank in range(count)}
            found |= {("row equal", is_ours, site, VARIABLE + 4 * rank) for rank in met}
        return found

    def test_a_row_that_no_case_met_is_owed_on_both_sides(self) -> None:
        subject = self.subject()
        owed = subject.owed(self.rows(subject, 3, 0, 2))
        self.assertEqual({(each[0], each[2]) for each in owed}, {("above", "row-1"), ("ours", "row-1")})
        self.assertFalse(subject.owed(self.rows(subject, 3, 0, 1, 2)))

    def test_a_row_that_no_case_met_is_told(self) -> None:
        subject = self.subject()
        subject.confirmed.seen |= self.rows(subject, 25, 0)
        reasons, site = holes_of(subject, "simulated", []), min(subject.tables.sites)
        self.assertIn(f"never seen: {site:#010x} {', '.join(f'row-{rank}' for rank in range(1, 21))} and 4 more", reasons)
        self.assertTrue(any("never seen in ours" in each and each.endswith("row-1-24") for each in reasons), reasons)

    def test_the_last_turn_and_a_row_are_said_infeasible(self) -> None:
        subject = self.subject()
        branch, site = subject.lasts.branches[0], min(subject.tables.sites)
        turned = ("turned", False, branch.bound.setter.address, 9)
        rows = {each for each in self.rows(subject, 3, 0) if not each[1]}
        self.sample.write("rom/eur/infeasible.txt", "".join(sorted(f"find {at:#010x} {name} : no case does\n" for at, name in ((branch.at, "last-0"), (site, "row-1")))))
        subject = self.subject(turned, *rows)
        self.assertEqual({each[2] for each in subject.owed(subject.confirmed.seen) if each[0] == "above"}, {"last-1", "row-2"})
        self.assertFalse([each for each in holes_of(subject, "simulated", []) if "said infeasible" in each])
        subject = self.subject(*rows, ("above", branch.at, "last-0"), ("row equal", False, site, VARIABLE + 4))
        told = [each for each in holes_of(subject, "simulated", []) if "said infeasible" in each]
        self.assertEqual(sorted(told), sorted(f"{at:#010x} {name} is said infeasible and is reached" for at, name in ((branch.at, "last-0"), (site, "row-1"))))

    def test_a_last_turn_that_does_not_exist_is_not_infeasible(self) -> None:
        subject = self.subject()
        branch = subject.lasts.branches[0]
        self.sample.write("rom/eur/infeasible.txt", f"find {branch.at:#010x} last-9 : no case does\n")
        self.assertIn(f"{branch.at:#010x} last-9 is said infeasible and the instruction has no such outcome", holes_of(self.subject(), "simulated", []))

    def test_a_line_of_ours_excuses_the_last_turn(self) -> None:
        subject = self.subject()
        branch = subject.mine.lasts.branches[0]
        goal, turned = ("ours", branch.at, "last-0", 0), ("turned", True, branch.bound.setter.address, 9)
        self.assertIn(goal, subject.owed({turned}))
        self.sample.write("rom/eur/justified.txt", f"ours find {subject.mark} {' '.join(subject.mine.told(goal))} : no case does\n")
        subject = self.subject(turned)
        self.assertEqual({each[2] for each in subject.owed({turned})}, {"last-1"})
        self.assertFalse([each for each in holes_of(subject, "simulated", []) if "is justified" in each])

    def test_the_processors_are_made_again_only_when_less_is_followed(self) -> None:
        subject = Subject(self.sample.bench(), "find", self.sample.state, False)
        self.addCleanup(subject.retire)
        subject.counted.seen -= subject.counted.seen
        with patch.object(subject, "renew") as renewed:
            subject.lighten()
            renewed.assert_not_called()
            branch = subject.lasts.branches[0]
            subject.counted.seen.add(("above", branch.at, "last-0"))
            subject.lighten()
            renewed.assert_not_called()
            subject.counted.seen.add(("above", branch.at, "last-1"))
            subject.lighten()
            renewed.assert_called_once()


@bench_only
class Told(unittest.TestCase):
    def setUp(self) -> None:
        self.survivors = test_systematic.Survivors()
        self.survivors.setUp()
        self.addCleanup(self.survivors.doCleanups)
        self.right, self.wrong = (body(STACKED % kind) for kind in ("u32", "u16"))

    def test_a_fault_of_a_form_whose_process_dies_is_told(self) -> None:
        for name in ("sorted_out", "judge"):
            whole = getattr(Mutants, name)

            def dying(mutants: Mutants, planted: object, whole: object = whole) -> str:
                return os._exit(3) if planted.fault.is_width else whole(mutants, planted)

            with self.subTest(name=name), patch.object(Mutants, name, dying):
                report = self.survivors.planted(self.right, self.wrong)
                self.assertEqual(report["verdict"], "PARTIAL")
                self.assertTrue(any("u16 becomes unsigned int: crashed, the process ended with code 3" in each for each in report["reasons"]), report["reasons"])

    def test_the_line_of_a_survivor_of_a_form_is_not_idle(self) -> None:
        report = self.survivors.planted(self.right, self.wrong)
        self.assertTrue(any("u16 becomes unsigned int" in each for each in report["reasons"]), report["reasons"])
        marks = {each.split()[3].rstrip(",") for each in report["reasons"]}
        self.survivors.commands.sample.write("rom/eur/justified.txt", "".join(f"mutant f {mark} : no case tells them apart\n" for mark in sorted(marks)))
        self.survivors.commands.sample.ours(HEAD + self.wrong)
        report = self.survivors.commands.planted("f")
        self.assertEqual((report["verdict"], report["reasons"], report["justified"]), ("equal", [], len(marks)))


if __name__ == "__main__":
    unittest.main()
