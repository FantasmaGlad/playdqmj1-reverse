from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace

from tests.needs import bench_only

try:
    from bench.cli import main
    from bench.errors import Refused
    from bench.states import PARTS, ROMS
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

TABLE, STEP, COUNT = 0x02110000, 8, 16
ORIGINAL = f"""
.type row_of, %function
row_of:
    ldr r1, =variable
    ldr r1, [r1]
    add r0, r1, r0, lsl #3
    bx lr
    .ltorg
.type found, %function
found:
    ldr r1, =variable
    ldr r1, [r1]
    cmp r0, #3
    addne r0, r1, r0, lsl #3
    moveq r0, #0
    bx lr
    .ltorg
.type sized, %function
sized:
    push {{r4, lr}}
    sub sp, sp, #24
{"".join(f"    mov r1, #{10 * rank + 10}{chr(10)}    str r1, [sp, #{4 * rank}]{chr(10)}" for rank in range(5))}    bl row_of
    ldrb r0, [r0, #2]
    ldr r0, [sp, r0, lsl #2]
    add sp, sp, #24
    pop {{r4, pc}}
.type maybe, %function
maybe:
    push {{r4, lr}}
    bl found
    cmp r0, #0
    ldrbne r0, [r0, #2]
    moveq r0, #9
    pop {{r4, pc}}
.set variable, {VARIABLE:#x}
"""
ONE = {"arguments": ["r0"], "result_read": "yes"}
FLOWS = {"row_of": ONE, "found": ONE, "sized": ONE, "maybe": ONE}
HEAD = "struct row { u16 number; u8 size, kind; int rest; };\nextern const struct row *variable;\nconst struct row *row_of(int rank);\nconst struct row *found(int rank);\nint sized(int rank);\nint maybe(int rank);\n"
SIZED = HEAD + "static const int widths[5] = { 10, 20, 30, 40, 50 };\nint sized(int rank)\n{\n\treturn widths[%s];\n}\n"
MAYBE = HEAD + "int maybe(int rank)\n{\n\tconst struct row *row = found(rank);\n\n\treturn %s;\n}\n"
RIGHT = "row_of(rank)->size"
RANKS = "parameter rank 0 15 : every caller stays inside the table\n"
LINE = "rows {} : the callee adds a rank to the start of the table\n"
SIZES = f"* @{VARIABLE:#010x} {STEP} {COUNT} 2 1 4 : a size is one of five\n"
MODES = ("simulated", "strict", "real")
WITHIN = "within 0 15"
LOADED = f"@variable {STEP} {COUNT} {WITHIN}"


@bench_only
class Rows(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(ORIGINAL, FLOWS, {"variable": VARIABLE})
        self.sample.write("rom/eur/domains.txt", SIZES)
        self.load(TABLE)

    def load(self, start: int) -> None:
        parts = dict(self.sample.state.parts)
        memory = bytearray(parts[0x02000000])
        memory[VARIABLE - 0x02000000 : VARIABLE - 0x02000000 + 4] = start.to_bytes(4, "little")
        for rank in range(COUNT):
            at = TABLE - 0x02000000 + STEP * rank
            memory[at : at + STEP] = bytes((rank, 0, rank % 5, 7 * rank + 6, 1, 2, 3, rank))
        self.sample.state = replace(self.sample.state, parts=((0x02000000, bytes(memory)), *self.sample.state.parts[1:]))

    def bound(self, *lines: str) -> None:
        self.sample.write("rom/eur/ranges.txt", "".join(sorted((RANKS, *map(LINE.format, lines)))))

    def verdict(self, name: str, text: str, mode: str) -> tuple[str, list[str]]:
        self.sample.ours(text)
        report = self.sample.trial(name, mode, 2_000).report
        return report.verdict, report.reasons

    def test_an_answer_outside_the_table_accuses_a_right_c(self) -> None:
        self.bound()
        for mode in MODES[:2]:
            self.assertEqual(self.verdict("sized", SIZED % RIGHT, mode)[0], "DIVERGES")

    def test_the_answer_is_a_row_and_a_wrong_access_is_refused(self) -> None:
        self.bound(f"row_of {LOADED}")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("sized", SIZED % RIGHT, mode), ("equal", []))
            for wrong in ("row_of(rank)->kind % 5", "row_of(rank)[1].size", "row_of(rank ^ 1)->size"):
                with self.subTest(mode=mode, wrong=wrong):
                    self.assertEqual(self.verdict("sized", SIZED % wrong, mode)[0], "DIVERGES")

    def test_a_table_at_a_fixed_address(self) -> None:
        self.bound(f"row_of {TABLE:#010x} {STEP} {COUNT} {WITHIN}")
        self.assertEqual(self.verdict("sized", SIZED % RIGHT, "simulated"), ("equal", []))

    def test_zero_is_given_only_when_the_line_says_so(self) -> None:
        self.bound(f"found {LOADED} or-null")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict("maybe", MAYBE % "row ? row->size : 9", mode), ("equal", []))
                self.assertEqual(self.verdict("maybe", MAYBE % "row->size", mode)[0], "DIVERGES")
        self.bound(f"found {LOADED}")
        reasons = self.verdict("maybe", MAYBE % "row ? row->size : 9", "simulated")[1]
        self.assertTrue(any(reason.startswith("never seen: ") for reason in reasons), reasons)

    def test_the_line_is_played_on_the_original(self) -> None:
        from bench.callees import verify

        self.sample.ours(SIZED % RIGHT + (MAYBE % "row ? row->size : 9").removeprefix(HEAD))
        cases = {
            ("sized", f"row_of {LOADED}"): None,
            ("sized", f"row_of {TABLE:#010x} {STEP} {COUNT} {WITHIN}"): None,
            ("maybe", f"found {LOADED} or-null"): None,
            ("maybe", f"found {LOADED}"): r"found\(0x3\) gives zero, which the line does not declare",
            ("sized", f"row_of @variable {STEP} {COUNT - 1} {WITHIN}"): r"row_of\(0xf\) gives 0x02110078, which is no row",
            ("sized", f"row_of @variable {2 * STEP} {COUNT} {WITHIN}"): r"row_of\(0x1\) gives 0x02110008, which is no row",
        }
        for (name, line), refusal in cases.items():
            self.bound(line)
            with self.subTest(line=line):
                if refusal is None:
                    verify(self.sample.bench(), self.sample.state, name)
                else:
                    with self.assertRaisesRegex(Refused, refusal):
                        verify(self.sample.bench(), self.sample.state, name)

    def test_a_rank_that_nothing_bounds_refuses_the_line(self) -> None:
        from bench.callees import verify

        self.sample.ours(SIZED % RIGHT)
        self.sample.write("rom/eur/ranges.txt", LINE.format(f"row_of @variable {STEP} {COUNT}"))
        with self.assertRaisesRegex(Refused, "which is no row"):
            verify(self.sample.bench(), self.sample.state, "sized")

    def test_a_state_without_the_table_is_refused(self) -> None:
        self.bound(f"row_of {LOADED}")
        for start in (0, 0x023FFFF8, 0x02110002):
            self.load(start)
            for mode in MODES[:2]:
                with self.subTest(start=start, mode=mode), self.assertRaisesRegex(Refused, r"rows row_of .*: the state sample has no such table"):
                    self.verdict("sized", SIZED % RIGHT, mode)

    def test_the_key_of_a_proof_holds_the_line(self) -> None:
        from bench.keys import key_of

        self.sample.ours(SIZED % RIGHT)
        self.bound()
        before = key_of(self.sample.bench(), "sized")
        self.bound(f"row_of {LOADED}")
        self.assertNotEqual(key_of(self.sample.bench(), "sized"), before)

    def test_a_cell_of_the_table_is_named_by_its_row(self) -> None:
        from bench.storm import Reach

        self.sample.ours(SIZED % RIGHT)
        self.bound(f"row_of {LOADED}")
        reach = Reach(self.sample.judge().subject("sized", "strict"))
        for past in (2, STEP + 2, STEP * (COUNT - 1) + 2):
            self.assertEqual(reach.label(TABLE + past, []), "row_of[]+0x2")
        self.assertNotIn("row_of", reach.label(TABLE + STEP * COUNT, []))

    def test_a_malformed_line_is_refused_and_named(self) -> None:
        self.sample.ours(SIZED % RIGHT)
        cases = {
            f"row_of {LOADED} null": "write result",
            "row_of @variable 8": "write result",
            f"nobody {LOADED}": "nobody is not a function",
            "row_of @nowhere 8 16": "nowhere is neither a symbol nor an address",
            "row_of @variable 0 16": "the rows are not a table",
            "row_of @variable 8 0": "the rows are not a table",
            "row_of @variable 4096 4096": "the rows are not a table",
            "row_of @0x02100002 8 16": "the rows are not a table",
            "row_of @variable 8 16 within 3 2": "the bounds of the argument are not a range",
            "row_of @variable 8 16 within 3": "write result",
        }
        for line, cause in cases.items():
            self.sample.write("rom/eur/ranges.txt", LINE.format(line))
            with self.subTest(line=line), self.assertRaisesRegex(Refused, rf"ranges\.txt:1: {cause}"):
                self.sample.bench()
        self.bound(f"row_of {LOADED}", f"row_of {TABLE:#010x} 8 16")
        with self.assertRaisesRegex(Refused, "row_of has two lines"):
            self.sample.bench()
        self.bound(f"sized {LOADED}")
        with self.assertRaisesRegex(Refused, "rows sized .*: the function gives no pointer"):
            self.sample.trial("sized", cases=50)

    def told(self, action: str, *more: str) -> tuple[int, str]:
        folder, told = self.sample.root / "states/first", io.StringIO()
        folder.mkdir(parents=True, exist_ok=True)
        for (name, (address, _)), (start, content) in zip(PARTS.items(), self.sample.state.parts, strict=True):
            self.assertEqual(address, start)
            (folder / name).write_bytes(content)
        (folder / "state.json").write_text(json.dumps({"schema": 1, "rom": next(iter(ROMS)), "modules": ["arm9", "arm9-itcm"]}))
        with redirect_stdout(told), redirect_stderr(told):
            code = main([action, "--map", str(self.sample.map), "--tree", str(self.sample.tree), *more])
        return code, told.getvalue()

    def test_the_commands_verify_the_line(self) -> None:
        self.sample.ours(SIZED % RIGHT)
        states = "--states", str(self.sample.root / "states")
        played = "--images", str(self.sample.images), "--mode", "simulated", "--cases", "50", "--seconds", "20", "sized"
        self.bound(f"row_of {LOADED}")
        self.assertIn("note: ROWS row_of: 1000 answers of the original are rows, in 1 state", self.told("check", *states)[1])
        self.assertIn("note: ROWS row_of: not played, no folder of states is named", self.told("check")[1])
        self.assertNotIn("no row", self.told("prove", *states, *played)[1])
        self.bound(f"row_of @variable {STEP} {COUNT - 1} {WITHIN}")
        for action, more in (("check", states), ("prove", (*states, *played))):
            with self.subTest(action=action):
                code, told = self.told(action, *more)
                self.assertEqual(code, 1)
                self.assertIn("which is no row", told)
        self.load(0)
        self.assertIn("error: ROWS row_of: no state has loaded the table", self.told("check", *states)[1])


if __name__ == "__main__":
    unittest.main()
