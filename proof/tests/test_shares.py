from __future__ import annotations

import re
import unittest
from collections import Counter

from tests.shares import PROOF, SHARES, is_in, names_in_the_folder, refusal_of

WORKFLOW = PROOF.parent / ".github/workflows/ci.yml"
MATRIX = re.compile(r"^ +part: \[(?P<parts>[0-9, ]+)\]$", re.MULTILINE)


class Shares(unittest.TestCase):
    def test_each_test_of_the_folder_is_in_one_share(self) -> None:
        names = names_in_the_folder()
        self.assertTrue(names)
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(sum(is_in(name, share) for share in SHARES), 1)

    def test_no_test_is_loaded_twice(self) -> None:
        self.assertEqual([name for name, count in Counter(names_in_the_folder()).items() if count > 1], [])

    def test_each_line_of_a_share_holds_a_test(self) -> None:
        names = names_in_the_folder()
        for each in (line for share in SHARES for line in share):
            with self.subTest(line=each):
                self.assertTrue(any(is_in(name, (each,)) for name in names))

    def test_the_workflow_runs_every_share(self) -> None:
        found = [[int(each) for each in parts.split(",")] for parts in MATRIX.findall(WORKFLOW.read_text())]
        self.assertEqual(found, [list(range(1, len(SHARES) + 1))])

    def test_a_line_without_a_test_or_with_one_skipped_is_refused(self) -> None:
        result = unittest.TestResult()
        self.assertIn("0 tests run", refusal_of("line", result) or "")
        result.testsRun = 2
        self.assertIsNone(refusal_of("line", result))
        result.addSkip(self, "no compiler")
        self.assertIn("1 skipped", refusal_of("line", result) or "")
        result.addUnexpectedSuccess(self)
        self.assertEqual(refusal_of("line", result), "line fails")


if __name__ == "__main__":
    unittest.main()
