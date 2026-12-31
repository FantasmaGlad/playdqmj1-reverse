from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

FAR = "int far(int x);\nint far(int x)\n{\n\treturn %s;\n}\n"


@bench_only
class Edges(unittest.TestCase):
    def verdicts(self, right: str, wrong: str) -> list[str]:
        sample = Sample(self)
        sample.compiled(right, {"far": {"arguments": ["r0"]}})
        found = []
        for text in (right, wrong):
            sample.ours(text)
            found.append(sample.verdict("far"))
        return found

    def test_the_least_value_of_a_type_is_given_in_a_register(self) -> None:
        self.assertEqual(self.verdicts(FAR % "(x < 0 ? -x : x) > 100", FAR % "x > 100 || x < -100"), ["equal", "DIVERGES"])


if __name__ == "__main__":
    unittest.main()
