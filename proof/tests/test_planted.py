from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from tests import test_commands
from tests.needs import bench_only

try:
    from bench.cuts import CLOSING
    from bench.mutants import REFUSED, SAME, Mutants
except ModuleNotFoundError:
    Mutants = None

LINE = "\tvariable[1] = v %s variable[0] ? variable[0] : v;\n"
WHOLE = "extern int variable[2];\nint clamp(int v);\nint clamp(int v)\n{\n%s\treturn variable[1];\n}\n"


def answered(self, _name, _drawn, known, _end, work, batch) -> dict[int, str]:
    known |= {each.rank: REFUSED if work == self.judge else "[]" if each.rank == CLOSING else SAME for each in batch}
    return {}


@bench_only
class Proportion(unittest.TestCase):
    run_main = test_commands.Commands.run_main

    def setUp(self) -> None:
        test_commands.Commands.setUp(self)

    def report(self, lines: int, *arguments: str) -> dict:
        self.sample.ours(WHOLE % (LINE % ">" * lines))
        with patch.object(Mutants, "_answered", answered):
            return json.loads(self.run_main("mutants", "clamp", "--json", "--fresh", *arguments)[1])["reports"][0]

    def test_the_faults_follow_the_places(self) -> None:
        for lines, least, most in ((1, 1, 10), (12, 11, 59), (90, 60, 60)):
            report = self.report(lines)
            with self.subTest(lines=lines, places=report["sites"]):
                self.assertTrue(least <= report["refused"] <= most, report["refused"])
                self.assertEqual(report["refused"], min(max(10, -(-report["sites"] // 10)), 60, report["sites"]))
                self.assertEqual(report["verdict"], "equal", report["reasons"])

    def test_a_count_below_the_places_is_not_enough(self) -> None:
        report = self.report(12, "--count", "10")
        self.assertEqual((report["refused"], report["verdict"]), (10, "PARTIAL"))
        self.assertRegex(report["reasons"][-1], r"^10 faults judged, \d\d needed")


if __name__ == "__main__":
    unittest.main()
