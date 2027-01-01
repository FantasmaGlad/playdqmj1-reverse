from __future__ import annotations

import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.deeper import DEEP, moving
    from bench.levels import LEVEL, by_feeder, sides_of, without_reader
    from bench.objects import POINTERS
    from bench.ours import PASSED, TAKEN
    from bench.search import Search
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

HEAD = "int f(const u8 *p, u32 a, u32 b);\n"
BODY = HEAD + "int f(const u8 *p, u32 a, u32 b)\n{\n\t(void)p, (void)a, (void)b;\n%s}\n"
JOINED = '\tu8 t[8];\n\tconst u8 *at = t;\n\n\t__asm__ volatile("" : "=m"(t));\n\tif (a)\n\t\tat = t + (b & 7);\n\telse\n\t\t__asm__ volatile("" ::: "r5", "memory");\n\treturn *at;\n'
MOVED = '\tint found = 1;\n\n\t__asm__("movs r3, %1\\n\\tmoveq %0, #0" : "+r"(found) : "r"(p) : "r3", "cc");\n\treturn found;\n'


@bench_only
class OfOurs(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(".type f, %function\nf:\n    mov r0, #1\n    bx lr", {"f": {"arguments": ["r0", "r1", "r2"]}})

    def search(self, text: str) -> Search:
        self.sample.ours(BODY % text)
        return Search(self.sample.judge().subject("f", "simulated"), 1)

    def test_a_rank_of_the_stack_outlives_the_join_of_two_ways(self) -> None:
        self.assertEqual(len(self.search(JOINED).subject.mine.values.stacked), 1)

    def test_both_sides_of_two_values_that_are_compared(self) -> None:
        for test in ("a < b", "a > b", "(int)a < (int)b", "a == b"):
            with self.subTest(test=test):
                sides: dict[int, set[str]] = {}
                for _, address, outcome, _ in self.search(f"\treturn {test} ? 11 : 700;\n").subject.wanted:
                    sides.setdefault(address, set()).update({outcome} & {TAKEN, PASSED})
                self.assertEqual([each for each in sides.values() if each and each != {TAKEN, PASSED}], [])
                self.assertIn({TAKEN, PASSED}, sides.values())

    def test_an_equality_without_a_side_that_reads_it_is_not_asked(self) -> None:
        mine = self.search("\treturn a > 5 ? 11 : 700;\n").subject.mine
        readers = by_feeder(mine.whole.feeds)
        goal = next(each for each in mine.whole.goals if each[2] == LEVEL)
        sides = sides_of(goal, mine.instructions, readers)
        self.assertTrue(sides)
        self.assertEqual(list(without_reader({goal}, mine.instructions, readers, ())), [goal])
        self.assertEqual(list(without_reader({goal, *sides}, mine.instructions, readers, ())), [])

    def test_a_null_pointer_is_seen_through_a_move_that_sets_the_flags(self) -> None:
        search = self.search(MOVED)
        case = search.inputs.fresh()
        search.subject.compare(replace(case, registers=(POINTERS[0], *case.registers[1:])))
        self.assertIn(POINTERS[0], search.subject.follow.nulls)

    def test_a_place_of_the_stack_seen_at_two_offsets_moves(self) -> None:
        way, other = (4, 8, -16), (12, 8, -16)
        self.assertEqual(moving({(DEEP, way, 0), (DEEP, other, 0)}), set())
        self.assertEqual(moving({(DEEP, way, 0), (DEEP, way, 4), (DEEP, other, 0)}), {4})

    def test_a_value_held_by_a_case_is_forgotten_by_the_next(self) -> None:
        search = self.search("\treturn (b & 0x140) != 0;\n")
        follow = search.subject.follow
        follow.held[4] = 9
        follow.begin(search.inputs.fresh())
        self.assertEqual(follow.held, {})


if __name__ == "__main__":
    unittest.main()
