from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.needs import bench_only
from tests.test_kept import HEAD, OPEN, QUOTIENT, Kept, equal_to

try:
    from capstone import arm

    from bench.case import ENDLESS, UNDEFINED
    from bench.case import Verdict as Compared
    from bench.comparison import LOST, Comparison
    from bench.flowing import Flowing, Known
    from bench.judge import Judge
    from bench.partly import Glimpses
    from bench.search import FURTHER, Budget, Search
    from bench.spans import Place, one
    from tests.test_severed import case, outcome
except ModuleNotFoundError:
    Search = None

CUT = "    lsl r0, r0, #16\n    lsr r1, r0, #16\n"
PLAIN = "\treturn (u16)(p->b / 100) == 14;\n"
ANSWERED = "\tp->a = 0;\n\treturn (u16)get() == 14;\n"
ENDS = """    ldrh r0, [r4, #12]
    ldr r1, =65198
    sub r0, r0, r1
    lsl r0, r0, #16
    lsr r0, r0, #16
    ldr r1, =337
    sub r0, r0, r1
    cmp r0, #1
    movls r0, #1
    movhi r0, #0
    pop {r4, pc}
    .ltorg
"""
LOCAL = """    push {r4, lr}
    sub sp, sp, #8
    mov r4, r0
    strh r0, [sp, #4]
    add r0, sp, #4
    bl get
    ldrh r1, [sp, #4]
    add sp, sp, #8
"""


@bench_only
class Asked(Kept):
    def names(self, original: str, text: str = PLAIN) -> list[str]:
        return [name for height in self.subject(original, text).above.values() for name in height.told]

    def flowing(self) -> Flowing:
        code = self.sample.judge().subject("f", "simulated").code
        return Flowing(code.instructions, lambda found: [target for target, _ in found.edges], code.words(), {code.function.address: ()}, Known())

    def test_the_far_end_of_neighbours_is_asked_when_the_near_one_is_out_of_reach(self) -> None:
        self.assertEqual(self.names(OPEN + ENDS), ["above-0"])
        self.assertEqual(self.names(OPEN + ENDS.replace("=65198", "=65197")), [])

    def test_the_index_of_a_table_is_asked_for_a_lost_bit(self) -> None:
        cases = "".join(f"\tcase {rank}:\n\t\treturn {1000 + 3 * rank * rank};\n" for rank in range(40))
        for kind, told in (("u16", True), ("u32", False)):
            with self.subTest(kind=kind):
                subject = self.subject(OPEN + QUOTIENT + CUT + equal_to(14), f"\tswitch (({kind})(p->b / 100)) {{\n{cases}\t}}\n\treturn 0;\n")
                tables = subject.mine.values.tables.keys() | subject.mine.values.jumps.keys()
                self.assertTrue(tables)
                self.assertEqual(any(subject.mine.above[each].told for each in tables & subject.mine.above.keys()), told)

    def test_a_call_that_receives_the_place_of_a_local_may_change_it(self) -> None:
        self.subject(LOCAL + equal_to(14), ANSWERED)
        found = [reach.cut.source for height in self.sample.judge().subject("f", "simulated").above.values() for reach in height.reaches]
        self.assertEqual([isinstance(each, Place) for each in found], [True])

    def test_a_result_is_as_wide_as_its_prototype(self) -> None:
        for kind, told in (("u32", ["above-0"]), ("u16", []), ("u8", [])):
            with self.subTest(kind=kind):
                self.subject(OPEN + "    bl get\n" + CUT + equal_to(14), ANSWERED)
                self.sample.ours(HEAD.replace("u32 get", f"{kind} get") + f"int f(struct s *p)\n{{\n{ANSWERED}}}\n")
                above = self.sample.judge().subject("f", "simulated").above
                self.assertEqual([name for height in above.values() for name in height.told], told)

    def test_a_product_is_as_wide_as_its_factors(self) -> None:
        for load, told in (("ldrh", ["above-0"]), ("ldrb", [])):
            with self.subTest(load=load):
                product = f"    {load} r0, [r4, #12]\n    {load} r2, [r4, #14]\n    mul r0, r2, r0\n"
                self.assertEqual(self.names(OPEN + product + CUT + equal_to(14)), told)

    def test_two_known_values_leave_no_bit_to_lose(self) -> None:
        for name, value in (("and", 1), ("bic", 0x700)):
            with self.subTest(name=name):
                self.subject(f"{OPEN}    ldr r1, =0x701\n    {name} r1, r1, #255\n{equal_to(value)}", PLAIN)
                states = self.flowing().states
                self.assertIn(one(value), [state.get(arm.ARM_REG_R1) for state in states.values()])

    def test_a_domain_bounds_the_field_that_it_names(self) -> None:
        text = OPEN + "    ldr r3, =variable\n    ldrh r0, [r3]\n    lsl r0, r0, #2\n" + CUT + equal_to(16)
        for most, told in ((63, []), (127, ["above-0"])):
            with self.subTest(most=most):
                self.sample.write("rom/eur/domains.txt", f"* variable 2 1 1 1 {most} : read against the instructions\n")
                self.assertEqual(self.names(text), told)


@bench_only
class Kinds(unittest.TestCase):
    def test_a_long_case_that_loses_a_saved_register_is_discarded(self) -> None:
        lost, calls = outcome(), []
        lost.is_saved = False
        subject = SimpleNamespace(
            endless_left=1, alike_left=1, early=None, reached=lambda: None, play=lambda *_: lost, layout=None,
            play_ours=lambda *_: calls.append(1) or outcome(),
        )
        found = Comparison(subject)._endless(case(), outcome(fault=ENDLESS), [])
        self.assertIsInstance(found, Compared)
        self.assertEqual((found.discarded, found.difference, calls), (LOST, None, []))

    def test_a_table_that_is_not_read_whole_is_searched_eight_times_further(self) -> None:
        budget = Budget(10, 1.0)
        for valid, is_unread, goes_on in ((10, True, True), (10 * FURTHER - 1, True, True), (10 * FURTHER, True, False), (10, False, False)):
            with self.subTest(valid=valid, is_unread=is_unread):
                search = SimpleNamespace(found=SimpleNamespace(valid=valid), is_lacking=False, is_unread=is_unread)
                self.assertEqual(Search._goes_on(search, budget), goes_on)

    def test_an_outcome_seen_before_an_undefined_value_is_named_once(self) -> None:
        glimpses, report = Glimpses(), SimpleNamespace(undefined=[], endless=[])
        for kind, seen in ((UNDEFINED, {"first", "both"}), (ENDLESS, {"both", "last"})):
            glimpses.add(kind, seen, set())
        subject = SimpleNamespace(confirmed=SimpleNamespace(seen=set(), blocks=set()), goals=None, wanted=None)
        with patch("bench.judge.seen_only_there", side_effect=lambda _goals, _wanted, seen: sorted(seen)), patch("bench.judge._bytes_only_there", return_value=[]):
            Judge._add_glimpses(report, subject, [glimpses])
        self.assertEqual((report.undefined, report.endless), (["both", "first"], ["last"]))


if __name__ == "__main__":
    unittest.main()
