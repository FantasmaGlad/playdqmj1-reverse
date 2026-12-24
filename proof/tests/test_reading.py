from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.needs import COMPILER, bench_only

try:
    from bench.checks import remarks_on
    from bench.dwarf import Dwarf
    from bench.elf import read_elf
    from bench.errors import Refused
    from bench.gamemap import GameMap
    from bench.keys import key_of
    from bench.types import Types
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Refused, Sample = 0, Exception, None

TWO = f"""
.type gives, %function
gives:
    push {{r4, lr}}
    ldr r1, =variable
    ldr r1, [r1]
    bl takes
    pop {{r4, pc}}
    .ltorg
.type takes, %function
takes:
    ldrh r0, [r0, r1]
    bx lr
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    "gives": {"arguments": ["r0"], "result": ["u16"], "result_read": "uncertain", "reads": [VARIABLE]},
    "takes": {"arguments": ["r0", "r1"], "result": ["u16"], "result_read": "yes"},
}
GIVES = "extern int variable;\nu16 takes(const u8 *at, int far);\nu16 gives(const u8 *at);\nu16 gives(const u8 *at)\n{\n\treturn takes(at, variable);\n}\n"
BOUND = "* variable 4 1 0 4 200 : its only writer stops there\n"


@bench_only
class Reading(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(TWO, FLOWS, {"variable": VARIABLE})
        self.sample.ours(GIVES)

    def remarks(self) -> list[str]:
        bench = self.sample.bench()
        return [str(each) for each in remarks_on(bench, bench.program.functions()) if each.is_refusal]

    def test_a_right_prototype_passes(self) -> None:
        self.assertEqual(self.remarks(), [])

    def test_a_missing_argument_is_refused(self) -> None:
        self.sample.ours(GIVES.replace(", int far", "").replace("(at, variable)", "(at + variable)"))
        self.assertEqual(self.remarks(), ["PROTOTYPE takes: 1 words of arguments declared, 2 read"])

    def test_a_function_that_reads_an_unusual_register_is_refused(self) -> None:
        flows = FLOWS | {"takes": FLOWS["takes"] | {"unusual_registers": ["r4"]}}
        self.sample.original(TWO, flows, {"variable": VARIABLE})
        self.assertEqual(self.remarks(), ["PROTOTYPE takes: r4 read before being written, which no prototype says"])

    def test_a_result_declared_too_narrow_is_refused_unless_justified(self) -> None:
        self.sample.ours(GIVES.replace("u16 takes", "u8 takes"))
        self.assertEqual(self.remarks(), ["RESULT takes: declared 0 to 255, the original leaves u16"])
        self.sample.write("rom/eur/justified.txt", "result takes : every table it reads holds bytes\n")
        self.assertEqual(self.remarks(), [])

    def test_a_signed_result_for_an_unsigned_half_is_refused(self) -> None:
        self.sample.ours(GIVES.replace("u16 takes", "s16 takes"))
        self.assertEqual(self.remarks(), ["RESULT takes: declared -32768 to 32767, the original leaves u16"])

    def test_a_result_that_a_table_may_read_is_not_void(self) -> None:
        self.sample.ours(GIVES.replace("u16 gives", "void gives").replace("return takes", "(void)takes"))
        self.assertEqual(self.remarks(), ["RESULT gives: declared void, it is reached through a pointer"])

    def test_a_range_for_an_unknown_parameter_is_refused(self) -> None:
        self.sample.write("rom/eur/ranges.txt", "parameter nobody 0 1 : a flag\n")
        self.assertEqual(self.remarks(), ["RANGE nobody: no function has a parameter of this name"])

    def test_a_malformed_line_is_refused_where_it_stands(self) -> None:
        cases = {
            ("ranges.txt", "result takes 0 9\n"): r"ranges\.txt:1: no reason",
            ("ranges.txt", "result nobody 0 9 : a digit\n"): r"ranges\.txt:1: nobody is not a function",
            ("ranges.txt", "result takes 9 0 : a digit\n"): r"ranges\.txt:1: the bounds are not a range",
            ("ranges.txt", "result takes 0 9 : a digit\nresult gives 0 9 : a digit\n"): r"ranges\.txt:2: the lines are not sorted",
            ("ranges.txt", "result takes 0 9 : a digit\nresult takes 0 9 : a digit\n"): r"ranges\.txt:2: the same line",
            ("domains.txt", "* variable 4 1 3 2 200 : a byte\n"): r"domains\.txt:1: the field is not inside",
            ("domains.txt", "* nothing 4 1 0 4 200 : a byte\n"): r"domains\.txt:1: nothing is neither",
            ("infeasible.txt", "gives 0x02100000 taken : never\n"): r"infeasible\.txt:1: 0x02100000 is outside gives",
            ("justified.txt", "result : because\n"): r"justified\.txt:1: write result <function>",
            ("arm9.sym", "gives 0x2000000\n"): r"arm9\.sym:1: write <name>",
            ("arm9.sym", "takes 0x02000018\ngives 0x02000000\n"): r"arm9\.sym:2: gives is not in the order",
            ("arm9.sym", "gives 0x02000000\nother 0x02000000\n"): r"arm9\.sym:2: other and gives share one address",
            ("justified.txt", "access gives 0x02100000 : a union\n"): r"justified\.txt:1: 0x02100000 is outside gives",
            ("overlay1.sym", "gives 0x02184b40\n"): r"overlay1\.sym:1: gives is already in arm9\.sym",
            ("overlay1.sym", "far 0x02000000\n"): r"overlay1\.sym:1: 0x02000000 is outside overlay1",
            ("ranges.txt", "result takes 0 9 : a digit"): r"ranges\.txt:1: no line break",
        }
        for (name, text), cause in cases.items():
            before = (self.sample.tree / "rom/eur" / name).read_text()
            self.sample.write(f"rom/eur/{name}", text)
            with self.subTest(name=name, text=text), self.assertRaisesRegex(Refused, cause):
                self.sample.bench()
            self.sample.write(f"rom/eur/{name}", before)

    def test_a_cut_object_is_refused(self) -> None:
        self.sample.bench()
        content = (self.sample.tree / "build/proof/objects/game/ours.object").read_bytes()
        for size in (0, 20, 52, len(content) // 2, len(content) - 1):
            with self.subTest(size=size), self.assertRaises(Refused):
                read_elf("cut", content[:size].ljust(52, b"\0") if size == 20 else content[:size])

    def test_an_object_changed_by_hand_is_refused(self) -> None:
        self.sample.bench()
        place = self.sample.tree / "build/proof/objects/game/ours.object"
        place.write_bytes(place.read_bytes() + b"\0")
        with self.assertRaisesRegex(Refused, "changed since it was compiled"):
            self.sample.bench()

    def test_a_lost_object_is_compiled_again(self) -> None:
        self.sample.bench()
        (self.sample.tree / "build/proof/objects/game/ours.object").unlink()
        self.assertEqual(self.remarks(), [])

    def test_a_map_without_flow_is_refused(self) -> None:
        path = self.sample.map / "arm9/flow.json"
        rows = json.loads(path.read_text())
        path.write_text(json.dumps({"functions": rows["functions"][:1]}))
        with self.assertRaisesRegex(Refused, r"is not in flow\.json"):
            GameMap(self.sample.map).module("arm9")

    def test_an_image_that_the_map_does_not_describe_is_refused(self) -> None:
        path = self.sample.images / "arm9.bin"
        path.write_bytes(path.read_bytes()[:-1] + b"\xff")
        with self.assertRaisesRegex(Refused, "not the arm9 that the map describes"):
            self.sample.bench().images.of("arm9")


@bench_only
class Keys(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.original(TWO, FLOWS, {"variable": VARIABLE})
        self.sample.ours(GIVES)
        self.sample.write("rom/eur/domains.txt", BOUND)
        self.before = self.key()

    def key(self, name: str = "gives") -> str:
        return key_of(self.sample.bench(), name)

    def rename(self, before: str, after: str) -> None:
        for path in ("game/ours.c", "rom/eur/arm9.sym", "rom/eur/domains.txt"):
            text = (self.sample.tree / path).read_text()
            self.sample.write(path, text.replace(before, after))

    def test_a_new_name_or_a_new_place_keeps_the_key(self) -> None:
        self.rename("takes", "reads")
        self.rename("variable", "distance")
        self.rename("at", "place")
        self.assertEqual(self.key(), self.before)
        text = (self.sample.tree / "game/ours.c").read_text()
        (self.sample.tree / "game/ours.c").unlink()
        self.sample.write("other/place.c", f"{text}\n")
        self.assertEqual(self.key(), self.before)

    def test_a_new_name_of_the_function_itself_keeps_the_key(self) -> None:
        self.rename("gives", "offers")
        self.assertEqual(self.key("offers"), self.before)

    def test_code_prototypes_and_bounds_change_the_key(self) -> None:
        ours = self.sample.tree / "game/ours.c"
        changes = {
            "code": lambda: ours.write_text(ours.read_text().replace("variable)", "variable + 1)")),
            "prototype of a callee": lambda: ours.write_text(ours.read_text().replace("const u8 *at, int far", "u8 *at, int far")
                                                             .replace("gives(const u8", "gives(u8")),
            "size of an object": lambda: ours.write_text(ours.read_text().replace("const u8 *at", "const u16 *at")),
            "bound": lambda: self.sample.write("rom/eur/domains.txt", BOUND.replace("200", "201")),
            "no bound": lambda: self.sample.write("rom/eur/domains.txt", ""),
            "range of a callee": lambda: self.sample.write("rom/eur/ranges.txt", "result takes 0 9 : a digit\n"),
            "outcome": lambda: self.sample.write("rom/eur/infeasible.txt", f"gives {0x02000000:#010x} taken : never\n"),
        }
        for name, change in changes.items():
            self.sample.ours(GIVES)
            self.sample.write("rom/eur/domains.txt", BOUND)
            self.sample.write("rom/eur/ranges.txt", "")
            self.sample.write("rom/eur/infeasible.txt", "")
            change()
            with self.subTest(change=name):
                self.assertNotEqual(self.key(), self.before)

    def test_the_original_code_is_in_the_key(self) -> None:
        self.sample.original(TWO.replace("ldrh r0, [r0, r1]", "ldrsh r0, [r0, r1]"), FLOWS, {"variable": VARIABLE})
        self.assertEqual(self.key(), self.before)
        self.sample.original(TWO.replace("push {r4, lr}", "push {r5, lr}"), FLOWS, {"variable": VARIABLE})
        self.assertNotEqual(self.key(), self.before)

    def test_a_bound_on_another_object_keeps_the_key(self) -> None:
        self.sample.write("rom/eur/domains.txt", f"* {VARIABLE + 64:#010x} 4 1 0 4 200 : another object\n{BOUND}")
        self.assertEqual(self.key(), self.before)


@bench_only
class TypesOfTheCompiler(unittest.TestCase):
    def types(self, text: str) -> Types:
        with tempfile.TemporaryDirectory() as name:
            source, made = Path(name, "a.c"), Path(name, "a.o")
            source.write_text(text)
            subprocess.run([COMPILER, "-O2", "-gdwarf-5", "-mcpu=arm946e-s", "-c", str(source), "-o", str(made)], check=True)
            return Types(Dwarf(read_elf("a.c", made.read_bytes())))

    def test_the_types_of_a_function_and_of_those_it_calls(self) -> None:
        found = self.types(
            "enum side { LEFT, RIGHT = 200 };\ntypedef struct { int v[3]; } three;\n"
            "extern three far(const three *a, short b[], enum side c, void (*d)(int), unsigned long long e);\n"
            "_Bool near(signed char z, three *y) { *y = far(y, 0, RIGHT, 0, 1); return z; }\n"
        ).prototypes
        near, far = found["near"], found["far"]
        self.assertEqual(near.names, ("z", "y"))
        self.assertEqual([(kind.low, kind.high) for kind in (near.result, near.parameters[0])], [(0, 1), (-128, 127)])
        self.assertEqual((far.result.form, far.result.size), ("structure", 12))
        shown = [(kind.form, kind.size, kind.is_constant) for kind in far.parameters]
        self.assertEqual(
            shown, [("pointer", 12, True), ("pointer", 2, False), ("integer", 1, False), ("pointer", 0, True), ("wide", 8, False)]
        )

    def test_what_the_bench_cannot_pass_is_refused(self) -> None:
        for text in ("int all(int a, ...) { return a; }\n", "float half(float a) { return a; }\n"):
            with self.subTest(text=text), self.assertRaises(Refused):
                self.types(text)


if __name__ == "__main__":
    unittest.main()
