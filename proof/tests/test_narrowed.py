from __future__ import annotations

import json
import unittest

from tests import test_commands
from tests.needs import bench_only

try:
    from tests.sample import VARIABLE
except ModuleNotFoundError:
    VARIABLE = 0

CLAMP = "extern int variable[2];\nint clamp(int v);\nint clamp(int v)\n{\n\tif (variable[0] > 200)\n\t\treturn variable[1] = v > variable[0] ? variable[0] : v;\n\tvariable[1] = v > variable[0] ? variable[0] : v;\n\treturn variable[1];\n}\n"
WIDE, NARROW = (f"* {VARIABLE:#010x} 4 1 0 4 whole {most} : its only writer stops there\n" for most in (100_000, 100))


@bench_only
class Narrowed(unittest.TestCase):
    run_main = test_commands.Commands.run_main

    def setUp(self) -> None:
        test_commands.Commands.setUp(self)
        self.sample.original(test_commands.ORIGINAL, {"clamp": {"arguments": ["r0"]}, "lonely": {"arguments": ["r0"]}}, {"variable": VARIABLE})
        self.sample.ours(CLAMP)
        self.bound(WIDE)

    def bound(self, line: str) -> None:
        self.sample.write("rom/eur/domains.txt", line)

    def planted(self, *more: str) -> dict:
        return json.loads(self.run_main("mutants", "clamp", "--json", *more)[1])["reports"][0]

    def test_a_line_that_only_the_cases_touch_renews_the_faults(self) -> None:
        self.assertEqual(self.planted()["verdict"], "equal")
        self.assertTrue(self.planted().get("held"))
        self.bound(NARROW)
        report = self.planted()
        self.assertEqual((report["verdict"], report.get("held")), ("PARTIAL", None))
        self.assertEqual(report, self.planted("--fresh"))

    def test_the_answers_of_another_machine_fall_with_the_line(self) -> None:
        self.planted("--faults", "0:3")
        results = self.sample.tree / "build/proof/results/arm9"
        shares = {path: path.read_bytes() for path in results.glob("*.faults*.json")}
        self.assertTrue(shares)
        self.assertEqual(self.planted()["verdict"], "equal")
        shares |= {path: path.read_bytes() for path in results.glob("*.faults*.json")}
        for path in results.glob("*"):
            path.unlink()
        for path, content in shares.items():
            path.write_bytes(content)
        self.assertEqual(self.planted("--within", "0")["verdict"], "equal")
        self.bound(NARROW)
        for path, content in shares.items():
            path.write_bytes(content)
        self.assertEqual(self.planted("--within", "0")["verdict"], "WAITING")


if __name__ == "__main__":
    unittest.main()
