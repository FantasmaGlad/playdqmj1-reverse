from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bench.parsed import file_of
from bench.source import Fault
from tests.needs import bench_only
from tests.test_systematic import planted_in

try:
    from bench.chosen import Planted
    from bench.errors import Refused
    from bench.joint import Joint, Lesser, texts_of, why_not_c
    from bench.storm import Strict
    from bench.widest import Widest
    from tests import test_systematic
    from tests.test_severed import body
except ModuleNotFoundError:
    test_systematic = None

FILL = "struct q { u32 kind; u32 left; };\n%sstatic void fill(struct q *q, const struct s *p)\n{\n%s\tq->left = p->c;\n}\n"
TEST = "\tstruct q q;\n\n\tfill(&q, p);\n\tif (q.kind == 1437)\n\t\treturn q.left;\n\treturn 0;\n"
UNKNOWN = "are kept by no type and no mask that is known here"


def filled(statement: str, before: str = "") -> str:
    return FILL % (before, statement) + body(TEST)


def restored_in(text: str) -> list[str]:
    found = [each for each in planted_in(text, ("f", "g")) if each.is_width]
    return [texts_of((*each.places, *each.restored), lambda _: text)[next(iter(texts_of(each.places, lambda _: text)))] for each in found if each.restored]


@bench_only
class Restorations(unittest.TestCase):
    def test_the_conversion_comes_back_at_each_place_that_writes(self) -> None:
        for before, after in (
            ("static u16 g(int n)\n{\n\treturn n;\n}\nvoid f(int n)\n{\n\th(g(n), g(1));\n}\n", "static unsigned int g(int n)\n{\n\treturn n;\n}\nvoid f(int n)\n{\n\th((u16)g(n), (u16)g(1));\n}\n"),
            ("void f(int n)\n{\n\tu8 k = n + 1;\n\n\tk = h(n, 2);\n\th(k);\n}\n", "void f(int n)\n{\n\tunsigned int k = (u8)(n + 1);\n\n\tk = (u8)(h(n, 2));\n\th(k);\n}\n"),
            ("static int g(int a, u8 k)\n{\n\treturn k;\n}\nvoid f(int n)\n{\n\tg(1, n + 1);\n}\n", "static int g(int a, unsigned int k)\n{\n\treturn k;\n}\nvoid f(int n)\n{\n\tg(1, (u8)(n + 1));\n}\n"),
            ("struct q { u16 k; };\nvoid f(int n)\n{\n\tstruct q q;\n\n\tq.k = n;\n}\n", "struct q { unsigned int k; };\nvoid f(int n)\n{\n\tstruct q q;\n\n\tq.k = (u16)(n);\n}\n"),
        ):
            self.assertEqual(restored_in(before), [after])

    def test_a_value_that_is_written_otherwise_is_not_restored(self) -> None:
        for inside in ("u8 k = n;\n\n\tk++;", "u8 k = n;\n\n\tk += n;", "u8 k = n;\n\n\th(&k);", "u8 k = n, j = n;", "struct q q;\n\n\tq.k = n;\n\tq.k |= 1;", "struct q q = { n };", "struct q q;\n\n\tq.k = n;\n\th(&q.k);"):
            text = f"struct q {{ u16 k; }};\nvoid f(int n)\n{{\n\t{inside}\n}}\n"
            self.assertEqual(restored_in(text), [], inside)

    def test_a_helper_that_is_given_is_widened_with_each_pointer(self) -> None:
        text = "typedef %s (*of_fn)(int n);\nstatic %s g(int n)\n{\n\treturn n;\n}\nvoid f(int n)\n{\n\tof_fn of = g;\n\t%s (*apart)(int n) = g;\n}\n"
        found = next(each for each in planted_in(text % (("u16",) * 3), ("f", "g")) if each.function == "g")
        self.assertEqual(list(texts_of(found.places, lambda _: text % (("u16",) * 3)).values()), [text % (("unsigned int",) * 3)])
        self.assertEqual(list(texts_of(next(found.turned()).places, lambda _: text % (("u16",) * 3)).values()), [text % (("int",) * 3)])

    def test_a_named_type_an_enumeration_and_bits_are_narrow(self) -> None:
        text = "typedef u16 small;\nenum e { A };\nstruct q { u32 k : 16; u32 w; };\nvoid f(void)\n{\n\tsmall n;\n\tenum e e;\n\tstruct q q;\n}\n"
        self.assertEqual({each.shown for each in planted_in(text)}, {"small becomes unsigned int", "enum e becomes unsigned int", "u32 k : 16 becomes unsigned int k"})

    def test_the_widest_form_keeps_no_narrow_type(self) -> None:
        text = "typedef unsigned short u16;\nstruct s { u16 a : 3; signed char b; };\nvoid f(void)\n{\n\tconst u16 *at = g();\n}\n"
        wide = text.replace("unsigned short", "unsigned int").replace(" : 3", " ").replace("signed char", "int")
        widest = Widest([file_of("a.c", text)], {"a.c": [(0, 99)]}, {})
        self.assertEqual(list(widest.texts(False).values()), [wide])
        self.assertEqual(list(widest.texts(True).values()), [wide.replace("const u16 *", "const unsigned short *")])


def widths(count: int) -> list[Fault]:
    return [Fault("f", rank, rank + 1, "x", rank, str(rank), "a.c", is_width=True) for rank in range(count)]


@bench_only
class Together(unittest.TestCase):
    def joint(self, is_refused: object, is_c: object = lambda _: True) -> Joint:
        known: dict[int, str] = {}

        def play(work: object, batch: list[Planted]) -> dict[int, str]:
            known.update({each.rank: work(each) for each in batch})
            return {}

        def ranks(planted: Planted) -> set[int]:
            return {each.start for each in planted.faults}

        def sort(planted: Planted) -> str:
            return f"open {sorted(ranks(planted))}" if is_c(ranks(planted)) else "does not compile"

        return Joint("f", play, known, sort, lambda planted: "refused" if is_refused(ranks(planted)) else "survived 0", set(), set())

    def test_the_greatest_set_that_nothing_refuses_is_kept(self) -> None:
        joint = self.joint(lambda ranks: 5 in ranks or {2, 7} <= ranks)
        self.assertEqual([each.start for each in joint.grown([], widths(9))], [0, 1, 2, 3, 4, 6, 8])
        self.assertEqual({each.start: met for each, met in joint.left.items()}, {5: "refused", 7: "refused"})

    def test_a_width_that_is_no_c_is_left_apart(self) -> None:
        joint = self.joint(lambda _: False, lambda ranks: 3 not in ranks)
        self.assertEqual([each.start for each in joint.grown([], widths(5))], [0, 1, 2, 4])
        self.assertEqual(list(joint.left.values()), ["does not compile"])

    def test_only_the_widths_that_change_the_code_are_kept(self) -> None:
        def mark_of(places: object) -> str:
            return "changed" if {1, 4} <= {edit[0] for _, edit in places} else "ours"

        ranks, mark = Lesser(widths(6), mark_of).kept("ours")
        self.assertEqual(ranks, [1, 4])
        self.assertNotEqual(mark, Lesser(widths(6), mark_of).kept("others")[1])
        self.assertEqual(Lesser(widths(4), mark_of).kept("ours"), ([], "ours"))

    def test_a_width_is_given_to_a_callee_of_the_game_only(self) -> None:
        symbols = SimpleNamespace(by_name={"known": None})
        told = "a.c:1:2: error: passing argument 1 of '%s' from incompatible pointer type [-Wincompatible-pointer-types]\n"
        for text, met in ((told % "known", "given to a callee"), (told % "own", "does not compile"), (told % "known" + "a.c:3: error: other", "does not compile"), ("", "does not compile")):
            self.assertEqual(why_not_c(Refused("a.c", 0, text), symbols), met)


@bench_only
class Named(unittest.TestCase):
    def setUp(self) -> None:
        self.survivors = test_systematic.Survivors()
        self.survivors.setUp()
        self.addCleanup(self.survivors.doCleanups)

    def named(self, right: str, wrong: str, *forms: str) -> None:
        report = self.survivors.planted(right, right)
        self.assertEqual((report["verdict"], report["reasons"]), ("equal", []))
        report = self.survivors.planted(right, wrong)
        self.assertEqual(report["verdict"], "PARTIAL")
        for form in forms:
            self.assertTrue(any(form in each for each in report["reasons"]), (form, report["reasons"]))

    def unknown(self, statement: str, before: str = "", right: str = "\tq->kind = p->b / 10;\n") -> None:
        wrong = filled(statement, before)
        self.assertFalse([each for each in planted_in(wrong, ("f", "fill")) if each.is_width])
        self.named(filled(right), wrong, UNKNOWN)

    def test_a_remainder_is_a_cut(self) -> None:
        self.unknown("\tq->kind = p->b / 10 % 65536;\n")

    def test_two_shifts_are_a_cut(self) -> None:
        self.unknown("\tq->kind = p->b / 10 << 16 >> 16;\n")

    def test_a_pointer_to_the_low_half_is_a_cut(self) -> None:
        self.unknown("\tu32 k = p->b / 10;\n\n\tq->kind = *(const u16 *)&k;\n")

    def test_a_mask_in_a_macro_is_a_cut(self) -> None:
        self.unknown("\tq->kind = LOW(p->b / 10);\n", "#define LOW(x) ((x) & 0xffff)\n")

    def test_what_is_taken_away_is_a_cut(self) -> None:
        self.unknown("\tu32 k = p->b / 10;\n\n\tq->kind = k - k / 65536 * 65536;\n")

    def test_a_load_that_cuts_is_a_cut(self) -> None:
        self.unknown("\tq->kind = (p->b % 65536 ^ p->c) / 10;\n", right="\tq->kind = (p->b ^ p->c) / 10;\n")

    def test_a_width_refused_for_its_sign_is_no_proof(self) -> None:
        less = "\t%s k = p->b / 10;\n\n\treturn k - 5 < 0 || k == 1437;\n"
        right, wrong = (self.survivors.planted(body(less % "int"), body(less % kind)) for kind in ("int", "u16"))
        self.assertFalse([each for each in right["reasons"] if "int" in each], right["reasons"])
        self.assertEqual((wrong["verdict"], len([each for each in wrong["reasons"] if each.endswith(": u16 becomes int")])), ("PARTIAL", 1), wrong["reasons"])

    def test_an_array_given_to_a_helper_through_a_pointer_that_is_not_followed_is_named(self) -> None:
        text = "\t%s v[2];\n\t%s *at = v;\n\n\tat[0] = p->b / 10;\n\treturn v[0] == 1437;\n"
        report = self.survivors.planted(body(text % ("u32", "u32")), body(text % ("u16", "u16")))
        self.assertEqual(report["verdict"], "PARTIAL")
        self.assertTrue(any(each.endswith("u16 becomes unsigned int: does not compile") for each in report["reasons"]), report["reasons"])

    def is_judged(self, right: str, wrong: str) -> None:
        report = self.survivors.planted(right, wrong)
        self.assertEqual((report["verdict"], report["each"]["does not compile"]), ("PARTIAL", 0), report["reasons"])
        self.assertTrue(any(each.endswith("u16 becomes unsigned int") for each in report["reasons"]), report["reasons"])

    def test_the_size_that_a_structure_must_have_stops_no_width(self) -> None:
        sized = filled("\tq->kind = p->b / 10;\n").replace("u32 left; };", 'u32 left; };\n_Static_assert(sizeof(struct q) == 8, "q");')
        self.is_judged(filled("\tq->kind = p->b / 10;\n"), sized.replace("u32 kind;", "u16 kind; u16 more;"))

    def test_another_function_that_shares_the_helper_stops_no_width(self) -> None:
        text = "static void put(%s *v, u32 n)\n{\n\tv[0] = n / 10;\n}\n" + body("\t%s v[2];\n\n\tput(v, p->b);\n\treturn v[0] == 1437 ? p->c : 0;\n")
        other = "int other(u32 n);\nint other(u32 n)\n{\n\tu16 v[2];\n\n\tput(v, n);\n\treturn v[0];\n}\n"
        self.is_judged(filled("\tq->kind = p->b / 10;\n"), text % ("u16", "u16") + other)

    def test_what_the_sound_c_has_already_refuses_no_fault(self) -> None:
        text = "\treturn (p->b / 10 ^ 1437) == 0;\n"
        run = Strict.run

        def strange(strict: Strict, seconds: float, only: object = None) -> bool:
            is_over = run(strict, seconds, only)
            strict.found["variable+0x0", 0x02000000] = "of the sound C"
            return is_over

        with patch.object(Strict, "run", strange):
            report = self.survivors.planted(body(text), filled("\tu16 k = p->b / 10;\n\n\tq->kind = k;\n").replace("return q.left", "return 1"))
        self.assertTrue(any("u16 becomes unsigned int" in each for each in report["reasons"]), report["reasons"])


if __name__ == "__main__":
    unittest.main()
