from __future__ import annotations

import os
import random
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bench.parsed import file_of
from bench.source import Fault
from bench.systematic import Systematic
from tests.corpus import PAIRS
from tests.needs import bench_only

try:
    from bench import trials
    from bench.answers import parted
    from bench.case import Case
    from bench.chosen import Chosen, Planted
    from bench.cuts import Compiled, Cuts
    from bench.tree import _lines_in
    from tests import test_systematic
    from tests.test_cuts import restored_in
    from tests.test_severed import body
except ModuleNotFoundError:
    test_systematic = None

WIDTH, UNKNOWN = "u16 becomes unsigned int", "a narrow type that no rule knows here"
SEEN = "an object of the stack is seen through another type"
FORMS = (UNKNOWN,) * 4 + (WIDTH,) * 3 + (UNKNOWN,) + (SEEN,) * 3 + (WIDTH,) + (UNKNOWN,) * 2
TENTH = "\treturn k * 3 == 4311;\n"
LOCAL = "int f(const struct s *p)\n{\n\t%s = p->b / 10;\n\n" + TENTH + "}\n"
SETS = "#define SET_TO(to, from) ((to) = (from))\n%s" + body("\t%s k = 0;\n\n\tSET_TO(k, p->b / 10);\n" + TENTH)


def unknown(text: str, *functions: str) -> list[str]:
    return Systematic([file_of("a.c", text)], functions or ("f",), "f", random.Random(1)).wider.unknown


class Inventory(unittest.TestCase):
    def named(self, inside: str, before: str = "") -> list[str]:
        return unknown(f"{before}void f(int n)\n{{\n{inside}}}\n")

    def test_a_form_that_nothing_knows_is_named_with_its_line(self) -> None:
        self.assertEqual(self.named("\tint k;\n\n\tk = (u16){ n };\n"), [f"a.c:5: u16 ) {{ n }} ;: {UNKNOWN}"])
        for inside in ("\tunsigned k __attribute__((mode(HI))) = n;\n", "\t_BitInt(16) k = n;\n", "\t__auto_type k = n;\n", "\tu16 k __attribute__((aligned(4))) = n;\n", "\tu16 (*of)(int) = h;\n", "\tstatic u16 k;\n"):
            self.assertEqual(len(self.named(inside)), 1, inside)

    def test_a_macro_and_a_typedef_count_at_each_use(self) -> None:
        self.assertEqual(len(self.named("\th(HALF(n));\n\th(HALF(n));\n", "#define SHORT u16\n#define HALF(x) \\\n\t((SHORT)(x))\n")), 2)
        self.assertEqual(len(self.named("\tother k = n;\n\tother j = n;\n", "typedef u16 one;\ntypedef one other;\n")), 2)
        self.assertEqual(self.named("\th(n);\n", "#define HALF(x) ((u16)(x))\ntypedef u16 one;\ntypedef one other;\n"), [])

    def test_a_type_without_a_name_is_opened(self) -> None:
        for before in ("typedef struct { u16 k; } q_t;\n", "typedef enum { A, B } q_t;\n", "typedef struct { struct { u16 k; } in; } q_t;\n"):
            self.assertEqual(len(self.named("\tq_t q;\n", before)), 1, before)
            self.assertEqual(self.named("\tq_t *q = h();\n", before), [], before)

    def test_a_structure_that_is_held_is_opened(self) -> None:
        for made in ("struct __attribute__((packed)) q { u16 k; };\n", "struct q { u16 k __attribute__((aligned(4))); };\n", "struct q { u16 *at, k; };\n", "struct r { u16 *at, k; };\nstruct q { struct r in; };\n"):
            self.assertEqual(len(self.named("\tstruct q q;\n", made)), 1, made)
            self.assertEqual(self.named("\tstruct q *q = h();\n", made), [], made)

    def test_a_variable_of_the_file_is_read_where_it_is_used(self) -> None:
        self.assertEqual(len(self.named("\tkept = n;\n", "static u16 kept;\n")), 1)
        for before in ("static u16 kept;\n", "static const u16 kept = 3;\n"):
            self.assertEqual(self.named("\th(kept);\n" if "const" in before else "\th(n);\n", before), [], before)

    def test_what_a_rule_knows_is_not_named(self) -> None:
        known = ("\tu16 k = n;\n", "\th((u16)n, sizeof(u16));\n", "\tconst u16 *at = h(), *to = at;\n", "\tstatic const u16 t[2] = { 1, 2 };\n", "\tbool k = n;\n", "\th(q->u16_of, *(const u16 *)n);\n", "\tstruct q { u16 k; } q;\n", "\th(KEYS);\n", "\tconst u8 (*at)[4] = h();\n")
        for inside in known:
            self.assertEqual(self.named(inside, "#define KEYS (*(const volatile u16 *)0x04000130)\n"), [], inside)
        self.assertEqual(len(self.named("\th(LOW(n));\n", "#define LOW(x) (*(const u16 *)&(x))\n")), 1)
        self.assertEqual(unknown("u16 f(u16 n)\n{\n\treturn n;\n}\n"), [])


class Views(unittest.TestCase):
    BEFORE = "struct r { u32 low; };\nstruct q { u32 k; struct r in; u32 v[2]; void *any; u32 *at; };\ntypedef u32 *words;\n#define HALF(x) (*(halves)(x))\ntypedef const u16 *halves;\nstatic void g(%s)\n{\n}\nvoid f(struct q *p, int n)\n{\n\tu32 k = n;\n\tu32 v[2];\n\tstruct q q;\n\n"

    def named(self, inside: str, given: str = "u32 *at") -> list[str]:
        return unknown(self.BEFORE % given + f"{inside}}}\n", "f", "g")

    def test_an_object_of_the_stack_seen_through_another_type_is_named(self) -> None:
        for inside in (
            "\th((void *)&k);\n", "\th(*(words)&k);\n", "\th(((struct r *)&k)->low);\n", "\th((int *)(&k));\n", "\th((const void *)v);\n", "\th((u32)&k);\n", "\th((int *)&n);\n",
            "\th((struct r *)&q.k);\n", "\th((struct r *)&q.v[1]);\n", "\th((struct r *)q.v);\n", "\tvoid *at = &k;\n", "\tvoid *at;\n\n\tat = v;\n", "\twords at = &k;\n",
            "\tq.any = &k;\n", "\tu32 *at = &k;\n\n\th((const void *)at);\n", "\treturn (void *)&k;\n",
        ):
            told = self.named(inside)
            self.assertEqual([SEEN in each for each in told], [True], (inside, told))
        for inside in ("\tg(&k);\n", "\tg(v);\n", "\tg(&q.k);\n", "\tg(q.v);\n"):
            self.assertEqual([len(self.named(inside, given)) for given in ("u32 *at", "void *at", "const struct r *at")], [0, 1, 1], inside)
        self.assertEqual(len(self.named("\th(HALF(&k));\n")), 1)

    def test_the_memory_of_the_game_and_the_same_type_are_not_named(self) -> None:
        for inside in (
            "\th((void *)p, (void *)&p->k, (words)&kept, *(const u16 *)p->at);\n", "\tu32 *at = &k, *to = v;\n", "\tstruct q *at = &q;\n", "\tstruct r *at = &q.in;\n",
            "\tq.at = &k;\n", "\th(&k, v, (n) & k, n & k, v[0] & k);\n", "\tif (n) h(&k);\n", "\th((u32)k, (u32)q.k, (u32)v[1]);\n", "\tstruct { u32 k[2]; } o;\n\n\th((u32)(q.k), n ? (n) : q.k);\n",
        ):
            self.assertEqual(self.named(inside), [], inside)

    def test_a_word_that_takes_its_type_elsewhere_is_named(self) -> None:
        for inside in ("\ttypeof(p->k) j = n;\n", "\tauto j = n;\n", "\th(_Generic(n, int: 1));\n", "\t__typeof__(k) j = n;\n"):
            self.assertTrue(self.named(inside), inside)


@bench_only
class Written(unittest.TestCase):
    def test_only_a_plain_write_and_a_known_read_are_followed(self) -> None:
        text = "struct q {{ u16 k; u16 v[2]; }};\n#define SET(to, n) ((to) = (n))\n#define SET_V(q, n) ((q).v[1] = (n))\nvoid f(struct q *q, int n)\n{{\n\tu8 j = n;\n\tstruct q o;\n\n{inside}}}\n"
        for inside, count in {
            "\th(j + 1, n & j, (j), n ? j : 2);\n\tif (j)\n\t\treturn;\n": 1, "\t(j) = n;\n": 0, "\tif (n)\n\t\t(j) = n;\n": 0, "\th(&(j));\n": 0, "\tif (j)\n\t\tn = 1;\n": 1, "\tn = j = 3;\n": 1, "\tSET(j, n);\n": 0, "\t(j) += n;\n": 0,
            "\t((j))++;\n": 0, "\t__asm__(\"\" : \"+r\"(j));\n": 0, "\th(&j);\n": 0, "\treturn &j;\n": 0,
        }.items():
            self.assertEqual(sum("(u8)(" in each for each in restored_in(text.format(inside=inside))), count, inside)
        for inside, count in {"\to.v[1] = n;\n": 1, "\to.v[1] = n;\n\t*(o.v + 1) = n;\n": 0, "\to.v[1] = n;\n\th(o.v);\n": 0, "\to.v[1] = n;\n\tSET_V(o, n);\n": 0, "\to.v[1] = n;\n\t__builtin_memset(&o, n, 8);\n": 0}.items():
            self.assertEqual(sum("(u16)(" in each for each in restored_in(text.format(inside=inside))), count, inside)

    def test_a_list_that_writes_the_field_is_not_restored(self) -> None:
        text = "struct q { u16 k; };\nvoid f(int n)\n{\n\tstruct q q = { %s };\n\n\tq.k = n;\n}\n"
        self.assertEqual([len(restored_in(text % each)) for each in ("0", ".k = n", "n")], [1, 1, 0])

    def test_a_helper_that_a_macro_calls_is_not_restored(self) -> None:
        text = "%sstatic u16 g(u8 n)\n{\n\treturn n;\n}\nvoid f(int n)\n{\n\th(g(n), G(n));\n}\n"
        self.assertEqual([len(restored_in(text % each)) for each in ("", "#define G(x) g(x)\n")], [2, 0])


@bench_only
class Seen(unittest.TestCase):
    def test_the_line_of_a_file_that_was_copied_is_found(self) -> None:
        listing = "00000000 <f>:\n/tmp/proof-1/game/ours.c:7 (discriminator 2)\n   4:\tbx lr\n"
        self.assertEqual(dict(_lines_in(listing, {"game/ours.c", "ours.c"})), {("f", 4): ("game/ours.c", 7)})

    def test_what_only_the_real_callees_refuse_is_refused(self) -> None:
        case = Case((1, 0, 0, 0), (), (0,), (bytes(32),) * 4, (0,) * 8, 0)

        def search(subject: object, *_: object, **__: object) -> object:
            found = SimpleNamespace(differences=[("differs", case)] if subject.through else [], pool=[], valid=0, tried=0, work=0)
            return SimpleNamespace(run=lambda _: found)

        judge = SimpleNamespace(bench=SimpleNamespace(bounds=SimpleNamespace(strict={})), state=None)
        strict = SimpleNamespace(run=lambda _: True, found={}, played=0)
        with patch("bench.trials.Subject", lambda _bench, _name, _state, through, _unit=None: SimpleNamespace(through=through, work=0)), patch("bench.trials.Search", search), patch("bench.trials.Strict", return_value=strict):
            self.assertEqual(trials.witness_of(parted(trials.searched(judge, "f", None, trials.STEP))[0]), (True, case))

    def test_a_width_that_only_the_others_refuse_is_named(self) -> None:
        known, faults = {}, [Fault("f", rank, rank + 1, "x", rank, str(rank), "a.c", is_width=True) for rank in range(2)]

        def play(work: object, batch: list[Planted]) -> dict[int, str]:
            known.update({each.rank: work(each) for each in batch if each.rank not in known})
            return {}

        def judge(planted: Planted) -> str:
            return "refused" if len(planted.faults) > 1 else "survived"

        compiled = SimpleNamespace(ours=lambda _: "ours", sorted_out=lambda planted: f"open {[each.start for each in planted.faults]}", lessened=lambda _: "kept 0")
        plans = SimpleNamespace(step=judge, whole=judge, replay=None, learn=lambda _: None)
        places = [Planted("f", rank, fault) for rank, fault in enumerate(faults)]
        known.update({0: "open [0]", 1: "open [1]", 2: "survived [0]", 3: "survived [1]"})
        cuts = Cuts("f", compiled, plans, play, known)
        cuts.run(places, Chosen(planted=[Planted("f", each.rank + 2, each.fault) for each in places]), 2, SimpleNamespace(told=lambda _: "[]"))
        self.assertEqual(cuts.named, [("[1]", "a.c:1: 1")])


@bench_only
class Judged(unittest.TestCase):
    def setUp(self) -> None:
        self.survivors = test_systematic.Survivors()
        self.survivors.setUp()
        self.addCleanup(self.survivors.doCleanups)

    def test_each_cut_that_a_structure_hides_is_named(self) -> None:
        self.are_named(0)

    def test_each_cut_that_is_written_otherwise_is_named(self) -> None:
        self.are_named(1)

    def test_each_cut_that_a_conversion_hides_is_named(self) -> None:
        self.are_named(2)

    def test_each_cut_that_a_view_or_a_condition_hides_is_named(self) -> None:
        self.are_named(3)

    def are_named(self, part: int) -> None:
        pairs = list(zip((each for each in PAIRS if each.name.startswith("unknown cut")), FORMS, strict=True))
        for pair, form in (pairs[:4], pairs[4:7], pairs[7:10], pairs[10:])[part]:
            with self.subTest(pair=pair.name):
                right, wrong = (self.survivors.of_pair(pair, text) for text in (pair.right, pair.wrong))
                self.assertEqual((wrong["verdict"], any(form in each for each in wrong["reasons"])), ("PARTIAL", True), wrong["reasons"])
                self.assertFalse([each for each in right["reasons"] if any(form in each for form in FORMS)], right["reasons"])

    def test_a_cut_that_a_case_may_show_is_named_as_well(self) -> None:
        for right, wrong, form in (
            (LOCAL % "u32 k", "typedef u16 id_t;\ntypedef id_t other_t;\n" + LOCAL % "other_t k", UNKNOWN),
            (LOCAL % "u32 k", "typedef enum { NONE, LAST = 300 } kind_t;\n" + LOCAL % "kind_t k", UNKNOWN),
            (SETS % ("", "u32"), SETS % ("", "u16"), WIDTH),
        ):
            with self.subTest(wrong=wrong):
                report = self.survivors.planted(right, wrong)
                self.assertTrue(any(form in each for each in report["reasons"]), report["reasons"])

    def test_a_search_together_that_dies_is_told(self) -> None:
        text = body("\tu16 k = p->b / 10;\n\n" + TENTH)
        with patch.object(Compiled, "lessened", lambda *_: os._exit(3)):
            report = self.survivors.planted(text.replace("u16", "u32"), text)
        self.assertIn("survived: widths together: crashed, the process ended with code 3", report["reasons"])


if __name__ == "__main__":
    unittest.main()
