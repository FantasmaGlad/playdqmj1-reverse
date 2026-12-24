from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.case import Case
    from bench.checks import remarks_on
    from bench.judge import PLANS
    from bench.search import Findings, Kept, Search
    from bench.subject import Subject
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type palette, %function
palette:
    mov r1, #0x05000000
    strh r0, [r1]
    bx lr
.type starts, %function
starts:
    ldr r1, =variable
    ldr r2, =0x040000b0
    str r0, [r1]
    str r1, [r2]
    bx lr
    .ltorg
.type big, %function
big:
    push {{r4, lr}}
    sub sp, sp, #512
    mov r2, #0
1:  add r3, sp, r2, lsl #2
    str r2, [r3]
    add r2, r2, #1
    cmp r2, #128
    bne 1b
    str r0, [sp, #400]
    str r1, [sp, #404]
    mov r0, sp
    bl use
    add sp, sp, #512
    pop {{r4, pc}}
.type gap, %function
gap:
    push {{r4, lr}}
    sub sp, sp, #12
    str r0, [sp]
    str r1, [sp, #8]
    mov r0, sp
    bl use
    add sp, sp, #12
    pop {{r4, pc}}
.type follows, %function
follows:
    push {{r4, lr}}
    ldr r4, =variable
    ldr r0, [r4]
    bl use
    ldr r0, [r4]
    ldr r0, [r0]
    pop {{r4, pc}}
    .ltorg
.type flagged, %function
flagged:
    ldr r1, =0x027e3ff8
    str r0, [r1]
    bx lr
    .ltorg
.type masks, %function
masks:
    msr cpsr_c, r0
    bx lr
.type halves, %function
halves:
    ldr r1, =0x04000060
    strh r0, [r1]
    bx lr
    .ltorg
.type clears, %function
clears:
    ldr r1, =variable
    mov r2, #0
    str r2, [r1]
    bx lr
    .ltorg
.type both, %function
both:
    push {{r4, lr}}
    ldr r4, =variable
    bl use
    ldr r0, [r4]
    bl use
    ldr r0, [r4]
    pop {{r4, pc}}
    .ltorg
.type through, %function
through:
    push {{r4, lr}}
    ldr r2, =variable
    ldr r2, [r2, #8]
    blx r2
    pop {{r4, pc}}
    .ltorg
.type two_words, %function
two_words:
    ldr r2, =variable
    mov r1, #0
    stm r2, {{r0, r1}}
    bx lr
    .ltorg
.type indexed, %function
indexed:
    ldr r2, =variable
    ldrb r1, [r2]
    add r3, r2, r1
    ldrb r3, [r3, #16]
    cmp r3, #0x7d
    movne r0, #0
    bxne lr
    add r2, r2, r1, asr #2
    ldrb r2, [r2, #8]
    cmp r0, #0
    cmpeq r2, #2
    moveq r0, #1
    movne r0, #2
    bx lr
    .ltorg
.type sees, %function
sees:
    push {{r4, lr}}
    ldr r4, =variable
    bl marks
    ldrb r0, [r4]
    pop {{r4, pc}}
    .ltorg
.type marks, %function
marks:
    ldr r1, =variable
    strb r0, [r1]
    bx lr
    .ltorg
.type two, %function
two:
    mov r2, #1
    str r2, [r0]
    mov r2, #2
    str r2, [r1]
    bx lr
.type apart, %function
apart:
    push {{r4, lr}}
    sub sp, sp, #8
    mov r0, sp
    add r1, sp, #4
    bl two
    ldm sp, {{r0, r1}}
    sub r0, r0, r1
    add sp, sp, #8
    pop {{r4, pc}}
.type first, %function
first:
    push {{r4, lr}}
    sub sp, sp, #256
    mov r0, sp
    bl use
    ldr r0, [sp, #4]
    add sp, sp, #256
    pop {{r4, pc}}
.type distant, %function
distant:
    ldr r1, =0x04000290
    ldr r0, [r1]
    ldr r2, [r1, #16]
    bx lr
    .ltorg
.type nested, %function
nested:
    str lr, [sp, #-4]!
    sub sp, sp, #12
    strd r0, [sp]
    ldr r2, =variable
    str sp, [r2]
    bl use
    add sp, sp, #12
    pop {{pc}}
    .ltorg
.type three, %function
three:
    push {{r4, lr}}
    sub sp, sp, #12
    stm sp, {{r0, r1, r2}}
    mov r0, sp
    bl use
    add sp, sp, #12
    pop {{r4, pc}}
.type spread, %function
spread:
    push {{r4, lr}}
    sub sp, sp, #12
    str r0, [sp]
    str r1, [sp, #4]
    str r2, [sp, #8]
    mov r0, sp
    bl use
    add sp, sp, #12
    pop {{r4, pc}}
.type gives9, %function
gives9:
    ldr r1, =variable
    ldr r0, [r1]
    and r0, r0, #15
    bx lr
    .ltorg
.type often, %function
often:
    push {{r4, r5, r6, lr}}
    mov r5, r0
    mov r4, #0
    b 2f
1:  mov r0, r4
    bl use
    add r4, r4, #1
2:  cmp r4, r5
    blt 1b
    pop {{r4, r5, r6, pc}}
.type hook, %function
hook:
    push {{r4, lr}}
    ldr r2, =variable
    ldr r2, [r2, #8]
    blx r2
    pop {{r4, pc}}
    .ltorg
.type one, %function
one:
    bx lr
.thumb
.type compact, %function
compact:
    adds r0, #3
    bx lr
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    **{name: {"arguments": ["r0"]} for name in ("use", "palette", "starts", "flagged", "masks", "halves", "through", "two_words")},
    **{name: {"arguments": ["r0", "r1"]} for name in ("big", "gap")},
    **{name: {"arguments": ["r0", "r1"]} for name in ("two", "nested", "hook")}, "three": {"arguments": ["r0", "r1", "r2"]}, "spread": {"arguments": ["r0", "r1", "r2"]},
    **{name: {} for name in ("apart", "first", "distant", "gives9")}, "often": {"arguments": ["r0"]},
    "one": {"arguments": ["r0"], "uncertain_arguments": [{"argument": "r1", "reason": "unknown function"}]},
    "follows": {}, "clears": {}, "both": {"arguments": ["r0"]}, "indexed": {"arguments": ["r0"]}, "sees": {"arguments": ["r0"]},
    "marks": {"arguments": ["r0"], "writes": [VARIABLE], "result": ["r0"]}, "compact": {"arguments": ["r0"], "mode": "thumb"},
}
MEMORY = "extern int variable[8];\nvoid use(int v);\n"
BIG = "void big(int x, int y);\nvoid big(int x, int y)\n{\n\tint v[128];\n\n\tfor (int i = 0; i < 128; i++)\n\t\tv[i] = i;\n\tv[100] = %s;\n\tv[101] = %s;\n\tuse(v);\n}\n"
GAP = "void use(const int *at);\nvoid gap(int x, int y);\nvoid gap(int x, int y)\n{\n\tint v[3];\n\n\tv[0] = x;\n\tv[2] = %s;\n\tuse(v);\n}\n"
INDEXED = """extern u8 variable[32];
int indexed(int v);
int indexed(int v)
{
\tif (variable[16 + variable[0]] != 0x7d)
\t\treturn 0;
\treturn !v && variable[8 + (variable[0] >> %d)] == 2 ? 1 : 2;
}
"""


@bench_only
class Doubts(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})

    def verdict(self, name: str, text: str, mode: str = "simulated", cases: int = 1500) -> str:
        self.sample.ours(text)
        return self.sample.verdict(name, mode, cases)

    def body(self, name: str, lines: str, result: str = "void", arguments: str = "int v") -> str:
        head = f"{result} {name}({arguments})"
        return f"{MEMORY}{head};\n{head}\n{{\n{lines}}}\n"

    def subject(self, name: str, text: str, mode: str = "simulated") -> tuple[Subject, Case]:
        self.sample.ours(text)
        subject = self.sample.judge().subject(name, mode)
        return subject, Search(subject, 1).inputs.fresh()

    def test_a_large_object_of_the_stack_is_compared_whole(self) -> None:
        for size, structure in (("buffer use 0 512 : one hundred and twenty eight words\n", False), ("", True)):
            text = "void use(const int *at);\n" + BIG
            if structure:
                text = "struct b { int v[128]; };\nvoid use(const struct b *at);\n" + BIG.replace("int v[128]", "struct b b").replace("\tv[", "\tb.v[")
                text = text.replace("use(v)", "use(&b)")
            self.sample.write("rom/eur/ranges.txt", size)
            with self.subTest(structure=structure):
                self.assertEqual(self.verdict("big", text % ("x", "y"), cases=200), "equal")
                self.assertEqual(self.verdict("big", text % ("y", "x"), cases=200), "DIVERGES")

    def test_an_array_with_a_hole_needs_its_size(self) -> None:
        self.sample.ours(GAP % "y ^ 5")
        report = self.sample.trial("gap").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("buffer use 0 <bytes> is needed", report.reasons[0])
        self.sample.write("rom/eur/ranges.txt", "buffer use 0 12 : three words\n")
        self.assertEqual(self.verdict("gap", GAP % "y ^ 5"), "DIVERGES")
        self.assertEqual(self.verdict("gap", GAP % "y"), "equal")

    def test_the_memory_of_the_display_is_written_in_the_same_order_and_size(self) -> None:
        text = self.body("palette", "\tvolatile %s *at = (volatile %s *)0x05000000;\n\n%s")
        self.assertEqual(self.verdict("palette", text % ("u16", "u16", "\t*at = v;\n")), "equal")
        bytewise = text % ("u8", "u8", "\tat[1] = v >> 8;\n\tat[0] = v;\n")
        for mode in ("simulated", "real"):
            self.assertEqual(self.verdict("palette", bytewise, mode), "DIVERGES")

    def test_a_transfer_starts_after_its_source_is_written(self) -> None:
        store, start = "\tvariable[0] = v;\n", "\t*(volatile u32 *)0x040000b0 = (u32)variable;\n"
        barrier = '\t__asm__ volatile("" ::: "memory");\n'
        self.assertEqual(self.verdict("starts", self.body("starts", store + barrier + start)), "equal")
        self.assertEqual(self.verdict("starts", self.body("starts", start + barrier + store)), "DIVERGES")

    def test_a_pointer_read_again_after_a_call(self) -> None:
        text = "extern int *variable;\nvoid use(int *v);\nint follows(void);\nint follows(void)\n{\n%s}\n"
        kept = text % "\tint *kept = variable;\n\n\tuse(kept);\n\treturn *kept;\n"
        self.assertEqual(self.verdict("follows", kept, "strict"), "DIVERGES")
        self.assertEqual(self.verdict("follows", text % "\tuse(variable);\n\treturn *variable;\n", "strict"), "equal")

    def test_a_cell_that_no_valid_case_changes_is_not_proved(self) -> None:
        self.sample.ours(self.body("both", "\tuse(v);\n\tuse(variable[0]);\n\treturn variable[0];\n", "int"))
        with patch("bench.storm.Strict._value", side_effect=lambda _turn, held, _size: held):
            report = self.sample.trial("both", "strict").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(report.reasons[0], r"no valid case changes after a call: variable\S*@0x")

    def test_every_call_is_followed_by_the_strict_comparison(self) -> None:
        body = "\tint kept;\n\n\tuse(v);\n\tkept = variable[0];\n\tuse(kept);\n\treturn kept;\n"
        self.assertEqual(self.verdict("both", self.body("both", body, "int"), "strict"), "DIVERGES")

    def test_the_end_of_the_fast_memory_is_not_the_stack(self) -> None:
        self.assertEqual(self.verdict("flagged", self.body("flagged", "\t*(int *)0x027e3ff8 = v;\n")), "equal")
        self.assertEqual(self.verdict("flagged", self.body("flagged", "\t(void)v;\n")), "DIVERGES")

    def test_an_order_to_the_processor_is_never_equal(self) -> None:
        self.sample.ours(self.body("masks", "\t(void)v;\n"))
        report = self.sample.trial("masks").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("is not compared", report.reasons[0])

    def test_the_size_of_a_hardware_access(self) -> None:
        text = self.body("halves", "\t*(volatile %s *)0x04000060 = v;\n")
        self.assertEqual(self.verdict("halves", text % "u16"), "equal")
        subject, case = self.subject("halves", text % "u8")
        self.assertIn("write 0x04000060 2", subject.compare(replace(case, registers=(5, 0, 0, 0))).difference or "")

    def test_a_zero_written_over_a_zero(self) -> None:
        self.assertEqual(self.verdict("clears", self.body("clears", "\tvariable[0] = 0;\n", arguments="void")), "equal")
        self.assertEqual(self.verdict("clears", self.body("clears", "", arguments="void")), "DIVERGES")

    def test_every_word_of_a_multiple_store_changes_memory(self) -> None:
        self.sample.ours(self.body("two_words", "\tvariable[0] = v;\n\tvariable[1] = 0;\n"))
        self.sample.write("rom/eur/domains.txt", f"* {VARIABLE + 4:#010x} 4 1 0 4 0 : it stays at zero\n")
        self.assertEqual(self.sample.verdict("two_words"), "PARTIAL")
        self.sample.write("rom/eur/domains.txt", "")
        self.assertEqual(self.sample.verdict("two_words"), "equal")

    def test_an_index_shared_by_two_tables(self) -> None:
        self.assertEqual(self.verdict("indexed", INDEXED % 2, cases=8000), "equal")
        for shift in (1, 3):
            self.assertEqual(self.verdict("indexed", INDEXED % shift, cases=8000), "DIVERGES")

    def test_a_callee_writes_within_the_bounds_of_a_field(self) -> None:
        text = "extern u8 variable[8];\nint marks(int v);\nint sees(int v);\nint sees(int v)\n{\n\t(void)marks(v);\n\treturn variable[0] & 7;\n}\n"
        self.assertEqual(self.verdict("sees", text), "DIVERGES")
        self.sample.write("rom/eur/domains.txt", f"* {VARIABLE:#010x} 4 1 0 1 7 : its only writer stops at seven\n")
        for mode in ("simulated", "strict"):
            self.assertEqual(self.verdict("sees", text, mode), "equal")

    def test_a_thumb_function(self) -> None:
        self.assertEqual(self.verdict("compact", self.body("compact", "\treturn v + 3;\n", "int")), "equal")
        self.assertEqual(self.verdict("compact", self.body("compact", "\treturn v + 4;\n", "int")), "DIVERGES")

    def test_what_a_pointer_to_a_function_receives(self) -> None:
        text = self.body("through", "\t((void (*)(int))variable[2])(v%s);\n")
        for wrong, same in (("", True), (" + 1", False)):
            subject, case = self.subject("through", text % wrong)
            case = replace(case, memory=((VARIABLE + 8, self.sample.functions["use"], 4),))
            self.assertEqual(subject.compare(case).difference is None, same)

    def test_two_objects_filled_by_one_call_hold_different_values(self) -> None:
        text = "void two(int *a, int *b);\nint apart(void);\nint apart(void)\n{\n\tint a, b;\n\n\ttwo(&a, &b);\n\treturn %s;\n}\n"
        self.sample.write("rom/eur/ranges.txt", "buffer two 0 4 : one word\nbuffer two 1 4 : one word\n")
        self.assertEqual(self.verdict("apart", text % "a - b"), "equal")
        self.assertEqual(self.verdict("apart", text % "b - a"), "DIVERGES")

    def test_what_fills_a_large_object_has_no_period(self) -> None:
        text = "struct t { int v[64]; };\nvoid use(struct t *t);\nint first(void);\nint first(void)\n{\n\tstruct t t;\n\n\tuse(&t);\n\treturn t.v[%d];\n}\n"
        self.assertEqual(self.verdict("first", text % 1), "equal")
        for rank in (9, 17, 33):
            self.assertEqual(self.verdict("first", text % rank), "DIVERGES")

    def test_two_hardware_registers_never_give_the_same_values(self) -> None:
        for far in (4, 16, 32, 256):
            self.sample.original(ORIGINAL.replace("[r1, #16]", f"[r1, #{far}]"), {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
            text = f"int distant(void);\nint distant(void)\n{{\n\tint a = *(volatile int *)0x04000290;\n\tint b = *(volatile int *){0x04000290 + far:#x};\n\n\t(void)a, (void)b;\n\treturn %s;\n}}\n"
            with self.subTest(far=far):
                self.assertEqual(self.verdict("distant", text % "a"), "equal")
                self.assertEqual(self.verdict("distant", text % "b"), "DIVERGES")

    def test_an_address_of_the_stack_kept_in_memory_is_never_equal(self) -> None:
        text = "extern int *variable;\nvoid use(void);\nvoid nested(int x, int y);\nvoid nested(int x, int y)\n{\n\tint v[2];\n\n\tv[0] = x;\n"
        text += '\tv[1] = y ^ 6;\n\t__asm__ volatile("" :: "r"(v) : "memory");\n\tvariable = v;\n\tuse();\n}\n'
        self.sample.ours(text)
        for mode in ("simulated", "real"):
            report = self.sample.trial("nested", mode).report
            self.assertEqual(report.verdict, "PARTIAL")
            self.assertIn("an address of the stack goes to memory", report.reasons[0])

    def test_a_size_shorter_than_one_store_is_refused(self) -> None:
        text = "void use(const int *at);\nvoid three(int x, int y, int z);\nvoid three(int x, int y, int z)\n{\n\tint v[3] = { x, y, z ^ 1 };\n\n\tuse(v);\n}\n"
        self.sample.write("rom/eur/ranges.txt", "buffer use 0 8 : two words\n")
        self.sample.ours(text)
        report = self.sample.trial("three").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("buffer use 0 is too short", report.reasons[0])

    def test_a_size_shorter_than_the_object_is_equal_only_if_the_map_bounds_the_callee(self) -> None:
        text = "void use(const int *at);\nvoid spread(int x, int y, int z);\nvoid spread(int x, int y, int z)\n{\n\tint v[3] = { x, y, z ^ 1 };\n\n\tuse(v);\n}\n"
        self.sample.write("rom/eur/ranges.txt", "buffer use 0 8 : two words\n")
        self.sample.ours(text)
        reaches = {ends: [self.access(at) for at in range(0, ends, 4)] for ends in (4, 8, 12)}
        for accesses, verdict in (([], "equal"), (reaches[8], "equal"), (reaches[12], "PARTIAL"), ([self.access(0, steps=[4])], "PARTIAL"),
                                  ([self.access(0, base={"kind": "unknown"})], "PARTIAL")):
            flows = {name: dict(flow) for name, flow in FLOWS.items()}
            flows["use"]["accesses"] = accesses
            self.sample.original(ORIGINAL, flows, {"variable": VARIABLE})
            with self.subTest(accesses=accesses):
                report = self.sample.trial("spread").report
                self.assertEqual(report.verdict, verdict)
                if verdict == "PARTIAL":
                    self.assertIn("buffer use 0 may be too short", report.reasons[0])
                refusals = [str(each) for each in remarks_on(self.sample.bench(), ["spread"]) if each.is_refusal]
                told = ["BUFFER use: 8 bytes given to the parameter 0, the original reaches 12"] if accesses == reaches[12] else []
                self.assertEqual(refusals, told)
        self.sample.original(ORIGINAL.replace("use:\n    bx lr", "use:\n    push {r4, lr}\n    bl one\n    pop {r4, pc}"), {
            name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        self.assertEqual(self.sample.verdict("spread"), "PARTIAL")

    @staticmethod
    def access(offset: int, **changes: object) -> dict[str, object]:
        row = {"base": {"kind": "argument", "argument": "r0"}, "steps": [], "offset": f"{offset:#x}", "width": 4, "write": False}
        return row | changes

    def test_a_bound_that_the_function_itself_breaks_is_refused(self) -> None:
        text = "extern int variable;\nint gives9(void);\nint gives9(void)\n{\n\treturn variable & 15;\n}\n"
        for high, verdict in ((5, "PARTIAL"), (15, "equal")):
            self.sample.write("rom/eur/ranges.txt", f"result gives9 0 {high} : it seems so\n")
            self.assertEqual(self.verdict("gives9", text), verdict)

    def test_a_bound_that_a_call_breaks_is_refused(self) -> None:
        text = "extern int variable;\nint compact(int small);\nint compact(int small)\n{\n\treturn small + 3;\n}\n"
        text += self.body("often", "\tfor (int i = 0; i < v; i++)\n\t\t(void)compact(i);\n").replace("extern int variable[8];\nvoid use(int v);\n", "")
        self.sample.original(ORIGINAL.replace("bl use\n    add r4", "blx compact\n    add r4"), {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        self.sample.ours(text)
        self.sample.write("rom/eur/ranges.txt", "parameter small 0 7 : it seems so\nparameter v 0 20 : the callers count twenty\n")
        report = self.sample.trial("often", cases=300).report
        self.assertEqual((report.verdict, report.reasons), ("PARTIAL", ["parameter small 0 7 is false: compact receives another value"]))

    def test_a_loop_of_calls_is_followed_to_the_end(self) -> None:
        text = "void use(int v);\nvoid often(int n);\nvoid often(int n)\n{\n\tfor (int i = 0; i < n%s; i++)\n\t\tuse(i);\n}\n"
        for last in (61, 65, 900):
            self.assertEqual(self.verdict("often", text % f" && i < {last}", cases=300), "DIVERGES")
        self.sample.ours(text % "")
        report = self.sample.trial("often", cases=300).report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("make more than 1024 calls", " ".join(report.reasons))
        self.sample.write("rom/eur/ranges.txt", "parameter n 0 1000 : the callers count a thousand at most\n")
        self.assertEqual(self.sample.verdict("often", cases=300), "equal")

    def test_a_bound_that_the_state_breaks_is_refused(self) -> None:
        text = "extern u8 variable[8];\nint level(int v);\nint sees(int v);\nint marks(int v);\nint sees(int v)\n{\n\t(void)marks(v);\n\treturn variable[0];\n}\n"
        self.sample.ours(text)
        parts = dict(self.sample.state.parts)
        memory = bytearray(parts[0x02000000])
        memory[0x100000] = 9
        self.sample.state = replace(self.sample.state, parts=((0x02000000, bytes(memory)), *self.sample.state.parts[1:]))
        for top, verdict in ((7, "PARTIAL"), (9, "equal")):
            self.sample.write("rom/eur/domains.txt", f"* {VARIABLE:#010x} 4 1 0 1 {top} : its only writer stops there\n")
            self.assertEqual(self.sample.verdict("sees"), verdict)

    def test_a_bound_follows_its_pointer(self) -> None:
        text = "extern int *variable;\nvoid use(int *v);\nint follows(void);\nint follows(void)\n{\n\tuse(variable);\n\treturn *variable & 7;\n}\n"
        self.assertEqual(self.verdict("follows", text), "DIVERGES")
        lines = [f"* @variable 4 1 {at} {size} {top} : a small number\n" for at, size, top in ((0, 1, 7), (1, 3, 0))]
        self.sample.write("rom/eur/domains.txt", "".join(lines))
        self.assertEqual(self.sample.verdict("follows"), "equal")

    def test_an_argument_that_a_pointed_function_may_read(self) -> None:
        text = "extern void (*variable[4])(int, int);\nvoid hook(int a, int b);\nvoid hook(int a, int b)\n{\n\tvariable[2](a, b ^ %d);\n}\n"
        for bit, same in ((0, True), (1, False)):
            subject, case = self.subject("hook", text % bit)
            case = replace(case, memory=((VARIABLE + 8, self.sample.functions["one"], 4),))
            self.assertEqual(subject.compare(case).difference is None, same)

    def test_a_lost_register_is_seen(self) -> None:
        subject, case = self.subject("palette", self.body("palette", '\t*(volatile u16 *)0x05000000 = v;\n\t__asm__ volatile("mov r7, #1");\n'))
        self.assertIn("a saved register", subject.compare(case).difference or "")

    def test_a_register_that_a_call_destroys(self) -> None:
        lines = '\t__asm__ volatile("push {lr}; mov r1, r0; bl use; mov r0, r1; pop {pc}" ::: "r0", "r1", "lr");\n\treturn v;\n'
        subject, case = self.subject("both", self.body("both", lines, "int"))
        outcome = subject.ours.run(subject.placed.start, False, replace(case, registers=(5, 0, 0, 0)))
        self.assertEqual(outcome.result, 0xBAD10001)

    def test_a_fault_of_ours_counts_where_a_pointer_leads_nowhere(self) -> None:
        text = "extern int *variable;\nint follows(void);\nint follows(void)\n{\n\tif (*variable)\n\t\tfor (;;)\n\t\t\t;\n\treturn 0;\n}\n"
        subject, case = self.subject("follows", text, "real")
        verdict = subject.compare(replace(case, memory=((VARIABLE, 0x0A000000, 4),)))
        self.assertTrue(verdict.original.is_wild)
        self.assertEqual(verdict.difference, "ours: endless")

    def test_the_cells_that_a_case_reaches_first_are_mutated_as_often_as_all_the_others(self) -> None:
        subject, case = self.subject("clears", self.body("clears", "\tvariable[0] = 0;\n", arguments="void"))
        inputs, given = Search(subject, 1).inputs, []
        known, fresh = [(VARIABLE + 4 * rank, 4) for rank in range(100)], [(VARIABLE + 0x1000, 4)]
        with patch.object(inputs, "_mutated_once", side_effect=lambda case, cells: given.append(cells) or case):
            for _ in range(200):
                inputs.mutated(case, known, fresh)
        self.assertGreater(given.count(fresh), len(given) // 3)
        self.assertGreater(given.count(known), len(given) // 3)

    def test_a_case_gives_its_memory_back(self) -> None:
        subject, case = self.subject("clears", self.body("clears", "\tvariable[0] = 0;\n", arguments="void"))
        first = subject.play(replace(case, memory=((VARIABLE, 9, 4),))).memory
        subject.play(replace(case, memory=((VARIABLE + 4, 7, 4), (0x0A000000, 1, 4))))
        subject.play(case)
        self.assertEqual(first, {VARIABLE: 0})
        self.assertEqual(subject.original.read(VARIABLE + 4, 4), bytes(4))


@bench_only
class Judgements(unittest.TestCase):
    RIGHT = "extern int variable[8];\nvoid clears(void);\nvoid clears(void)\n{\n\tvariable[0] = 0;\n}\n"

    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})
        self.sample.ours(self.RIGHT)

    def test_a_search_stopped_by_the_clock_is_short(self) -> None:
        with patch("bench.judge.Search.run", side_effect=lambda _budget: Findings(valid=1500, is_cut_short=True)):
            self.assertEqual(self.sample.verdict("clears"), "SHORT")

    def test_what_does_not_repeat_is_not_equal(self) -> None:
        run = Search.run

        def shaken(search: Search, budget: object) -> Findings:
            found = run(search, budget)
            found.counts["unstable"] += 1
            return found

        with patch("bench.judge.Search.run", shaken):
            report = self.sample.trial("clears").report
        self.assertEqual((report.verdict, report.reasons), ("PARTIAL", ["4 cases do not repeat on new processors"]))

    def test_the_last_replay_is_on_new_processors_and_its_differences_count(self) -> None:
        self.sample.ours(self.RIGHT.replace("variable[0] = 0", "variable[0] = 1"))
        subject = self.sample.judge().subject("clears", "simulated")
        search = Search(subject, 1)
        search.found.pool = [Kept(search.inputs.fresh(), [])]
        held, compare, used = subject.original, subject.compare, []

        def followed(case: Case) -> object:
            used.append(subject.original)
            return compare(case)

        with patch.object(subject, "compare", followed):
            search.confirm()
        self.assertEqual(len(search.found.differences), 1)
        self.assertTrue(used)
        self.assertNotIn(held, used)

    def test_coverage_comes_from_the_last_replay_alone(self) -> None:
        with patch("bench.search.Search.confirm", return_value=None):
            report = self.sample.trial("clears").report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertRegex(" ".join(report.reasons), "never executed")

    def test_the_plans_that_make_a_proof(self) -> None:
        self.assertGreaterEqual(min(plan.least for plan in PLANS.values()), 500)


if __name__ == "__main__":
    unittest.main()
