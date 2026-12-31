from __future__ import annotations

import json
import random
import unittest

from bench.source import Fault
from bench.systematic import Systematic, file_of
from tests.needs import bench_only

try:
    from bench.chosen import Planted, chosen_from
    from tests import test_commands
    from tests.test_severed import LOCAL, SHORT, body
except ModuleNotFoundError:
    test_commands = None

SUM = "\tint sum = 0;\n\n" + "".join(f"\tsum += p->v[{rank}] ^ {rank};\n" for rank in range(12))
HEAD = "struct s { int a; u32 b; u32 c; u16 h; u16 n; u32 v[12]; };\nint f(const struct s *p);\n"


def planted_in(text: str, functions: tuple[str, ...] = ("f",), *headers: str) -> list[Fault]:
    files = [file_of(f"file{rank}", each) for rank, each in enumerate((text, *headers))]
    return Systematic(files, functions, random.Random(1)).faults()


def told(text: str, functions: tuple[str, ...] = ("f",), *headers: str) -> list[str]:
    return sorted(each.shown for each in planted_in(text, functions, *headers))


class Places(unittest.TestCase):
    def test_each_end_of_a_loop_moves_by_one(self) -> None:
        found = planted_in("int f(int n)\n{\n\tfor (n = 0; n < 352; n++)\n\t\tg(n);\n}\n")
        texts = [each.planted("int f(int n)\n{\n\tfor (n = 0; n < 352; n++)\n\t\tg(n);\n}\n").splitlines()[2] for each in found if each.line == 3]
        self.assertEqual(texts, ["\tfor (n = 0; n < -1 + 352; n++)", "\tfor (n = 0; n < 1 + 352; n++)", "\tfor (n = 0; n <= 352; n++)"])

    def test_a_loop_that_counts_down_moves_its_start(self) -> None:
        self.assertEqual([each for each in told("void f(void)\n{\n\tfor (i = 9; i; i--)\n\t\tg();\n}\n")], [
            "the end of a loop, = 9, becomes one less", "the end of a loop, = 9, becomes one more",
        ])
        self.assertEqual(told("void f(void)\n{\n\twhile (n--)\n\t\tg();\n}\n"), ["n-- becomes (n--) + 1", "n-- becomes (n--) > 1"])

    def test_a_loop_without_a_bound_has_no_place(self) -> None:
        self.assertEqual(told("void f(void)\n{\n\tfor (;;)\n\t\tg();\n\twhile (node)\n\t\tnode = node->next;\n}\n"), [])

    def test_each_narrow_variable_is_widened(self) -> None:
        self.assertEqual(told("void f(void)\n{\n\ts16 v[12];\n}\n"), ["s16 becomes int"])
        self.assertEqual(told("void f(void)\n{\n\tu8 k = g();\n}\n"), ["u8 becomes unsigned int"])
        self.assertEqual(told("void f(void)\n{\n\tunsigned short k;\n}\n"), ["unsigned short becomes unsigned int"])

    def test_a_whole_word_keeps_its_type_and_loses_its_conversion(self) -> None:
        self.assertEqual(told("void f(void)\n{\n\tu32 k = g();\n\tint n = h();\n\ts64 wide = k;\n}\n"), [])
        self.assertEqual(told("void f(int n)\n{\n\tg((s64)n, (u32)n);\n}\n"), ["(s64) becomes nothing", "(u32) becomes nothing"])

    def test_a_pointer_and_a_static_have_no_width_of_their_own(self) -> None:
        self.assertEqual(told("void f(void)\n{\n\tconst u16 *at = g();\n\tstatic const u16 *kept;\n\th(sizeof(u16));\n}\n"), [])

    def test_the_parameter_of_a_helper_and_a_cast_change(self) -> None:
        text = "static int g(u8 k)\n{\n\treturn k;\n}\nint f(int k)\n{\n\treturn g((u8)k);\n}\n"
        self.assertEqual([each.function for each in planted_in(text, ("g",))], ["g"])
        self.assertEqual(told(text), ["(u8) becomes nothing"])

    def test_the_fields_of_a_structure_of_the_stack_change(self) -> None:
        header = "struct q { u16 kind; u32 whole; struct r *next; };\nstruct z { u16 other; };\n"
        found = planted_in("void f(struct z *z)\n{\n\tstruct q q;\n}\n", ("f",), header)
        self.assertEqual({(each.function, each.path, each.shown) for each in found}, {("struct q", "file1", "u16 becomes unsigned int")})

    def test_an_entry_of_each_table_changes(self) -> None:
        text = "static const u16 t[] = { 4, 4 };\nstatic const u16 left[] = { 5 };\nint f(int k)\n{\n\tconst u8 own[2][2] = { { 7, 7 }, { 7, 7 } };\n\treturn t[k];\n}\n"
        self.assertEqual({(each.function, each.shown) for each in planted_in(text) if each.shown[0].isdigit()}, {("own", "7 becomes 8"), ("t", "4 becomes 5")})
        pointers = planted_in("int (*const t[])(void) = { a, b, a };\nvoid f(void)\n{\n\tt[0]();\n}\n")
        self.assertEqual([each.function for each in pointers], ["t"], pointers)


@bench_only
class Chosen(unittest.TestCase):
    def test_faults_are_drawn_beyond_sixty_and_the_same_code_is_planted_once(self) -> None:
        faults = [Planted("f", rank, Fault("f", rank, rank, "", 1, "")) for rank in range(80)]
        answers = {rank: f"open {rank}" for rank in range(70)} | {rank: "open 3" for rank in range(70, 78)} | {78: "same code"}
        found = chosen_from(faults, answers, {79: "died"}, 80, random.Random(1))
        self.assertEqual(found.shown(), {"places": 80, "planted": 60, "same code": 1, "alike": 8, "not drawn": 10, "does not compile": 0})
        self.assertEqual([(each.rank, cause) for each, cause in found.crashed], [(79, "died")])
        self.assertTrue(all(80 <= each.rank < 150 for each in found.planted))


STACKED = "\t%s v[12];\n\tint n = 0;\n\n\tfor (int i = 0; i < 12; i++)\n\t\tv[i] = p->v[i] / 10;\n\tfor (int i = 0; i < 12; i++)\n\t\tif (v[i] == 1437)\n\t\t\tn += i + 1;\n\treturn n;\n"
FILLED = "struct q { %s kind; u32 left; };\nstatic void fill(struct q *q, const struct s *p)\n{\n\tq->kind = p->b / 10;\n\tq->left = p->c;\n}\n"
HELD = SUM + "\tstruct q q;\n\n\tfill(&q, p);\n\tif (q.kind == 1437)\n\t\tsum += q.left;\n\treturn sum;\n"
@bench_only
class Survivors(unittest.TestCase):
    def setUp(self) -> None:
        self.commands = test_commands.Commands()
        self.commands.setUp()
        self.addCleanup(self.commands.doCleanups)

    def planted(self, right: str, text: str) -> dict:
        sample = self.commands.sample
        sample.compiled(HEAD + right, {"f": {"arguments": ["r0"]}, "fill": {"arguments": ["r0", "r1"]}, "is_kind": {"arguments": ["r0"]}})
        entries = [{"address": f"{address:#010x}", "origin": {"value": "game"}} for address in sample.functions.values()]
        (sample.map / "arm9/notes.json").write_text(json.dumps({"entries": entries}))
        for name, (_, content) in zip(("main.bin", "itcm.bin", "dtcm.bin"), sample.state.parts, strict=True):
            (self.commands.state.parent / name).write_bytes(content)
        sample.ours(HEAD + text)
        return self.commands.planted("f")

    def _is_named(self, report: dict, *forms: str) -> None:
        self.assertEqual(report["verdict"], "PARTIAL", report["reasons"])
        for form in forms:
            self.assertTrue(any(form in each for each in report["reasons"]), (form, report["reasons"]))

    def test_a_cut_in_an_array_of_the_stack_is_never_proved(self) -> None:
        self._is_named(self.planted(body(STACKED % "u32"), body(STACKED % "u16")), "u16 becomes unsigned int")

    def test_a_cut_in_a_structure_that_a_helper_fills_is_never_proved(self) -> None:
        right, wrong = (FILLED % kind + body(HELD) for kind in ("u32", "u16"))
        self._is_named(self.planted(right, wrong), "u16 becomes unsigned int")

    def test_a_cut_before_two_neighbours_leaves_no_survivor(self) -> None:
        for right in (SHORT % "u32" + body("\treturn is_kind(p->b / 10);\n"), body(LOCAL % "u32")):
            with self.subTest(text=right):
                self.assertEqual(self.planted(right, right)["verdict"], "equal")


if __name__ == "__main__":
    unittest.main()
