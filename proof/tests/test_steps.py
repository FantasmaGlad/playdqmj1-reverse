from __future__ import annotations

import random
import unittest
from unittest.mock import patch

from bench.parsed import file_of
from bench.systematic import Systematic
from tests.needs import bench_only

try:
    from bench import trials
    from bench.case import Case
    from bench.chosen import Planted
    from bench.joint import Joint
    from bench.trials import MOST_WITNESSES, Effort, Trials, refusal, witness_of
    from tests import test_systematic
    from tests.test_cuts import widths
    from tests.test_severed import body
except ModuleNotFoundError:
    test_systematic = None

HELD = "struct r { u16 low; };\nstruct q { struct r in; u8 kind; };\nstruct z { struct q *at; };\nextern struct q kept[4];\n"
NAMED = {"struct r", "struct q"}
TAKEN = "struct q { u16 kind; u16 more; };\nint take(const struct q *q);\n"
TAKES = "__attribute__((noipa)) int take(const struct q *q)\n{\n\treturn q->kind == 14 && q->more == 3;\n}\n"
GIVES = "\tstruct q q;\n\n\tq.kind = p->h;\n\tq.more = p->n;\n\treturn take(&q);\n"
READ = "static u32 twice(const u16 *at)\n{\n\treturn *at * 2u + 1;\n}\n"
READS = "\tu16 k = %s;\n\n\treturn twice(&k) + twice(&p->n);\n"
AIMED = "static u32 tested(const struct s *p, %s k)\n{\n\treturn k == 1437 ? p->c : 0;\n}\nstatic u32 of_one(const struct s *p, u32 (*of)(const struct s *, %s))\n{\n\treturn of(p, %s);\n}\n"
AIMS = "\treturn of_one(p, tested);\n"


def fields_of(inside: str, before: str = "", game: tuple[str, ...] = ("take", "kept"), given: str = "void") -> set[str]:
    text = f"{HELD}{before}void f({given})\n{{\n\tstruct q q;\n\n{inside}}}\n"
    own = tuple(name for name in ("f", "g") if f" {name}(" in text)
    return {each.function for each in Systematic([file_of("a.c", text)], own, "f", random.Random(1), game).faults() if each.is_width}


class Contracts(unittest.TestCase):
    def test_a_structure_given_to_the_game_keeps_its_fields(self) -> None:
        for inside in ("\ttake(&q);\n", "\ttake(1, (void *)&q);\n", "\ttake(q);\n", "\tstruct q *at = &q;\n\n\ttake(at);\n", "\tstruct z z = { &q };\n\n\ttake(z.at);\n"):
            self.assertEqual(fields_of(inside), set(), inside)

    def test_a_structure_that_the_game_copies_keeps_its_fields(self) -> None:
        for inside in ("\tq = kept[2];\n", "\tstruct q o = *(kept + 1);\n", "\tkept[1] = q;\n", "\tq = take(3);\n"):
            self.assertEqual(fields_of(inside), set(), inside)
        self.assertEqual(fields_of("\tq = *at;\n", given="const struct q *at"), set())

    def test_only_the_part_that_is_given_is_kept(self) -> None:
        self.assertEqual(fields_of("\ttake(&q.in);\n"), {"struct q"})

    def test_a_structure_that_no_call_and_no_copy_gives_is_widened(self) -> None:
        for inside in ("", "\ttake(q.kind);\n", "\tq.kind = kept[1].kind;\n", "\tother(&q);\n", "\tstruct q o = q;\n", "\tconst struct q *at = &kept[1];\n", "\tif (q.kind == kept[1].kind)\n\t\ttake(1);\n"):
            self.assertEqual(fields_of(inside), NAMED, inside)

    def test_the_size_that_it_must_have_keeps_no_field(self) -> None:
        self.assertEqual(fields_of("", '_Static_assert(sizeof(struct q) == 4, "q");\n'), NAMED)

    def test_a_helper_that_gives_it_to_the_game_keeps_its_fields(self) -> None:
        helper = "static void g(struct q *at)\n{\n\t%s(at);\n}\n"
        self.assertEqual(fields_of("\tg(&q);\n", helper % "take"), set())
        self.assertEqual(fields_of("\tg(&q);\n", helper % "other"), NAMED)


class Handed(unittest.TestCase):
    def test_the_conversion_comes_back_where_a_pointer_calls(self) -> None:
        text = AIMED % ("u16", "u16", "p->b / 10") + "int f(const struct s *p)\n{\n" + AIMS + "}\n"
        found = Systematic([file_of("a.c", text)], ("f", "tested", "of_one"), "f", random.Random(1)).faults()
        width = next(each for each in found if each.is_width and each.function == "tested")
        self.assertEqual([edit[2] for _, edit in width.restored], ["(u16)(", ")"])
        self.assertEqual({text[slice(*edit[:2])] for _, edit in width.places}, {"u16"})
        self.assertEqual(len(width.places), 2)
        low, high = (edit[0] for _, edit in width.restored)
        self.assertEqual(text[low:high], "p->b / 10")


@bench_only
class Steps(unittest.TestCase):
    def test_a_witness_is_read_back(self) -> None:
        case = Case((1, 2, 3, 4), (5,), (6, 7), (bytes(range(224, 256)),) * 4, (8,) * 8, 9, True, False, ((16, 2, 4),), {3: ((16, 1, 2),), 1: ()})
        for through in (False, True):
            self.assertEqual(witness_of(refusal(through, case)), (through, case))
        for told in ("refused", "survived 12"):
            self.assertIsNone(witness_of(told))

    def test_the_last_witnesses_are_kept_once(self) -> None:
        held = Trials(lambda _: None, lambda _: None, trials.STEP)
        cases = [Case((rank, 0, 0, 0), (), (0,), (bytes(32),) * 4, (0,) * 8, 0) for rank in range(MOST_WITNESSES + 2)]
        for case in (*cases, cases[-1]):
            held.learn(refusal(False, case))
        self.assertEqual([case.registers[0] for _, case in held.witnesses], list(range(MOST_WITNESSES + 1, 1, -1)))

    def test_what_the_whole_plan_refuses_is_taken_apart_again(self) -> None:
        known, learnt, replayed = {}, [], []

        def play(work: object, batch: list[Planted]) -> dict[int, str]:
            known.update({each.rank: work(each) for each in batch if each.rank not in known})
            return {}

        def ranks(planted: Planted) -> list[int]:
            return sorted(each.start for each in planted.faults)

        def judge(planted: Planted) -> str:
            return "refused [1]" if learnt and 5 in ranks(planted) else "survived"

        def replay(planted: Planted) -> str:
            replayed.append(ranks(planted))
            return judge(planted)

        joint = Joint("f", play, known, lambda planted: f"open {ranks(planted)}", judge, set(), set(), learnt.append, replay)
        kept = joint.grown([], widths(8))
        self.assertEqual(len(kept), 8)
        joint.refuse(kept, "refused [0]")
        kept = joint.grown([], kept)
        self.assertEqual([each.start for each in kept], [0, 1, 2, 3, 4, 6, 7])
        self.assertEqual([each.start for each in joint.left], [5])
        self.assertEqual((learnt[0], set(learnt[1:]), replayed), ("refused [0]", {"refused [1]"}, []))
        joint.refuse(kept[:1], "refused [2]")
        joint.met(kept[1:])
        joint.met(kept)
        self.assertEqual(replayed, [[0, 1, 2, 3, 4, 6, 7]])


@bench_only
class Judged(unittest.TestCase):
    def setUp(self) -> None:
        self.survivors = test_systematic.Survivors()
        self.survivors.setUp()
        self.addCleanup(self.survivors.doCleanups)

    def reasons(self, right: str, text: str) -> list[str]:
        report = self.survivors.planted(right, text)
        self.assertEqual(report["verdict"], "PARTIAL" if report["reasons"] else "equal")
        return report["reasons"]

    def test_the_whole_plan_refuses_what_a_short_one_does_not(self) -> None:
        text = body("\tu16 k = p->b;\n\n\treturn k == 40000;\n")
        whole = trials.searched

        def blind(judge: object, name: str, changed: object, effort: Effort) -> str:
            return "survived" if effort is trials.STEP else whole(judge, name, changed, effort)

        with patch("bench.trials.searched", blind), patch("bench.mutants.searched", blind):
            self.assertEqual(self.reasons(text, text), [])

    def test_a_structure_given_to_the_game_has_no_width(self) -> None:
        given = TAKEN + body(GIVES)
        self.assertEqual(self.reasons(TAKEN + TAKES + body(GIVES), given), [])

    def test_the_address_of_a_value_that_fits_is_set_aside(self) -> None:
        text = READ + body(READS % "p->h")
        self.assertEqual(self.reasons(text, text), [])

    def test_the_address_of_a_value_that_is_cut_is_named(self) -> None:
        text = READ + body(READS % "p->b / 10")
        reasons = self.reasons(text, text)
        self.assertTrue(any(each.endswith("u16 becomes unsigned int: does not compile") for each in reasons), reasons)

    def test_a_parameter_is_widened_with_the_pointer_that_gives_its_helper(self) -> None:
        text = AIMED % ("u16", "u16", "p->h") + body(AIMS)
        self.assertEqual(self.reasons(text, text), [])
        right, wrong = (AIMED % (kind, kind, "p->b / 10") + body(AIMS) for kind in ("u32", "u16"))
        reasons = self.reasons(right, wrong)
        self.assertTrue(any(each.endswith("u16 becomes unsigned int") for each in reasons), reasons)
        self.assertFalse([each for each in reasons if "does not compile" in each], reasons)


if __name__ == "__main__":
    unittest.main()
