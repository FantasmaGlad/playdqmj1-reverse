from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from bench.judge import Trial
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

SAVE, RESTORE = "    push {r4, r7, lr}\n", "    pop {r4, r7, pc}\n"
BODIES = {
    "guarded": "mov r4, #0; cmp r0, #5; movgt r7, r0; movgt r4, #1; mov r0, #0; cmp r4, #1; moveq r0, r7",
    "either": "mov r4, #0; cmp r0, #3; movne r7, r0; movne r4, #1; cmp r1, #77; cmpeq r2, #50; cmpeq r3, #9; moveq r4, #1; mov r0, #0; cmp r4, #1; andeq r0, r7, #1",
    "slot": "ldr r0, [sp, #4]; and r0, r0, #1",
    "spilled": "sub sp, sp, #4; str r7, [sp]; ldr r7, [sp], #4; and r0, r7, #1",
    "restored": "mov r7, #2; ldr r7, [sp, #4]; and r0, r7, #1",
    "aimed": "ldr r0, [r7]",
    "ordinary": "mov r7, r0; add r0, r7, #1",
}
LONG = ("smlal", "umlal", "smlalbb", "smlalbt", "smlaltb", "smlaltt")
BODIES |= {f"kept_{name}": f"mov r0, #0; mov r4, #0; {name} r4, r7, r0, r0; and r0, r7, #1" for name in LONG}
BODIES |= {f"given_{name}": f"mov r0, #0; mov r4, #0; {name} r4, r1, r0, r0; mov r0, #1" for name in LONG}
OURS = {
    "guarded": "int guarded(int a);\nint guarded(int a)\n{\n\treturn a > 5 ? a : 0;\n}\n",
    "either": "int either(int a, int b, int c, int d);\nint either(int a, int b, int c, int d)\n{\n\treturn a != 3 ? a & 1 : b == 77 && c == 50 && d == 9;\n}\n",
    "slot": "int slot(void);\nint slot(void)\n{\n\treturn 1;\n}\n",
    "spilled": "int spilled(void);\nint spilled(void)\n{\n\treturn 1;\n}\n",
    "restored": "int restored(void);\nint restored(void)\n{\n\treturn 1;\n}\n",
    "aimed": "int aimed(void);\nint aimed(void)\n{\n\treturn 1;\n}\n",
    "ordinary": "int ordinary(int a);\nint ordinary(int a)\n{\n\treturn a + 1;\n}\n",
}
OURS |= {name: f"int {name}(void);\nint {name}(void)\n{{\n\treturn 1;\n}}\n" for name in BODIES if name.startswith(("kept_", "given_"))}
ARGUMENTS = {"guarded": ["r0"], "either": ["r0", "r1", "r2", "r3"], "ordinary": ["r0"]}


@bench_only
class Early(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        text = "".join(
            f".type {name}, %function\n{name}:\n{SAVE}{''.join(f'    {each.strip()}\n' for each in body.split(';'))}{RESTORE}"
            for name, body in BODIES.items()
        )
        flows = {name: {"arguments": ARGUMENTS.get(name, []), "unusual_registers": ["r7"]} for name in BODIES if name != "ordinary" and not name.startswith("given_")}
        self.sample.original(text, flows | {"ordinary": {"arguments": ["r0"]}})

    def trial(self, name: str, mode: str = "simulated") -> Trial:
        self.sample.ours(OURS[name])
        return self.sample.trial(name, mode)

    def test_a_register_read_only_where_it_was_written_is_not_an_argument(self) -> None:
        for mode in ("simulated", "strict"):
            with self.subTest(mode=mode):
                report = self.trial("guarded", mode).report
                self.assertEqual((report.verdict, report.reasons, report.unread), ("equal", [], ["r7"]))

    def test_a_register_that_a_rare_case_reads_is_refused_with_this_case(self) -> None:
        report = self.trial("either").report
        self.assertEqual((report.verdict, report.unread), ("PROTOTYPE", []))
        at = self.sample.functions["either"] + 4 * 11
        told = [reason for reason in report.reasons if reason.startswith(f"r7 is read at {at:#010x} as the caller left it, with registers 0x3 0x4d 0x32 0x9 ")]
        self.assertEqual(len(told), 1, report.reasons)

    def test_a_register_read_through_the_stack_is_refused(self) -> None:
        for name in ("slot", "spilled", "restored"):
            with self.subTest(name=name):
                report = self.trial(name).report
                self.assertEqual((report.verdict, report.unread), ("PROTOTYPE", []))
                self.assertIn("the original reads r7, which its prototype does not declare", report.reasons)

    def test_a_register_that_a_long_sum_adds_to_is_read(self) -> None:
        for shape, register in (("kept", "r7"), ("given", "r1")):
            for name in LONG:
                with self.subTest(shape=shape, name=name):
                    report = self.trial(f"{shape}_{name}").report
                    self.assertEqual(report.verdict, "PROTOTYPE", report.reasons)
                    self.assertIn(f"the original reads {register}, which its prototype does not declare", report.reasons)
                    told = f"r7 is read at {self.sample.functions[f'{shape}_{name}'] + 12:#010x} as the caller left it"
                    self.assertEqual(any(reason.startswith(told) for reason in report.reasons), shape == "kept", report.reasons)

    def test_a_read_that_makes_the_case_fail_is_still_a_read(self) -> None:
        report = self.trial("aimed").report
        self.assertEqual((report.verdict, report.cases, report.unread), ("PROTOTYPE", 0, []))

    def test_an_ordinary_function_is_not_followed(self) -> None:
        self.sample.ours(OURS["ordinary"])
        self.assertIsNone(self.sample.judge().subject("ordinary", "simulated").early)
        self.assertEqual(self.trial("ordinary").report.unread, [])
