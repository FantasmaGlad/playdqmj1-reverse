from __future__ import annotations

import unittest
from dataclasses import replace
from typing import Any
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.errors import Unreadable
    from bench.formats import TEXT, words_of
    from bench.judge import Report
    from bench.keys import key_of
    from bench.types import WORD_KIND
    from tests.sample import BASE, VARIABLE, Sample
except ModuleNotFoundError:
    BASE, VARIABLE, Sample = 0, 0, None

MODES = ("simulated", "strict", "real")
FIRST, SECOND = BASE + 4, BASE + 24
HELD = """.type held, %function
held:
    bx lr
    .asciz "%{first}"
    .balign 4
    .space 24 - (. - held)
    .asciz "%c%03d.evt%c"
    .balign 4
.type print_text, %function
print_text:
    push {{r0, r1, r2, r3}}
    push {{r4, lr}}
    add r3, sp, #16
    ldr r0, [sp, #8]
    ldr r1, [sp, #12]
1:  ldrb r2, [r1], #1
    cmp r2, #0
    beq 2f
    cmp r2, #37
    bne 1b
    ldr r4, [r3], #4
    str r4, [r0], #4
    b 1b
2:  pop {{r4, lr}}
    add sp, sp, #16
    mov r0, #0
    bx lr
.type f, %function
f:
    push {{r4, lr}}
    sub sp, sp, #8
    mov r4, r0
    {body}
    add r0, r4, #28
    bl print_text
    mov r0, #0
    add sp, sp, #8
    pop {{r4, pc}}
    .ltorg"""
GIVEN = "ldr r0, [r4, #8]\n    str r0, [sp]\n    ldr r3, [r4, #4]\n    ldr r2, [r4]\n    ldr r1, =" + hex(FIRST)
LOOSE, LOOSE_WITH_ONE = "add r1, r4, #12", "ldr r2, [r4]\n    add r1, r4, #12"
TEXT_GIVEN = "ldrb r0, [r4]\n    strb r0, [sp, #4]\n    mov r0, #0\n    strb r0, [sp, #5]\n    add r2, sp, #4\n    ldr r1, =" + hex(FIRST)
UNSET_GIVEN = "ldr r3, [r4, #4]\n    ldr r2, [r4]\n    ldr r1, =" + hex(FIRST)
KEPT = VARIABLE + 0x100
ASKING = f""".type print_text, %function
print_text:
    mov r0, #0
    bx lr
.type f, %function
f:
    push {{r4, lr}}
    ldr r3, [r0, #4]
    ldr r2, [r0]
    ldr r1, =kept
    ldr r0, =variable
    bl print_text
    mov r0, #0
    pop {{r4, pc}}
    .ltorg
.set variable, {VARIABLE:#x}
.set kept, {KEPT:#x}"""
ASKS = "extern int variable[];\nextern const char kept[];\nint print_text(void *to, const void *format, ...);\nint f(int *p);\nint f(int *p)\n{\n\tprint_text(variable, kept, %s);\n\treturn 0;\n}\n"
HEAD = """struct s { int a, b, c; u8 name[16]; int out[8]; };
extern const u8 first[], second[];
int print_text(void *to, const void *format, ...);
int f(struct s *p);
int f(struct s *p)
{
%s	print_text(p->out, %s);
	return 0;
}
"""
FLOWS: dict[str, dict[str, Any]] = {
    "held": {"unreached": [{"address": 4, "size": 36}]},
    "print_text": {"arguments": ["r0", "r1"], "uncertain_arguments": [{"argument": each, "reason": "stack slot"} for each in ("r2", "r3", "stack0")]},
    "f": {"arguments": ["r0"]},
}


class Words(unittest.TestCase):
    def setUp(self) -> None:
        if Sample is None:
            self.skipTest("the bench is not installed")

    def test_each_conversion_asks_for_its_words(self) -> None:
        for text, count in {
            "": 0, "100%%": 0, "%d": 1, "%c%03d.ev%c": 3, "%-*.*d": 3, "%.*s": 2, "%013llu": 2, "%f %hhd": 3, "%p%lx": 2, "%5.1f": 2, "%%%d%%": 1,
        }.items():
            with self.subTest(text):
                self.assertEqual(len(words_of(text.encode())), count)
        self.assertEqual(words_of(b"%s%d"), (TEXT, WORD_KIND))

    def test_a_conversion_that_the_game_does_not_know_is_refused(self) -> None:
        for text in ("%", "%5", "%q", "%5%", "%Lf%Ld", "%.2c", "%hs", "%n", "%510d", "%lls", "%lle"):
            with self.subTest(text), self.assertRaises(Unreadable):
                words_of(text.encode())


@bench_only
class Formats(unittest.TestCase):
    def _report(self, original: str, ours: str, mode: str = "simulated", first: str = "c%03d.ev%c", before: str = "", line: str = "") -> Report:
        sample = Sample(self)
        sample.write("rom/eur/justified.txt", line)
        sample.original(HELD.format(first=first, body=original), FLOWS, {"first": FIRST, "second": SECOND})
        sample.ours(HEAD % (before, ours))
        return sample.trial("f", mode, 600).report

    def _refused(self, original: str, ours: str, modes: tuple[str, ...] = MODES, **more: str) -> None:
        for mode in modes:
            with self.subTest(ours=ours, mode=mode):
                report = self._report(original, ours, mode, **more)
                self.assertEqual(report.verdict, "DIVERGES", report.reasons)

    def _equal(self, original: str, ours: str, **more: str) -> None:
        for mode in MODES:
            with self.subTest(ours=ours, mode=mode):
                report = self._report(original, ours, mode, **more)
                self.assertEqual(report.verdict, "equal", (report.reasons, report.counts))

    def test_the_same_format_and_arguments_are_equal(self) -> None:
        self._equal(GIVEN, "first, p->a, p->b, p->c")

    def test_false_arguments_are_refused(self) -> None:
        for ours in ("first, p->b, p->a, p->c", "first, p->a, p->b", "first, p->a, p->c, p->b", "first, 0, p->a, p->b, p->c"):
            self._refused(GIVEN, ours)

    def test_another_format_is_refused(self) -> None:
        self._refused(GIVEN, "second, p->a, p->b, p->c", ("simulated", "strict"))

    def test_a_format_of_the_memory_is_given_a_conversion(self) -> None:
        self._equal(LOOSE, "p->name")
        self._equal(LOOSE_WITH_ONE, "p->name, p->a")
        self._refused(LOOSE_WITH_ONE, "p->name", ("simulated", "strict"))
        self._refused(LOOSE_WITH_ONE, "p->name, p->b", ("simulated", "strict"))

    def test_a_format_that_no_case_makes_ask_is_named(self) -> None:
        with patch("bench.search.PLANTING", 0.0):
            report = self._report(LOOSE, "p->name")
        self.assertEqual(report.verdict, "PARTIAL", report.reasons)
        self.assertEqual(len(report.reasons), 1, report.reasons)
        self.assertRegex(report.reasons[0], r"^the format of the memory given at 0x0200\w{4} is never seen to ask for a word$")

    def test_the_key_of_a_proof_tells_a_variable_number_of_arguments(self) -> None:
        sample = Sample(self)
        sample.original(HELD.format(first="c", body=LOOSE), FLOWS, {"first": FIRST, "second": SECOND})
        found = []
        for text in (HEAD, HEAD.replace(", ...", "")):
            sample.ours(text % ("", "p->name"))
            bench = sample.bench()
            found.append((bench.program.unit("f").closure("f").fingerprint, key_of(bench, "f")))
        (program, variable), (same, fixed) = found
        self.assertEqual(program, same)
        self.assertNotEqual(variable, fixed)

    def _asking(self, held: bytes, ours: str, mode: str) -> Report:
        sample = Sample(self)
        flows = {"f": {"arguments": ["r0"]}, "print_text": {"arguments": ["r0", "r1"]}}
        sample.original(ASKING, flows, {"variable": VARIABLE, "kept": KEPT})
        (base, content), *others = sample.state.parts
        memory = bytearray(content)
        memory[KEPT - base : KEPT - base + len(held)] = held
        sample.state = replace(sample.state, parts=((base, bytes(memory)), *others))
        sample.ours(ASKS % ours)
        return sample.trial("f", mode, 600).report

    def test_a_format_of_the_memory_that_already_asks(self) -> None:
        for held in (b"%d\0", b"%d-%d\0", b"%s\0", b"ab\0"):
            for mode in MODES:
                with self.subTest(held=held, mode=mode):
                    report = self._asking(held, "p[0], p[1]", mode)
                    self.assertEqual(report.verdict, "equal", (report.reasons, report.counts))
            for wrong in ("p[0]", "p[1], p[0]", "(short)p[0], p[1]", "p[0], &p[1]"):
                for mode in MODES[:2]:
                    with self.subTest(held=held, wrong=wrong, mode=mode):
                        self.assertEqual(self._asking(held, wrong, mode).verdict, "DIVERGES")

    def test_a_word_of_the_stack_that_nobody_wrote_is_undefined(self) -> None:
        for mode in MODES[:2]:
            with self.subTest(mode=mode):
                report = self._report(UNSET_GIVEN, "first, p->a, p->b, p->c", mode)
                self.assertEqual(report.verdict, "SHORT", report.reasons)
                self.assertGreater(report.counts["discarded: undefined"], 0)

    def test_a_word_left_beside_a_format_of_the_memory_takes_a_line(self) -> None:
        left = "ldr r2, [r4, #4]\n    str r2, [r4]\n    add r1, r4, #12"
        before = "\tp->a = p->b;\n"
        self._refused(left, "p->name", ("simulated", "strict"), before=before)
        line = "unset f r2 : the call gives the name alone, and the word was only copied\n"
        self._equal(left, "p->name", before=before, line=line)
        self._refused(left, "p->name", before="\tp->a = p->c;\n", line=line)
        self._refused(GIVEN, "first, p->b, p->b, p->c", ("simulated",), line=line)

    def test_a_text_of_the_stack_is_compared(self) -> None:
        text = "\tu8 text[2] = { %s, 0 };\n\n"
        self._equal(TEXT_GIVEN, "first, text", first="s", before=text % "p->a")
        self._refused(TEXT_GIVEN, "first, text", ("simulated", "strict"), first="s", before=text % "p->b")

    def test_a_format_that_is_not_known_is_named(self) -> None:
        report = self._report(GIVEN, "first, p->a, p->b, p->c", first="c%q")
        self.assertEqual(report.verdict, "SHORT", report.reasons)
        self.assertIn("discarded: a format with the conversion '%q'", report.counts)


if __name__ == "__main__":
    unittest.main()
