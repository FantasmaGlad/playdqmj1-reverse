from __future__ import annotations

import unittest
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.case import Call
    from bench.decode import Code
    from bench.difference import same_event
    from bench.pointed import read_by
    from bench.search import Budget, Search
    from tests.sample import BASE, VARIABLE, Sample
except ModuleNotFoundError:
    BASE, VARIABLE, Sample = 0, 0, None

WORDS = 4
TABLE = BASE + 4
ORIGINAL = f"""
.Lbegin:
.type holder, %function
holder:
    bx lr
    HELD
.type skip, %function
skip:
    bx lr
.type rests, %function
rests:
    mov r0, #0
    bx lr
.type use, %function
use:
    bx lr
.type takes, %function
takes:
    ldr r3, =variable
    str r0, [r3, #4]
    bx lr
    .ltorg
.type hands, %function
hands:
    b use
.type run, %function
run:
    push {{r4, lr}}
    mov r4, r0
    and r1, r0, #3
    ldr r2, =table
    ldr r2, [r2, r1, lsl #2]
    mov r0, #77
    blx r2
    add r0, r4, #1
    pop {{r4, pc}}
    .ltorg
.type both, %function
both:
    push {{r4, lr}}
    mov r4, r0
    ldr r1, =variable
    ldrb r1, [r1, #8]
    ldr r2, =table
    ldr r2, [r2, r1, lsl #2]
    mov r0, #77
    blx r2
    ldr r2, =variable
    ldr r2, [r2]
    mov r0, #55
    blx r2
    add r0, r4, #1
    pop {{r4, pc}}
    .ltorg
.type loose, %function
loose:
    push {{r4, lr}}
    mov r4, r0
    ldr r2, =table
    ldr r2, [r2, r0, lsl #2]
    mov r0, #77
    blx r2
    add r0, r4, #1
    pop {{r4, pc}}
    .ltorg
.type answers, %function
answers:
    push {{r4, lr}}
    ldr r2, =table
    ldr r2, [r2, r0, lsl #2]
    mov r0, #77
    blx r2
    pop {{r4, pc}}
    .ltorg
.type late, %function
late:
    push {{r4, lr}}
    mov r4, r0
    bl use
    and r1, r4, #3
    ldr r2, =table
    ldr r2, [r2, r1, lsl #2]
    blx r2
    add r0, r4, #1
    pop {{r4, pc}}
    .ltorg
.type filler, %function
filler:
    bx lr
    .space 1024
.set variable, {VARIABLE:#x}
.set table, {TABLE:#x}
"""


def unsure(*registers: str) -> dict:
    return {"uncertain_arguments": [{"argument": each, "reason": "unknown function"} for each in registers]}


FLOWS = {
    "holder": {"unreached": [{"address": 4, "size": 4 * WORDS}]}, "skip": unsure("r0"), "answers": {"arguments": ["r0"]}, "rests": unsure("r0"), "use": {"arguments": ["r0"]},
    "takes": unsure("r0"), "hands": unsure("r0"), **{name: {"arguments": ["r0"]} for name in ("run", "both", "loose", "late")},
    "filler": {"unreached": [{"address": 4, "size": 1024}]},
}
HEAD = "void use(int v);\nextern u8 mark;\nextern void (*const table[4])(%s);\nextern void (*variable)(int);\nint %s(int v);\nint %s(int v)\n{\n%s\treturn v + 1;\n}\n"
FIRST = "\ttable[mark]();\n"
QUIET, LOUD = ("skip", "rests"), ("skip", "takes")
MODES = ("simulated", "strict", "real")


@bench_only
class Pointed(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def given(self, *held: str, writes: tuple[int, ...] = ()) -> None:
        words = [f".word {BASE:#x} + {name} - .Lbegin" if name else ".word 0" for name in held]
        words += [".word 1"] * (WORDS - len(held))
        flows = {name: dict(flow) for name, flow in FLOWS.items()}
        flows["use"]["writes"] = list(writes)
        self.sample.original(ORIGINAL.replace("HELD", "\n    ".join(words)), flows, {"variable": VARIABLE, "mark": VARIABLE + 8, "table": TABLE})
        parts = dict(self.sample.state.parts)
        memory = bytearray(parts[BASE])
        memory[VARIABLE - BASE : VARIABLE - BASE + 4] = self.sample.functions["skip"].to_bytes(4, "little")
        self.sample.state = replace(self.sample.state, parts=((BASE, bytes(memory)), *self.sample.state.parts[1:]))

    def verdict(self, calls: str, mode: str, name: str = "run", takes: str = "void") -> str:
        self.sample.ours(HEAD % (takes, name, name, calls))
        return self.sample.verdict(name, mode)

    def test_an_argument_that_no_function_of_a_constant_table_reads(self) -> None:
        self.given(*QUIET)
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("\ttable[v & 3]();\n", mode), "equal")
        for wrong in ("", "\ttable[0]();\n", "\ttable[v & 3]();\n\ttable[v & 3]();\n"):
            for mode in MODES[:2]:
                with self.subTest(mode=mode, wrong=wrong):
                    self.assertEqual(self.verdict(wrong, mode), "DIVERGES")

    def test_an_argument_that_one_function_of_the_table_may_read(self) -> None:
        for held in (LOUD, ("skip", "hands"), ("skip", "rests", "", "takes"), ("skip", "rests", "use")):
            self.given(*held)
            for given, verdict in ((77, "equal"), (5, "DIVERGES")):
                for mode in MODES[:2]:
                    with self.subTest(held=held, given=given, mode=mode):
                        self.assertEqual(self.verdict(f"\ttable[v & 3]({given});\n", mode, takes="int"), verdict)

    def test_a_pointer_is_never_aimed_at_the_function_that_calls_it(self) -> None:
        self.given(*QUIET)
        self.sample.ours(HEAD % ("void", "both", "both", FIRST + "\tvariable(55);\n"))
        found = Search(self.sample.judge().subject("both", "simulated"), 1).run(Budget(300, 60.0))
        self.assertEqual((found.differences, found.counts["discarded: too many writes"]), ([], 0))

    def test_each_rank_under_a_mask_is_known(self) -> None:
        self.given("skip", "rests", "rests", "rests")
        self.assertEqual(self.judged("\ttable[v & 3]();\n", MODES[0], "run"), "equal")

    def test_only_a_call_known_in_part_may_be_given_more(self) -> None:
        for is_whole in (True, False):
            one, two = (Call(BASE, BASE, given, {}, is_whole=is_whole) for given in ((1,), (1, 2)))
            with self.subTest(is_whole=is_whole):
                self.assertEqual((same_event(one, two), same_event(two, one)), (not is_whole, False))

    def test_a_rank_without_a_bound_leaves_the_functions_unknown(self) -> None:
        self.given(*QUIET)
        for mode in MODES[:2]:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("\ttable[v]();\n", mode, "loose"), "DIVERGES")
                self.assertEqual(self.verdict("\ttable[v](77);\n", mode, "loose", "int"), "equal")

    def test_a_register_that_a_condition_may_write_is_still_read(self) -> None:
        text = ".type may, %function\nmay:\n    cmp r1, #0\n    movne r0, #1\n    add r0, r0, r0, lsl r2\n    bx lr\n"
        self.sample.original(text, {})
        function = self.sample.bench().game.function(("arm9", BASE))
        code = Code(function, self.sample.state.parts[0][1][: function.size])
        self.assertEqual(read_by(code), {0, 1, 2})

    def test_a_function_that_only_returns_reads_nothing(self) -> None:
        self.given("skip", "skip", "skip", "skip")
        for mode in MODES[:2]:
            for calls, verdict in (("\ttable[v]();\n", "equal"), ("", "DIVERGES"), ("\ttable[v]();\n\ttable[v]();\n", "DIVERGES")):
                with self.subTest(mode=mode, calls=calls):
                    self.assertEqual(self.judged(calls, mode, "loose"), verdict)
            for given, verdict in ((77, None), (5, "DIVERGES")):
                with self.subTest(mode=mode, given=given):
                    self.sample.ours(HEAD.replace("\treturn v + 1;\n", "") % ("int", "answers", "answers", f"\treturn ((int (*)(int))(void *)table[v])({given});\n"))
                    self.assertEqual(self.first_difference("answers", mode) is None, verdict is None)

    def test_a_jump_alone_hands_its_registers_on(self) -> None:
        self.given("hands", "hands", "hands", "hands")
        self.assertEqual(self.judged("\ttable[v]();\n", MODES[0], "loose"), "DIVERGES")

    def judged(self, calls: str, mode: str, name: str) -> str:
        self.sample.ours(HEAD % ("void", name, name, calls))
        return "equal" if self.first_difference(name, mode) is None else "DIVERGES"

    def first_difference(self, name: str, mode: str) -> str | None:
        subject = self.sample.judge().subject(name, mode)
        case = Search(subject, 1).inputs.fresh()
        found = [subject.compare(replace(case, registers=(rank, 0, 0, 0))) for rank in range(WORDS)]
        self.assertEqual([each.discarded for each in found], [None] * WORDS)
        return next((each.difference for each in found if each.difference), None)

    def test_a_constant_table_read_after_a_call_never_changes(self) -> None:
        self.given(*QUIET)
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("\tuse(v);\n\ttable[v & 3]();\n", mode, "late"), "equal")

    def test_a_table_that_the_game_writes_has_no_known_function(self) -> None:
        for place in (TABLE, TABLE + 4):
            self.given(*QUIET, writes=(place,))
            for mode in MODES[:2]:
                with self.subTest(place=place, mode=mode):
                    self.assertEqual(self.verdict("\ttable[v & 3]();\n", mode), "DIVERGES")
                    self.assertEqual(self.verdict("\ttable[v & 3](77);\n", mode, takes="int"), "equal")

    def test_a_call_of_the_same_function_by_a_pointer_of_the_memory(self) -> None:
        self.given(*QUIET)
        for given, verdict in ((55, "equal"), (5, "DIVERGES")):
            for mode in MODES[:2]:
                with self.subTest(given=given, mode=mode):
                    self.assertEqual(self.verdict(f"{FIRST}\tvariable({given});\n", mode, "both"), verdict)


if __name__ == "__main__":
    unittest.main()
