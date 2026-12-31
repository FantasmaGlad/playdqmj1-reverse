from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.judge import Report
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

SAVE, RESTORE = "    push {r4, r7, lr}\n    sub sp, sp, #8\n", "    add sp, sp, #8\n    pop {r4, r7, pc}\n"
FLAG = "    ldr r1, =variable\n    ldr r1, [r1]\n    cmp r1, #0\n    movne r2, #7\n    strne r2, [sp]\n"
ORIGINAL = f"""
.type use, %function
use:
    bx lr
.type rows, %function
rows:
    push {{r4, lr}}
    sub sp, sp, #16
    and r4, r1, #3
    str r0, [sp]
    add r2, r0, #1
    str r2, [sp, #4]
    add r2, r0, #2
    str r2, [sp, #8]
    add r2, r0, #3
    str r2, [sp, #12]
    and r2, r0, #3
    add r2, sp, r2, lsl #2
    ldr r3, =variable
    str r2, [r3]
    mov r0, #9
    bl use
    ldr r0, [sp, r4, lsl #2]
    add sp, sp, #16
    pop {{r4, pc}}
    .ltorg
.type holds, %function
holds:
{SAVE}{FLAG}    ldr r7, [sp]
    and r0, r7, #6
{RESTORE}    .ltorg
.type before, %function
before:
{SAVE}{FLAG}    addeq r2, r7, #1
    ldr r7, [sp]
    and r0, r7, #6
{RESTORE}    .ltorg
.type behind, %function
behind:
{SAVE}{FLAG}    ldr r0, [sp]
    cmp r1, #0
    addeq r0, r0, r7
    and r0, r0, #6
{RESTORE}    .ltorg
.type tells, %function
tells:
{SAVE}    ldr r4, =variable
    ldr r1, [r4]
    cmp r1, #0
    movne r2, #7
    strne r2, [sp]
    moveq r2, #3
    movne r2, #4
    str r2, [r4, #8]
    ldr r0, [sp]
{RESTORE}    .ltorg
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    "use": {"arguments": ["r0"]},
    "rows": {"arguments": ["r0", "r1"]}, "tells": {},
    **{name: {"unusual_registers": ["r7"]} for name in ("holds", "before", "behind")},
}
ROWS = """extern int *variable;
void use(int v);
int rows(int x, int y);
int rows(int x, int y)
{
	int v[4] = { x, x + 1, x + 2, x + 3 };

	variable = &v[x & 3];
	use(9);
	return v[y & 3];
}
"""
HOLDS = "extern volatile int variable[8];\nint %s(void);\nint %s(void)\n{\n\tvolatile int v[2];\n\n\tif (variable[0])\n\t\tv[0] = 7;\n\treturn v[0] & 6;\n}\n"
TELLS = """extern volatile int variable[8];
static const volatile u8 held[2] = { 3, 4 };
int tells(void);
int tells(void)
{
	volatile int v[2];

	if (variable[0]) {
		v[0] = 7;
		variable[2] = held[1];
	} else {
		variable[2] = held[0];
	}
	return v[0];
}
"""


@bench_only
class Together(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, {name: dict(flow) for name, flow in FLOWS.items()}, {"variable": VARIABLE})

    def report(self, name: str, text: str, mode: str = "simulated") -> Report:
        self.sample.ours(text)
        return self.sample.trial(name, mode).report

    def test_an_indexed_array_whose_address_is_kept_in_memory(self) -> None:
        kept = "an address of the stack goes to memory: what it aims at is not compared"
        reasons = self.report("rows", ROWS).reasons
        lines = [reason.split(", ")[1] for reason in reasons if reason.endswith("stack-index")]
        self.assertTrue(lines, reasons)
        self.assertEqual(sorted(reasons), sorted([kept, *(each for each in reasons if each.endswith("stack-index"))]))
        self.sample.write("rom/eur/justified.txt", "".join(f"{line} : the index is cut to two bits\n" for line in sorted(lines)))
        self.assertEqual(self.report("rows", ROWS).reasons, [kept])
        self.sample.write("rom/eur/justified.txt", "")
        for before, after in (("&v[x & 3]", "&v[y & 3]"), ("v[y & 3];", "v[(y ^ 1) & 3];"), ("x + 2", "x + 3")):
            for mode in ("simulated", "real"):
                with self.subTest(after=after, mode=mode):
                    self.assertEqual(self.report("rows", ROWS.replace(before, after), mode).verdict, "DIVERGES")

    def test_an_undefined_value_in_a_register_that_no_case_reads_early(self) -> None:
        for mode in ("simulated", "strict"):
            report = self.report("holds", HOLDS % ("holds", "holds"), mode)
            self.assertEqual((report.verdict, report.reasons, report.unread), ("equal", [], ["r7"]))
            self.assertGreater(report.counts["discarded: undefined"], 0)
            self.assertTrue(report.undefined)

    def test_a_register_read_early_in_a_case_cut_later_is_refused(self) -> None:
        report = self.report("before", HOLDS % ("before", "before"))
        self.assertEqual((report.verdict, report.unread), ("PROTOTYPE", []))
        self.assertIn(f"r7 is read at {self.sample.functions['before'] + 4 * 7:#010x} as the caller left it", report.reasons[0])

    def test_a_register_read_early_behind_an_undefined_value_is_never_cleared(self) -> None:
        report = self.report("behind", HOLDS % ("behind", "behind"))
        self.assertEqual(report.verdict, "PARTIAL")
        self.assertIn(f"never seen: {self.sample.functions['behind'] + 4 * 9:#010x} taken", report.reasons)

    def test_a_byte_of_ours_read_only_before_an_undefined_value_is_named(self) -> None:
        report = self.report("tells", TELLS)
        self.assertEqual((report.verdict, report.reasons), ("equal", []))
        self.assertEqual([each.split()[-1] for each in report.undefined if "byte-" in each], ["byte-0"])


if __name__ == "__main__":
    unittest.main()
