from __future__ import annotations

import random
import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.case import ANSWERS, with_answer
    from bench.inputs import Inputs
    from bench.search import Search, again
    from bench.storm import Strict
    from bench.subject import Subject
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

PLACES = 16
ORIGINAL = f"""
.type asks, %function
asks:
    bx lr
.type polls, %function
polls:
    push {{r4, lr}}
    mov r4, #0
1:  mov r0, r4
    bl asks
    cmp r0, #0
    bne 2f
    add r4, r4, #1
    cmp r4, #20
    blt 1b
    mov r0, #0
    pop {{r4, pc}}
2:  cmp r4, #14
    moveq r0, #5
    movne r0, #1
    pop {{r4, pc}}
.type places, %function
places:
    push {{r4, lr}}
{"".join(f"    mov r0, #{rank}{chr(10)}    bl asks{chr(10)}    cmp r0, #0{chr(10)}    movne r0, #{rank + 1}{chr(10)}    popne {{r4, pc}}{chr(10)}" for rank in range(PLACES))}    mov r0, #0
    pop {{r4, pc}}
.type waits, %function
waits:
    push {{r4, r5, r6, lr}}
    ldr r5, =variable
    mov r4, #0
1:  mov r0, r4
    bl asks
    ldr r1, [r5]
    cmp r1, #0
    beq 2f
    add r4, r4, #1
    cmp r4, #40
    blt 1b
2:  mov r0, r4
    pop {{r4, r5, r6, pc}}
    .ltorg
.type once, %function
once:
    push {{r4, lr}}
    bl asks
    add r0, r0, #3
    pop {{r4, pc}}
.set variable, {VARIABLE:#x}
"""
ONE = {"arguments": ["r0"]}
FLOWS = {"asks": ONE, "polls": {}, "places": {}, "once": ONE, "waits": {}}
POLLS = "int asks(int v);\nint polls(void);\nint polls(void)\n{\n\tfor (int i = 0; i < 20; i++)\n\t\tif (asks(i))\n\t\t\treturn %s;\n\treturn 0;\n}\n"
PLACED = "int asks(int v);\nint places(void);\nint places(void)\n{\n" + "".join(
    f"\tif (asks({rank}))\n\t\treturn {rank + 1};\n" for rank in range(PLACES)
) + "\treturn 0;\n}\n"
WAITS = "extern int variable[8];\nint asks(int v);\nint waits(void);\nint waits(void)\n{\n\tint i;\n\n\tfor (i = 0; i < 40; i++) {\n\t\tasks(i);\n\t\tif (!variable[0])\n\t\t\tbreak;\n\t}\n\treturn i;\n}\n"
ONCE = "int asks(int v);\nint once(int v);\nint once(int v)\n{\n\treturn asks(v) + 3;\n}\n"


@bench_only
class Answers(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS, {"variable": VARIABLE})

    def verdict(self, name: str, text: str, mode: str = "simulated") -> str:
        self.sample.ours(text)
        return self.sample.verdict(name, mode, 4_000)

    def test_an_outcome_of_the_fifteenth_call_of_a_loop(self) -> None:
        for mode in ("simulated", "strict"):
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("polls", POLLS % "i == 14 ? 5 : 1", mode), "equal")
        self.assertEqual(self.verdict("polls", POLLS % "1"), "DIVERGES")

    def test_an_outcome_of_the_fifteenth_place_of_call(self) -> None:
        self.assertEqual(self.verdict("places", PLACED), "equal")
        self.assertEqual(self.verdict("places", PLACED.replace("return 15;", "return 14;")), "DIVERGES")

    def test_a_late_answer_changes_no_other(self) -> None:
        answers = tuple(range(100, 100 + ANSWERS))
        for rank in (0, ANSWERS - 1, ANSWERS, 30):
            changed = with_answer(answers, rank, 7)
            told = [changed[at % len(changed)] for at in range(max(rank + 1, ANSWERS))]
            self.assertEqual(told, [7 if at == rank else answers[at % ANSWERS] for at in range(len(told))])
        self.assertEqual(len(with_answer(answers, ANSWERS - 1, 7)), ANSWERS)

    def test_a_function_that_asks_once_draws_as_many_answers_as_before(self) -> None:
        self.sample.ours(ONCE)
        search = Search(self.sample.judge().subject("once", "simulated"), 1)
        for _ in range(200):
            search.step()
        self.assertEqual(search.inputs.asked, 0)
        self.assertEqual({len(kept.case.answers) for kept in search.found.pool}, {ANSWERS})

    def test_a_cell_changed_after_a_call_may_make_the_case_longer(self) -> None:
        self.sample.ours(WAITS)
        subject = self.sample.judge().subject("waits", "strict")
        subject.long_cases_left, case = 0, Search(subject, 1).inputs.fresh()
        strict = Strict(subject, [case], 1, again)
        self.assertTrue(strict.run(7_500_000))
        self.assertTrue(strict.trials)
        self.assertEqual((strict.unproved(), strict.found), ([], {}))

    def test_new_processors_keep_the_number_of_calls_of_a_long_case(self) -> None:
        self.sample.ours(WAITS)
        subject = self.sample.judge().subject("waits", "simulated")
        case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 1, 4),), is_long=True)
        for is_broken in (False, True):
            subject.original.is_broken = is_broken
            verdict = subject.compare(case)
            self.assertEqual((verdict.discarded, verdict.difference, verdict.original.result), (None, None, 40))

    def test_the_processors_put_back_after_a_replay_follow_their_setting(self) -> None:
        self.sample.ours(WAITS)
        subject = self.sample.judge().subject("waits", "simulated")
        case = replace(Search(subject, 1).inputs.fresh(), memory=((VARIABLE, 1, 4),), is_long=True)
        self.assertIsNone(again(subject, replace(case, is_long=False)))
        self.assertEqual((subject.compare(case).discarded, subject.original.setting), (None, subject.setting))

    def test_a_long_run_may_be_broken_at_any_call_that_was_reached(self) -> None:
        self.sample.ours(POLLS % "i == 14 ? 5 : 1")
        inputs = Inputs(Subject(self.sample.bench(), "polls", self.sample.state, False), random.Random(1))
        inputs.asked, case, broken = 20, replace(inputs.fresh(), answers=(0,) * ANSWERS), set()
        for _ in range(4_000):
            answers = inputs.mutated(case, [], []).answers
            told = [answers[at % len(answers)] for at in range(inputs.asked)]
            broken |= {next((at for at, value in enumerate(told) if value), None)}
        self.assertEqual(broken, {None, *range(inputs.asked)})


if __name__ == "__main__":
    unittest.main()
