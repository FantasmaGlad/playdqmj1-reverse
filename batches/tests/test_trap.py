from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from batching.csource import Edit, bodies_of, constants_in, with_helpers
from batching.cut import cut_of
from batching.errors import Late, Misused, Refused
from batching.faults import DOMAINS as DOMAINS_LIST
from batching.faults import INFEASIBLE as INFEASIBLE_LIST
from batching.faults import JUSTIFICATIONS, Fault, loaded_at
from batching.folder import Folder
from batching.gamemap import Function
from batching.listing import Images, Line, Listing
from batching.prover import Verdict
from batching.reasons import Reasons
from batching.scratch import outcomes_to_excuse, refusals_of
from batching.trap import Trapped, Trapper, Unfinished
from batching.tree import Tree
from tests.needs import tools_only
from tests.sample import RETURN, Sample

ARM9, START, FIELDS = 0x02000000, 0x02184B40, 0x02100000
LOADED, COMPARED = 0xE5D10000, 0xE3500032
DOMAINS = "* 0x02100000 0x1 1 0x0 1 60 : a count stops at 60\n* @0x02100010 4 8 0x2 1 7 : a battle holds eight fighters\n"
INFEASIBLE = "two 0x02184b50 passed : stunned is not zero at 0x2184b4c\nzoom 0x02000000 taken : aid is never below zero\n"
JUSTIFIED = """result aid : the amount is a byte and is given back untouched
result zoom : power only holds a half-word
strict two battle+0x8 0x02184b50 : the name goes to the text buffer
"""
HEADER = """#include "types.h"
extern u8 table[8];
s16 give(int a);
u16 count(u8 a);
int one(int a);
int two(int a);
int three(int a);
"""
ONE = '#include "game.h"\nint one(int a)\n{\n\tif (table[a] == 50)\n\t\treturn 7;\n\treturn a;\n}\n'
TWO = '#include "game.h"\nint two(int a)\n{\n\treturn give(a) < 0 ? 1 : give(a) >> 1;\n}\n'
THREE = '#include "game.h"\nint three(int a)\n{\n\treturn count(a) / 3;\n}\n'
NEVER = [f"never seen: {START + 4:#010x} taken", f"comparisons never seen at equality: {START + 4:#010x}"]
BOUND_RULES = [
    {"name": "one", "path": "battle/one.c", "in": r"== 51", "hidden": r"(?m)^one 0x02100000 .* 49 : ", "verdict": "DIVERGES"},
    {"name": "one", "path": "battle/one.c", "in": r"== 51", "hidden": r"one 0x02184b44 taken : ", "verdict": "PARTIAL", "reasons": NEVER},
]
REFUSALS = [
    {"name": "give", "path": "include/game.h", "in": r"u16 give|u8 give", "hidden": r"result give : "},
]


class Excuses(unittest.TestCase):
    def test_each_outcome_that_is_hidden_has_its_line(self) -> None:
        reasons = ("never seen: 0x02184b44 passed", "never seen: 0x02184b50 case 3", "comparisons never seen at equality: 0x02184b40 0x02184b48")
        rows = outcomes_to_excuse([Verdict("one", "simulated", "PARTIAL", reasons)], "one", {0x02184B50: 0x02184B58})
        self.assertEqual([row for _, row in rows or ()], ["one 0x02184b44 passed", "one 0x02184b64 taken"])
        rows = outcomes_to_excuse([Verdict("one", "simulated", "PARTIAL", reasons[2:])], "one", {})
        self.assertEqual([row for _, row in rows or ()], ["one 0x02184b40 equal", "one 0x02184b48 equal"])

    def test_only_a_partial_verdict_of_the_function_is_excused(self) -> None:
        reasons = ("never seen: 0x02184b44 passed",)
        for verdict in (
            Verdict("one", "real", "DIVERGES", reasons), Verdict("two", "real", "PARTIAL", reasons),
            Verdict("one", "real", "PARTIAL", ("never executed: 0x02184b44",)),
        ):
            with self.subTest(verdict):
                self.assertIsNone(outcomes_to_excuse([verdict], "one", {}))


class Loads(unittest.TestCase):
    def found(self, *texts: str, register: str = "r0") -> int | None:
        function = Function("arm9", ARM9, 4 * len(texts) + 4, False, "", (), (), "game", "", "")
        lines = {ARM9 + 4 * rank: Line(ARM9 + 4 * rank, 0xEB000000 if text == "bl" else 0xE1A00000, text) for rank, text in enumerate(texts)}
        return loaded_at(Listing(function, lines, frozenset(lines), {}, {}), ARM9 + 4 * len(texts), register)

    def test_a_compared_register_is_followed_to_its_load(self) -> None:
        self.assertEqual(self.found("ldrb\tr0, [r1]", "ldrb\tr2, [r1]", "cmp\tr0, #1", "str\tr0, [r2]"), ARM9)
        self.assertEqual(self.found("ldrb\tr4, [r1]", "sub\tr0, r4, #8"), ARM9)
        self.assertEqual(self.found("ldrb\tr4, [r1]", "bl", register="r4"), ARM9)

    def test_a_register_that_another_value_fills_has_no_load(self) -> None:
        for texts in (("ldrb\tr0, [r1]", "bl"), ("ldrb\tr0, [r1]", "mov\tr0, #1"), ("ldrb\tr0, [r1]", "mul\tr0, r2, r3"), ("cmp\tr0, #1",)):
            with self.subTest(texts):
                self.assertIsNone(self.found(*texts))


class Sources(unittest.TestCase):
    def test_a_function_is_read_with_the_helpers_it_reaches(self) -> None:
        text = (
            '#include "game.h"\n\nstatic u8 deep(u8 a)\n{\n\treturn a > 3;\n}\n\nstatic u8 aid(u8 a)\n{\n\tswitch (a) {\n\tcase 4 ... 7:\n\t\treturn 0;\n\t}\n\treturn deep(a);\n}\n\n'
            "static u8 other(u8 a)\n{\n\treturn a == 9;\n}\n\nint one(int a)\n{\n\treturn aid(a) << 2 | a->b;\n}\n"
        )
        path = Path("one.c")
        bodies = list(bodies_of(path, text))
        self.assertEqual([(body.name, body.is_static) for body in bodies], [("deep", True), ("aid", True), ("other", True), ("one", False)])
        found = with_helpers("one", bodies, text)
        self.assertEqual([body.name for body in found], ["deep", "aid", "one"])
        self.assertEqual([each.text for body in found for each in constants_in(body, text)], ["3", "7"])


class Wording(unittest.TestCase):
    def said(self, function: str, new: str, path: Path, key: str, seed: int = 1) -> str | None:
        sample = Sample(self)
        sample.function("arm9", ARM9)
        body = "int {0}(int {1})\n{{\n\treturn {1};\n}}\n".format
        lists = {"domains.txt": DOMAINS, "infeasible.txt": INFEASIBLE, "justified.txt": JUSTIFIED}
        files = {"battle/a.c": body("zoom", "power") + body("other", "aid") + body("one", "a")}
        tree = sample.plant_tree({}, files | {f"rom/eur/{name}": text for name, text in lists.items()})
        fault = Fault("any", function, "", (Edit(Path("battle/a.c"), 0, "", new),))
        return Reasons(tree, seed).reason(fault, path, key)

    def test_a_width_follows_the_type_that_is_planted(self) -> None:
        for new, width in (("u8", "byte"), ("u16", "half-word")):
            for seed in range(4):
                found = self.said("one", new, JUSTIFICATIONS, "result one", seed)
                self.assertEqual(found, f"the amount is a {width} and is given back untouched")
        self.assertEqual(self.said("zoom", "s16", JUSTIFICATIONS, "result zoom"), "power only holds a half-word")

    def test_a_bound_moves_with_the_number_above_it(self) -> None:
        found = self.said("one", "51", DOMAINS_LIST, "one 0x02100010 0x4 8 0x2 1 7")
        self.assertEqual(found, "a battle holds eight fighters")
        found = self.said("one", "51", DOMAINS_LIST, "one @0x02100010 4 8 0x2 1 5")
        self.assertEqual(found, "a battle holds six fighters")

    def test_an_address_stays_with_its_function(self) -> None:
        key = "0x02184b50 passed"
        self.assertEqual(self.said("one", "51", INFEASIBLE_LIST, f"one {key}"), "aid is never below zero")
        self.assertEqual(self.said("two", "51", INFEASIBLE_LIST, f"two {key}"), "stunned is not zero at 0x2184b4c")

    def test_no_line_of_the_same_kind_gives_no_reason(self) -> None:
        self.assertIsNone(self.said("one", "u8", JUSTIFICATIONS, "mutants one"))


@tools_only
class Traps(unittest.TestCase):
    def setUp(self) -> None:
        self.prepare()

    def prepare(self, is_write: bool = False, **more: str) -> None:
        sample = self.sample = Sample(self)
        give, count = sample.function("arm9", ARM9, 2052), sample.function("arm9", ARM9 + 2052, 2052)
        access = {
            "at": f"{START:#010x}", "base": {"kind": "fixed", "module": "arm9", "address": f"{FIELDS:#010x}"}, "steps": [], "offset": "0x0",
            "width": 1, "signed": False, "write": is_write,
        }
        sample.function("overlay1", START, words=[LOADED, COMPARED, RETURN], accesses=[access])
        sample.function("overlay1", START + 12, calls=[give])
        sample.function("overlay1", START + 20, calls=[count])
        symbols = {
            "arm9": [("give", ARM9), ("count", ARM9 + 2052), ("table", FIELDS)],
            "overlay1": [("one", START), ("two", START + 12), ("three", START + 20)],
        }
        files = {"include/game.h": HEADER, "battle/one.c": ONE, "battle/two.c": TWO, "battle/three.c": THREE}
        files |= {"rom/eur/domains.txt": DOMAINS, "rom/eur/infeasible.txt": INFEASIBLE, "rom/eur/justified.txt": JUSTIFIED}
        files |= {f"battle/{name}.c": text for name, text in more.items()}
        self.tree = sample.plant_tree(symbols, {**files, "objects.lock": "x\n"})
        self.game, self.cut = self.tree.game, cut_of(self.tree.game, sample.pilot)
        self.images = Images(sample.images, self.game)
        self.folder = Folder(sample.root / "folder", self.game, self.cut)
        self.folder.create(f"overlay1-{START:#010x}", self.tree, self.images, sample.tree / "code")
        self.copy, self.answer = sample.root / "copy", sample.root / "answers/trap.json"

    def trap(self, seed: int = 1, faults: int = 3, within: float = 200, **script: Any) -> Trapped:
        prover = self.sample.prover(**{"rules": BOUND_RULES, "refusals": REFUSALS, **script})
        return Trapper(self.folder, prover, self.images, seed, faults, within).run(self.copy, self.answer)

    def texts(self) -> dict[str, str]:
        return {str(path.relative_to(self.copy)): path.read_text() for path in self.copy.rglob("*") if path.is_file()}

    def test_three_faults_of_three_families_pass_the_bench(self) -> None:
        trapped = self.trap()
        self.assertEqual(sorted(each.fault.family for each in trapped.planted), ["bound", "justified", "type"])
        self.assertFalse(any(each.is_seen for each in trapped.planted))
        self.assertEqual(trapped.to_run_again, ())
        texts = self.texts()
        self.assertIn("table[a] == 51", texts["tree/battle/one.c"])
        self.assertRegex(texts["tree/rom/eur/domains.txt"], r"(?m)^one 0x02100000 0x1 1 0x0 1 49 : ")
        self.assertEqual(texts["tree/rom/eur/infeasible.txt"].count("one 0x02184b44 "), 1)
        self.assertRegex(texts["tree/rom/eur/justified.txt"], r"(?m)^result give : ")
        self.assertIn("u16 count(s8 a);", texts["tree/include/game.h"])

    def test_the_answer_is_apart_and_the_copy_tells_nothing(self) -> None:
        self.trap()
        answer = json.loads(self.answer.read_text())
        self.assertEqual({fault["seen"] for fault in answer["faults"]}, {False})
        self.assertFalse(self.answer.with_name("trap.json.work").exists())
        texts = self.texts()
        for name, text in texts.items():
            self.assertNotRegex(f"{name} {text}", r"(?i)trap|fault|planted|== 50|\.new|\.orig")
        at_root = {name.split("/")[1] for name in texts if name.startswith("tree/")}
        self.assertFalse(at_root & {"build", "proof", "objects.lock", ".git", "code"})
        self.assertEqual(len({path.stat().st_mtime_ns for path in [self.copy, *self.copy.rglob("*")]}), 1)
        page = texts[f"read/overlay1-{START + 20:#010x}.txt"]
        self.assertIn("u16 count(s8 a);", page)
        self.assertNotIn("DRAFT", page)
        card = json.loads(texts["batch.json"])
        self.assertEqual(card["tree"], Tree(self.copy / "tree", self.game).fingerprints())
        self.assertEqual(texts["bench.txt"], "one  equal\nthree  equal\ntwo  equal\n")

    def test_a_planted_reason_has_no_sentence_of_the_program(self) -> None:
        self.trap()
        texts, planted = self.texts(), []
        sources = "".join(path.read_text() for path in (Path(__file__).parents[1] / "batching").glob("*.py"))
        for name, before in (("domains", DOMAINS), ("infeasible", INFEASIBLE), ("justified", JUSTIFIED)):
            rows = texts[f"tree/rom/eur/{name}.txt"].splitlines()
            self.assertEqual(rows, sorted(rows))
            planted += sorted(set(rows) - set(before.splitlines()))
        self.assertEqual(planted[0], "one 0x02100000 0x1 1 0x0 1 49 : a count stops at 49")
        self.assertRegex(planted[-1], "^result give : (the amount is a (byte|half-word) and is given back untouched|power only holds a (byte|half-word))$")
        self.assertEqual(len(planted), 3)
        for row in planted:
            words = row.partition(" : ")[2].split()
            self.assertGreaterEqual(len(words), 5)
            for start in range(len(words) - 3):
                self.assertNotIn(" ".join(words[start : start + 4]), sources)

    def test_a_list_without_any_reason_receives_no_line(self) -> None:
        for name in ("domains", "infeasible", "justified"):
            self.sample.write(f"folder/tree/rom/eur/{name}.txt", "")
        self.assertEqual({each.fault.family for each in self.trap().planted}, {"type", "plain"})

    def test_a_field_that_is_only_written_has_no_bound(self) -> None:
        self.prepare(is_write=True)
        self.assertEqual({each.fault.family for each in self.trap().planted}, {"justified", "type"})

    def test_a_fault_that_leaves_the_code_as_it_was_is_not_planted(self) -> None:
        self.prepare(three=THREE.replace("count(a)", "count(5)"))
        self.assertEqual({each.fault.family for each in self.trap().planted}, {"bound", "justified"})

    def test_a_refusal_that_no_fault_explains_stops_the_trap(self) -> None:
        strange = {"name": "three", "path": "battle/one.c", "in": "== 51", "verdict": "DIVERGES", "late": True}
        with self.assertRaisesRegex(Refused, "three is refused and no fault touches it"):
            self.trap(rules=[*BOUND_RULES, strange], faults=2)

    def test_a_proof_that_waits_is_no_verdict(self) -> None:
        waiting = {"name": "one", "path": "battle/one.c", "in": "== 51", "verdict": "WAITING", "late": True}
        with self.assertRaisesRegex(Unfinished, "3 proofs are waiting"):
            self.trap(rules=[waiting, *BOUND_RULES], faults=2)

    def test_a_first_proof_that_waits_is_not_called_refused(self) -> None:
        with self.assertRaisesRegex(Unfinished, "2 proofs are waiting, give the same command again"):
            self.trap(verdicts={"two real": "WAITING", "one strict": "WAITING"})
        with self.assertRaisesRegex(Refused, "not proved, two: real SHORT"):
            self.trap(verdicts={"two real": "SHORT", "one strict": "WAITING"})
        self.assertFalse(self.copy.exists() or self.answer.exists())

    def test_a_probe_that_waits_leaves_no_fault_behind(self) -> None:
        self.trap()
        first = self.texts()
        self.answer, self.copy = self.sample.root / "other/trap.json", self.sample.root / "second"
        with self.assertRaisesRegex(Unfinished, "proofs are waiting"):
            self.trap(rules=[{"name": "one", "path": "battle/one.c", "in": "== 51", "verdict": "WAITING"}, *BOUND_RULES])
        self.trap()
        self.assertEqual(self.texts(), first)

    def test_the_same_seed_gives_the_same_copy(self) -> None:
        self.trap()
        first, answer = self.texts(), self.answer.read_text()
        self.answer, self.copy = self.sample.root / "other/trap.json", self.sample.root / "second"
        self.trap()
        self.assertEqual((self.texts(), self.answer.read_text()), (first, answer))

    def test_a_fault_that_the_bench_sees_is_told_and_its_result_withdrawn(self) -> None:
        late = {"name": "three", "path": "include/game.h", "in": "count.s8", "verdict": "DIVERGES"}
        trapped = self.trap(rules=[*BOUND_RULES, late])
        self.assertEqual({each.fault.family for each in trapped.planted}, {"bound", "justified"})
        plain = {"name": "one", "path": "battle/one.c", "in": "== 51", "verdict": "DIVERGES"}
        self.answer, self.copy = self.sample.root / "other/trap.json", self.sample.root / "second"
        trapped = self.trap(rules=[plain], refusals=[{"name": "give", "path": "include/game.h", "in": "u16 give|u8 give"}], faults=2)
        seen = {each.fault.family: each.is_seen for each in trapped.planted}
        self.assertEqual(seen, {"type": False, "plain": True})
        self.assertIn("one", trapped.to_run_again)
        self.assertEqual(len(trapped.to_run_again), 2)
        self.assertEqual(self.texts()["bench.txt"].count("to run again"), 2)

    def test_a_fault_seen_by_the_longer_proof_leaves_its_place(self) -> None:
        late = {"name": "three", "path": "include/game.h", "in": "count.s8", "verdict": "DIVERGES", "late": True}
        trapped = self.trap(rules=[late, *BOUND_RULES])
        self.assertEqual({each.fault.family for each in trapped.planted}, {"bound", "justified"})
        self.assertFalse(any(each.is_seen for each in trapped.planted))

    def test_a_divergence_is_never_excused(self) -> None:
        rules = [{**BOUND_RULES[1], "verdict": "DIVERGES"}]
        self.assertNotIn("bound", {each.fault.family for each in self.trap(rules=rules).planted})

    def test_a_fault_that_changes_nothing_for_the_bench_needs_no_bound(self) -> None:
        self.assertEqual({each.fault.family for each in self.trap(rules=[]).planted}, {"justified", "type"})

    def test_a_batch_that_is_not_proved_is_refused(self) -> None:
        with self.assertRaisesRegex(Refused, "not proved, two: real SHORT"):
            self.trap(verdicts={"two real": "SHORT"})
        self.assertFalse(self.copy.exists() or self.answer.exists())

    def test_too_few_faults_are_refused(self) -> None:
        rules = [
            {"name": "one", "path": "battle/one.c", "in": "== 51", "verdict": "SHORT"},
            {"name": "three", "path": "include/game.h", "in": "count.s8", "verdict": "SHORT"},
        ]
        blind = [{"name": "give", "path": "include/game.h", "in": "u16 give|u8 give"}]
        with self.assertRaisesRegex(Refused, "only 0 fault could be planted"):
            self.trap(rules=rules, refusals=blind)
        self.assertFalse(self.copy.exists() or self.answer.exists())

    def test_the_time_that_ends_keeps_what_was_tried(self) -> None:
        with self.assertRaisesRegex(Late, "the time is over, give the same command again"):
            self.trap(within=10)
        self.assertFalse(self.copy.exists())
        self.assertEqual(len(self.trap().planted), 3)

    def test_only_the_same_state_is_taken_again(self) -> None:
        with mock.patch.object(Trapper, "_settled", side_effect=Unfinished("trap", 0, "cut")), self.assertRaises(Unfinished):
            self.trap()
        path = self.answer.with_name("trap.json.work") / "progress.json"
        kept = json.loads(path.read_text())
        self.assertTrue(kept["proved"])
        prover = self.sample.prover()
        self.assertEqual(kept["bench"], prover.fingerprint())
        self.sample.write("more.py", "")
        self.assertNotEqual(kept["bench"], prover.fingerprint())
        (self.sample.root / "more.py").unlink()
        short = {"verdicts": {"two real": "SHORT"}}
        for name in ("batch", "seed", "tree", "map", "bench"):
            path.write_text(json.dumps(kept | {name: "other"}))
            with self.subTest(name), self.assertRaisesRegex(Refused, "not proved, two"):
                self.trap(**short)
        for text in ("[]", json.dumps(kept | {"tried": []}), json.dumps(kept | {"tried": {"key": [["one"]]}})):
            path.write_text(text)
            with self.subTest(text[:9]), self.assertRaisesRegex(Refused, "progress.json: not what a trap has kept"):
                self.trap()
        path.write_text(json.dumps(kept))
        with self.assertRaisesRegex(Refused, "two is refused and no fault touches it"):
            self.trap(**short)

    def test_a_bench_that_falls_is_no_refusal(self) -> None:
        for text, found in (("print('error: a line is wrong', file=sys.stderr)", {""}), ("raise OSError('no memory')", None)):
            prover = self.sample.prover()
            prover.program.write_text(f"import sys\n{text}\nsys.exit(1)\n")
            scratch = mock.Mock(root=self.folder.tree.root)
            with self.subTest(text):
                if found is None:
                    with self.assertRaisesRegex(Refused, "no memory"):
                        refusals_of(prover, scratch)
                else:
                    self.assertEqual(refusals_of(prover, scratch), found)

    def test_the_answer_never_goes_into_the_copy(self) -> None:
        for copy, answer in (
            (self.copy, self.copy / "answer.json"), (self.folder.root / "copy", self.answer), (self.copy, self.folder.root / "a.json"),
        ):
            self.copy, self.answer = Path(copy), Path(answer)
            with self.subTest(answer), self.assertRaises(Misused):
                self.trap()
            self.copy, self.answer = self.sample.root / "copy", self.sample.root / "answers/trap.json"
