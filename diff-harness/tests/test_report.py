import unittest

from harness.report import SHOWN_DIFFERENCES, Difference, Divergence, Outcome, compare, fault


class CompareTest(unittest.TestCase):
    def test_equal_fields_leave_no_difference(self):
        self.assertEqual(compare({"a": "1"}, {"a": "1"}), ())
        self.assertEqual(compare({"a": 1}, {"a": "1"}), ())

    def test_each_altered_field_is_named_with_both_values(self):
        expected = {name: "1" for name in "abcdef"}
        for name in expected:
            found = compare(expected, expected | {name: "2"})
            self.assertEqual(found, (Difference(name, "1", "2"),))

    def test_a_missing_and_an_unexpected_field_are_seen(self):
        self.assertEqual(compare({"a": "1"}, {}), (Difference("a", "1", "absent"),))
        self.assertEqual(compare({}, {"a": "1"}), (Difference("a", "absent", "1"),))


class DivergenceTest(unittest.TestCase):
    def test_a_long_divergence_says_how_much_it_hides(self):
        many = tuple(Difference(str(n), "1", "2") for n in range(SHOWN_DIFFERENCES + 2))
        text = Divergence("7", "turn 3", many).text()
        self.assertTrue(text.startswith("turn 3: 0: expected 1, got 2; "))
        self.assertTrue(text.endswith("; 2 more"))

    def test_a_fault_is_a_divergence(self):
        text = fault("7", "turn 1", ValueError("no end")).text()
        self.assertEqual(text, "turn 1: run: expected a result, got no end")

    def test_an_outcome_adds_counts_and_keeps_divergences(self):
        first, second = Outcome(), Outcome()
        first.counts["turns"], second.counts["turns"] = 2, 3
        second.divergences.append(fault("1", "turn", ValueError("x")))
        second.notes["scene"] = ["line"]
        first.absorb(second)
        self.assertEqual((first.counts["turns"], len(first.divergences)), (5, 1))
        self.assertEqual(first.notes, {"scene": ["line"]})
