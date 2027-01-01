from __future__ import annotations

import json
import random
import unittest
from unittest.mock import patch

from bench.parsed import file_of
from bench.source import Fault
from bench.systematic import Systematic
from tests.needs import bench_only

try:
    from bench.chosen import Chosen as Drawn
    from bench.chosen import Planted, chosen_from
    from bench.mutants import Mutants
    from tests import test_commands
    from tests.corpus import PAIRS, Pair
    from tests.test_severed import LOCAL, SHORT, body
except ModuleNotFoundError:
    test_commands = None

SUM = "\tint sum = 0;\n\n" + "".join(f"\tsum += p->v[{rank}] ^ {rank};\n" for rank in range(12))
HEAD = "struct s { int a; u32 b; u32 c; u16 h; u16 n; u32 v[12]; };\nint f(const struct s *p);\n"


def planted_in(text: str, functions: tuple[str, ...] = ("f",), *headers: str) -> list[Fault]:
    files = [file_of(f"file{rank}", each) for rank, each in enumerate((text, *headers))]
    return Systematic(files, functions, "f", random.Random(1)).faults()


def told(text: str, functions: tuple[str, ...] = ("f",), *headers: str) -> list[str]:
    return sorted(each.shown for each in planted_in(text, functions, *headers))


CARRIED = """struct r { u16 kind; };
struct z { u8 other; };
union w { s16 half; u32 whole; };
struct q { struct r in; union w both[2]; struct z *next; u32 left; };
"""


class Widths(unittest.TestCase):
    def test_a_structure_carries_the_fields_of_those_it_holds(self) -> None:
        for text in ("void f(void)\n{\n\tstruct q q;\n}\n", "void f(void)\n{\n\tg((struct q){ 0 });\n}\n"):
            found = planted_in(text, ("f",), CARRIED, "struct far { struct q q; u8 k; };\n")
            self.assertEqual({(each.function, each.shown) for each in found}, {("struct r", "u16 becomes unsigned int"), ("union w", "s16 becomes int")})
        apart = CARRIED.splitlines(keepends=True)
        self.assertEqual(len(planted_in("void f(void)\n{\n\tstruct q q;\n}\n", ("f",), "".join(apart[:3]), apart[3])), 2)

    def test_a_structure_that_a_helper_takes_or_returns_is_held(self) -> None:
        for head in ("static struct q g(void)", "static void g(struct q q)"):
            self.assertEqual(len(planted_in(f"{head}\n{{\n}}\n", ("g",), CARRIED)), 2)
        self.assertEqual(planted_in("static void g(struct q *q)\n{\n}\nvoid f(struct q q)\n{\n}\n", ("f", "g"), CARRIED), [])

    def test_the_type_that_a_helper_returns_is_widened(self) -> None:
        for head in ("static u16 g(int k)", "static inline const u16 g(int k)", "__attribute__((noinline)) static u16 g(int k)"):
            self.assertEqual(told(f"int f(int k)\n{{\n\treturn g(k);\n}}\n{head}\n{{\n\treturn k;\n}}\n", ("f", "g")), ["u16 becomes unsigned int"])
        for head in ("u16 f(int k)", "static u16 f(int k)", "u16 g(int k)", "static u16 *g(int k)", "static u32 g(int k)"):
            self.assertEqual(told(f"static u16 k;\n{head}\n{{\n\treturn k;\n}}\n", ("f", "g")), [], head)

    def test_a_mask_that_keeps_the_low_bits_goes(self) -> None:
        for before, after in (
            ("n / 10 & 0xffff", "n / 10 "), ("(n & 0x1ff) + 1", "(n ) + 1"), ("0xffu & n / 10", " n / 10"), ("n & 65535 & k", "n  & k"),
            ("n &= 0xff", "n "), ("n &= 0xff & k", "n &=  k"),
        ):
            text = "void f(int n)\n{\n\tg(%s);\n}\n"
            self.assertEqual([each.planted(text % before) for each in planted_in(text % before)], [text % after])

    def test_a_mask_of_a_field_and_a_mask_that_is_no_cut_stay(self) -> None:
        for whole in ("n & 0x7f", "n & 0x1ffff", "n & 0xf0", "n & 0xff << 8", "n & 0xff == 3", "n + 0xff & k", "~0xff & n", "n == 0xff", "n &= 0xff | k", "n && 0xff"):
            self.assertEqual(told(f"void f(int n)\n{{\n\tg({whole});\n}}\n"), [], whole)

    def test_an_array_that_a_helper_fills_is_widened_with_its_pointer(self) -> None:
        text = "static void put(%s v[], int k)\n{\n\tv[k] = k;\n}\nstatic void fill(const %s *v, u16 n)\n{\n\tput(v + 1, n);\n}\nvoid f(void)\n{\n\t%s v[12], w[4];\n\n\tfill(%s, h(1, 2));\n}\n"
        wide = "unsigned int"
        for given in ("v", "&v[2]", "v + 2"):
            source = text % ("u16", "u16", "u16", given)
            planted = [each.planted(source) for each in planted_in(source, ("f", "fill", "put"))]
            self.assertIn(text % (wide, wide, wide, given), planted)
        source = text % ("u16", "u16", "u16", "v[2]")
        self.assertIn(text % ("u16", "u16", wide, "v[2]"), [each.planted(source) for each in planted_in(source, ("f", "fill", "put"))])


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
        self.assertEqual(told("void f(void)\n{\n\tconst u16 *at = g();\n\tstatic const u16 *kept;\n\th(sizeof(u16) * 3);\n}\n"), [])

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
    def drawn(self, count: int, widths: range, more: dict[int, str], causes: dict[int, str]) -> Drawn:
        faults = [Planted("f", rank, Fault("f", rank, rank, "", 1, "", is_width=rank in widths)) for rank in range(count)]
        return chosen_from(faults, {rank: f"open {rank}" for rank in range(count) if rank not in causes} | more, causes, count, random.Random(1))

    def test_faults_are_drawn_beyond_the_most_and_the_same_code_is_planted_once(self) -> None:
        found = self.drawn(140, range(0), {rank: "open 3" for rank in range(130, 138)} | {138: "same code"}, {139: "died"})
        self.assertEqual(found.shown(), {"places": 140, "planted": 120, "same code": 1, "alike": 8, "not drawn": 10, "does not compile": 0})
        self.assertEqual([(each.rank, cause) for each, cause in found.crashed], [(139, "died")])
        self.assertTrue(all(140 <= each.rank < 270 for each in found.planted))

    def test_every_width_is_planted_before_the_others_are_drawn(self) -> None:
        found = self.drawn(200, range(90, 200), {}, {})
        self.assertLessEqual(set(range(290, 400)), {each.rank for each in found.planted})
        self.assertEqual((len(found.planted), found.unplanted, found.spared["not drawn"]), (120, 0, 80))
        found = self.drawn(200, range(199, 200), {199: "open 0"}, {})
        self.assertIn(399, {each.rank for each in found.planted})

    def test_a_width_beyond_the_most_is_counted_apart(self) -> None:
        found = self.drawn(200, range(70, 200), {}, {})
        self.assertEqual((len(found.planted), found.unplanted), (120, 10))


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
        return self.reported(HEAD + text)

    def reported(self, text: str) -> dict:
        sample = self.commands.sample
        entries = [{"address": f"{address:#010x}", "origin": {"value": "game"}} for address in sample.functions.values()]
        (sample.map / "arm9/notes.json").write_text(json.dumps({"entries": entries}))
        for name, (_, content) in zip(("main.bin", "itcm.bin", "dtcm.bin"), sample.state.parts, strict=True):
            (self.commands.state.parent / name).write_bytes(content)
        sample.ours(text)
        return self.commands.planted("f", "--within", "3000")

    def _is_named(self, report: dict, *forms: str) -> None:
        self.assertEqual(report["verdict"], "PARTIAL", report["reasons"])
        for form in forms:
            self.assertTrue(any(form in each for each in report["reasons"]), (form, report["reasons"]))

    def test_a_cut_in_an_array_of_the_stack_is_never_proved(self) -> None:
        self._is_named(self.planted(body(STACKED % "u32"), body(STACKED % "u16")), "u16 becomes unsigned int")

    def test_a_cut_in_a_structure_that_a_helper_fills_is_never_proved(self) -> None:
        right, wrong = (FILLED % kind + body(HELD) for kind in ("u32", "u16"))
        self._is_named(self.planted(right, wrong), "u16 becomes unsigned int")

    def of_pair(self, pair: Pair, text: str) -> dict:
        self.commands.sample.original(f".type f, %function\nf:\n    {pair.original}\n    .ltorg", {"f": {"arguments": ["r0"]}})
        return self.reported(pair.text(text))

    def test_a_cut_held_in_a_structure_is_never_proved(self) -> None:
        wide = "u16 becomes unsigned int"
        forms = (wide,), (wide,), ("& 0xffff becomes nothing",), (f"4: {wide}", f"11: {wide}"), (wide, "(u16) becomes nothing"), (wide,), ("u32 kind : 16 becomes unsigned int kind",)
        for pair, named in zip((each for each in PAIRS if each.name.startswith("held cut")), forms, strict=True):
            with self.subTest(pair=pair.name):
                right, wrong = self.of_pair(pair, pair.right), self.of_pair(pair, pair.wrong)
                self._is_named(wrong, *named)
                self.assertEqual((right["verdict"], right["each"]["survived"], wrong["each"]["survived"]), ("equal", 0, len(named)), right["reasons"] + wrong["reasons"])

    def test_a_width_that_is_not_planted_forbids_equal(self) -> None:
        text = body(LOCAL % "u32")
        self.assertEqual(self.planted(text, text)["verdict"], "equal")
        with patch("bench.chosen.MOST_EACH", 0), patch.object(Mutants, "plan", return_value={}):
            wide = body("\treturn (u16)p->b == 14 || (u8)p->a == 3;\n")
            self._is_named(self.planted(wide, wide), "2 faults of a width are not planted")

    def test_a_cut_before_two_neighbours_leaves_no_survivor(self) -> None:
        for right in (SHORT % "u32" + body("\treturn is_kind(p->b / 10);\n"), body(LOCAL % "u32")):
            with self.subTest(text=right):
                self.assertEqual(self.planted(right, right)["verdict"], "equal")


if __name__ == "__main__":
    unittest.main()
