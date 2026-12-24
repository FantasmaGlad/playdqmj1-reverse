from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type clears, %function
clears:
    ldr r1, =variable
    mov r2, #0
    str r2, [r1]
    bx lr
    .ltorg
.type adds, %function
adds:
    ldr r1, =variable
    ldr r2, [r1]
    add r0, r0, r2
    bx lr
    .ltorg
.type raises, %function
raises:
    ldr r1, [r0, #4]
    add r1, r1, #1
    str r1, [r0, #4]
    bx lr
.type marks, %function
marks:
    ldrb r1, [r0]
    orr r1, r1, #1
    strb r1, [r0]
    bx lr
.type puts, %function
puts:
    mov r1, #5
    strb r1, [r0, #2]
    bx lr
.type gets, %function
gets:
    ldrb r0, [r0, #2]
    bx lr
.type reads, %function
reads:
    ldr r1, =variable
    ldrb r1, [r1]
    add r0, r0, r1
    bx lr
    .ltorg
.type above, %function
above:
    push {{r4, lr}}
    ldr r1, [sp, #12]
    eor r1, r1, #5
    str r1, [sp, #12]
    add r0, sp, #8
    bl use
    pop {{r4, pc}}
.type passes, %function
passes:
    push {{r4, lr}}
    bl use
    pop {{r4, pc}}
.type tested, %function
tested:
    and r0, r0, #3
    cmp r0, #3
    moveq r0, #9
    cmp r0, #8
    movls r0, #1
    bx lr
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    **{name: {"arguments": ["r0"]} for name in ("use", "adds", "raises", "marks", "puts", "gets", "reads", "passes", "tested")},
    "clears": {}, "above": {"arguments": ["r0", "r1", "r2", "r3"], "stack_arguments": [0, 1]},
}
SHAPES = {
    "a word cleared in excess": (
        "clears", "extern int variable[8];\nvoid clears(void);\nvoid clears(void)\n{\n\tvariable[0] = 0;\n%s}\n", "", "\tvariable[1] = 0;\n"),
    "a word tested in excess": (
        "adds", "extern int variable[8];\nint adds(int v);\nint adds(int v)\n{\n%s\treturn v + variable[0];\n}\n", "", "\tif (variable[1])\n\t\treturn 0;\n"),
    "a field tested in excess": (
        "raises", "struct s { int a, b, c; };\nvoid raises(struct s *p);\nvoid raises(struct s *p)\n{\n%s\tp->b++;\n}\n", "", "\tif (p->c)\n\t\treturn;\n"),
    "a field cleared in excess": (
        "marks", "struct s { u8 x : 1, y : 7; u8 b; };\nvoid marks(struct s *p);\nvoid marks(struct s *p)\n{\n\tp->x = 1;\n%s}\n", "", "\tp->b = 0;\n"),
    "a store too wide": ("puts", "struct s { u8 a, z; %s b; };\nvoid puts(struct s *p);\nvoid puts(struct s *p)\n{\n\tp->b = 5;\n}\n", "u8", "u16"),
    "a load too wide": ("gets", "struct s { u8 a, z; %s b; };\nint gets(const struct s *p);\nint gets(const struct s *p)\n{\n\treturn p->b;\n}\n", "u8", "u16"),
    "a variable too wide": ("reads", "extern %s variable;\nint reads(int v);\nint reads(int v)\n{\n\treturn v + variable;\n}\n", "u8", "u16"),
}
ABOVE = """struct t { int a, b; };
void use(const %s *at);
void above(int a, int b, int c, int d, struct t t);
void above(int a, int b, int c, int d, struct t t)
{
\t(void)a, (void)b, (void)c, (void)d;
\tt.b ^= 5;
\tuse(&t%s);
\t__asm__ volatile("" :: "m"(t));
}
"""
ADDS = "extern int variable[8];\nint adds(int v);\nint adds(int v)\n{\n%s\treturn v + variable[0];\n}\n"
PASSES = "void use(int a);\nvoid passes(int v);\nvoid passes(int v)\n{\n\tuse(v);\n}\n"
TESTED = "int tested(int v);\nint tested(int v)\n{\n\treturn (v & 3) == 3 ? 9 : 1;\n}\n"


@bench_only
class Excess(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.original()

    def original(self, **changes: dict) -> None:
        flows = {name: dict(flow) | changes.get(name, {}) for name, flow in FLOWS.items()}
        self.sample.original(ORIGINAL, flows, {"variable": VARIABLE})

    def test_what_ours_alone_reads_or_writes_is_mutated(self) -> None:
        for shape, (name, text, right, wrong) in SHAPES.items():
            for given, verdict in ((right, "equal"), (wrong, "DIVERGES")):
                self.sample.ours(text % given)
                for mode in ("simulated", "strict", "real"):
                    with self.subTest(shape=shape, mode=mode, verdict=verdict):
                        self.assertEqual(self.sample.verdict(name, mode), verdict)

    def test_a_structure_received_on_the_stack_needs_its_size(self) -> None:
        self.sample.ours(ABOVE % ("int", ".a"))
        for mode in ("simulated", "strict"):
            report = self.sample.trial("above", mode).report
            self.assertEqual((report.verdict, len(report.reasons)), ("PARTIAL", 1))
            self.assertIn("buffer use 0 <bytes> is needed", report.reasons[0])
        self.sample.ours(ABOVE % ("struct t", ""))
        self.assertEqual(self.sample.verdict("above"), "equal")
        self.sample.ours((ABOVE % ("struct t", "")).replace("^= 5", "^= 6"))
        self.assertEqual(self.sample.verdict("above"), "DIVERGES")

    def test_an_order_of_ours_to_the_processor_is_never_equal(self) -> None:
        for order in ("mcr p15, 0, r0, c7, c10, 4", "msr cpsr_c, #0x1f", "cdp p1, 0, c0, c0, c0"):
            self.sample.ours(ADDS % f'\t__asm__ volatile("{order}");\n')
            for mode in ("simulated", "strict", "real"):
                with self.subTest(order=order, mode=mode):
                    self.assertNotEqual(self.sample.verdict("adds", mode), "equal")
        self.sample.ours(ADDS % '\t__asm__ volatile("mcr p15, 0, r0, c7, c10, 4");\n')
        self.assertIn("to the processor is not compared: 0x026", self.sample.trial("adds").report.reasons[0])
        table = "static const int table[4] = { 0x12345678, 0xee07ff9a, 3, 4 };\n" + ADDS
        self.sample.ours(table % "\tif (v == table[v & 1])\n\t\treturn v + variable[0];\n")
        self.assertEqual(self.sample.verdict("adds"), "equal")

    def test_an_argument_that_a_callee_may_read_is_told(self) -> None:
        for reason, verdict in (("unknown function", "PARTIAL"), ("stack slot", "equal")):
            self.original(use={"uncertain_arguments": [{"argument": "r1", "reason": reason}]})
            self.sample.ours(PASSES)
            for mode in ("simulated", "strict"):
                report = self.sample.trial("passes", mode).report
                self.assertEqual(report.verdict, verdict)
                self.assertEqual(report.reasons, ["use may read r1, which its prototype does not declare"] if verdict == "PARTIAL" else [])

    def test_the_strict_comparison_goes_on_until_every_outcome_is_seen(self) -> None:
        self.sample.ours(TESTED)
        report = self.sample.trial("tested", "strict", 1).report
        self.assertEqual((report.verdict, report.reached), ("equal", report.outcomes))
        self.assertGreater(report.cases, 1)

    def test_an_outcome_that_the_strict_comparison_never_sees_is_told(self) -> None:
        self.sample.write("rom/eur/ranges.txt", "parameter v 0 2 : it seems so\n")
        self.sample.ours(TESTED)
        report = self.sample.trial("tested", "strict", 300).report
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn("never seen: 0x", report.reasons[0])


if __name__ == "__main__":
    unittest.main()
