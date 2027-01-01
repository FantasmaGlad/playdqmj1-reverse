from __future__ import annotations

import random
import unittest

from bench.source import bodies_of, faults_in, tokens_of

SOURCE = """@include "a.h"
@define TWICE(x) \\
\t((x) * 2)
/* outer(1); */
static int helper(int a) { return a & 1; }
__attribute__((noinline)) int outer(int a, struct pair *p)
{
\tu8 b = a + 1;
\tint c = -a;

\tif (a < 3 && !p->x)
\t\tp->y = TWICE(c); // p->y = 3;
\thelper(b);
\treturn "a < b"[0] == 0x10u;
}
"""


class Faults(unittest.TestCase):
    def faults(self, *names: str) -> list[str]:
        return sorted(each.shown for each in faults_in(SOURCE, frozenset(names), random.Random(1)))

    def test_a_decimal_constant_changes_by_its_last_digit(self) -> None:
        source = "double f(int a)\n{\n\treturn a * 0.08f + 400.0 - 0.9;\n}\n"
        changes = {each.shown for each in faults_in(source, frozenset(("f",)), random.Random(1)) if "." in each.shown}
        self.assertEqual(changes, {
            "0.08f becomes 0.09f", "0.08f becomes 0.07f", "400.0 becomes 401.0", "400.0 becomes 399.0", "0.9 becomes 1.0", "0.9 becomes 0.8",
        })

    def test_bodies_are_found_and_macros_are_not(self) -> None:
        self.assertEqual(list(bodies_of(tokens_of(SOURCE))), ["helper", "outer"])

    def test_each_kind_of_fault_is_drawn(self) -> None:
        found = self.faults("outer")
        for wanted in (
            "< becomes <=", "&& becomes ||", "! becomes nothing", "+ becomes -", "== becomes !=", "3 becomes 4", "3 becomes 2",
            "0x10u becomes 17u", "u8 becomes s8", "p->y = TWICE(c) becomes nothing", "helper(b) becomes nothing", "x becomes y",
        ):
            self.assertIn(wanted, found)

    def test_a_sign_a_text_and_a_comment_are_left_alone(self) -> None:
        found = self.faults("outer")
        self.assertNotIn("- becomes +", found)
        self.assertEqual(found.count("< becomes <="), 1)
        self.assertFalse(any("noinline" in each or "TWICE becomes" in each for each in found))

    def test_only_the_named_functions_are_changed(self) -> None:
        self.assertEqual(self.faults("helper"), ["& becomes |", "1 becomes 0", "1 becomes 2"])

    def test_a_call_through_a_table_or_a_field_can_go(self) -> None:
        for text, can_go in (
            ("table[rank]()", True), ("rules.table[rank](a, (b))", True), ("p->turn(a)", True), ("(*at)(a)", True), ("if (a) table[rank]()", True),
            ("table[rank]", False), ("return table[rank]()", False), ("break", False),
        ):
            found = faults_in(f"void f(int a)\n{{\n\t{text};\n}}\n", frozenset(("f",)), random.Random(1))
            with self.subTest(text=text):
                self.assertEqual(f"{text.removeprefix('if (a) ')} becomes nothing" in {each.shown for each in found}, can_go or text == "break")

    def test_a_planted_fault_changes_one_place(self) -> None:
        for fault in faults_in(SOURCE, frozenset({"outer"}), random.Random(1)):
            planted = fault.planted(SOURCE)
            self.assertNotEqual(planted, SOURCE)
            self.assertEqual(planted[: fault.start], SOURCE[: fault.start])
            self.assertTrue(planted.endswith(SOURCE[fault.end :]))

    def test_the_draw_depends_on_the_seed_alone(self) -> None:
        first, second = (faults_in(SOURCE, frozenset({"outer"}), random.Random(3)) for _ in range(2))
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
