from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from batching.cut import cut_of
from batching.errors import Refused
from batching.evidence import evidence_of
from batching.gamemap import shown
from batching.order import CALLS, ordered
from batching.status import Reader, Status
from batching.tables import status_document, status_table
from tests.desk import NAMES, SIZE, START, Desk
from tests.needs import tools_only

OBJECT, OTHER = "a" * 64, "b" * 64


def entry(name: str, at: int, **more: Any) -> dict[str, Any]:
    counted = {"cases": 40000, "reached": 3, "outcomes": 3}
    return {
        "address": f"{at:#010x}", "name": name, "key": OBJECT, "rules": 1, "verdict": "equal", "simulated": counted,
        "real": counted | {"cases": 10000}, "infeasible": 0, "bounds": 0, "mutants": {"sites": 40, "planted": 10, "refused": 9, "equivalent": 1},
        "object": OBJECT, "interface": OTHER, "reviewed": None, "scenes": [], **more,
    }


class Proved(Desk):
    def prove(self, rows: list[dict[str, Any]], tree: str = "tree", **more: Any) -> None:
        document = {"schema": 1, "module": "overlay1", "entries": rows, **more}
        self.sample.write(f"{tree}/proof/overlay1.json", json.dumps(document))

    def rows(self, count: int, **more: Any) -> list[dict[str, Any]]:
        return [entry(name, at, **more) for name, (_, at) in list(zip(NAMES, self.places, strict=True))[:count]]

    def status(self, folders: bool = False, reach: Iterable[Path] = (), **script: Any) -> Status:
        reader = Reader(self.game, self.cut, self.sample.prover(**script))
        return reader.read(self.tree, self.sample.root / "folders" if folders else None, ordered(self.cut, CALLS), reach)

    def states(self, status: Status) -> dict[str, str]:
        return {row["name"]: row["state"] for row in status.batches}


class Evidence(Proved):
    def refused(self, cause: str, rows: list[Any], **more: Any) -> None:
        self.prove(rows, **more)
        with self.subTest(cause), self.assertRaisesRegex(Refused, cause):
            evidence_of(self.tree)

    def test_an_entry_that_the_bench_cannot_have_written_is_refused(self) -> None:
        one = START
        few = {"cases": 40000, "reached": 2, "outcomes": 3}
        self.refused("state: the bench writes", [entry("one", one, state="done")])
        self.refused("entry 0: .*a state is never one", ["done"])
        self.refused("unknown verdict", [entry("one", one, verdict="done")])
        self.refused("reviewed names another object", [entry("one", one, reviewed=OTHER)])
        self.refused("reviewed and PARTIAL", [entry("one", one, reviewed=OBJECT, verdict="PARTIAL")])
        self.refused("outcomes that no case reaches", [entry("one", one, simulated=few)])
        self.refused("too few cases", [entry("one", one, simulated=few | {"reached": 3, "cases": 39999})])
        self.refused("too few cases", [entry("one", one, real=few | {"cases": 499})])
        self.refused("neither refused nor equivalent", [entry("one", one, mutants={"sites": 40, "planted": 10, "refused": 9, "equivalent": 0})])
        self.refused("too few planted", [entry("one", one, mutants={"sites": 40, "planted": 9, "refused": 9, "equivalent": 0})])
        excused = {"sites": 40, "planted": 10, "refused": 9, "equivalent": 1, "justified": 2}
        self.refused("more faults justified than equivalent", [entry("one", one, mutants=excused)])
        self.refused("something else than counts", [entry("one", one, bounds=True)])
        self.refused("not a count", [entry("one", one, scenes=[{"name": "a", "passages": -1}])])
        self.refused("not a fingerprint", [entry("one", one, key="")])
        self.refused("is not the name", [entry("two", one)])
        self.refused("not in the order", [entry("one", one), entry("one", one)])
        self.refused("not the evidence of a module", [], state="done")


@tools_only
class States(Proved):
    def test_the_table_follows_three_merges(self) -> None:
        self.assertEqual(self.states(self.status()), dict.fromkeys(self.names, "free"))
        for count in (1, 2, 3):
            self.write(NAMES[:count])
            self.prove(self.rows(count, reviewed=OBJECT, scenes=[{"name": "turn", "passages": 4}]))
            status = self.status()
            expected = [*["merged"] * count, *["free"] * (4 - count)]
            self.assertEqual(self.states(status), dict(zip(self.names, expected, strict=True)))
            self.assertEqual(status.modules["overlay1"]["done"], count)
            self.assertEqual(status.modules["overlay1"]["located bytes"], (4 - count) * SIZE)
            self.assertEqual(status.subsystems["battle"]["done bytes"], count * SIZE)
            self.assertTrue(status.is_sound)

    def test_a_batch_is_merged_with_its_last_function(self) -> None:
        small = [self.sample.function("overlay2", START + 8 * rank) for rank in range(2)]
        names = ("small", "smaller")
        symbols = {
            "overlay1": list(zip(NAMES, (at for _, at in self.places), strict=True)),
            "overlay2": list(zip(names, (at for _, at in small), strict=True)),
        }
        self.tree = self.sample.plant_tree(symbols, {})
        self.game, self.cut = self.tree.game, cut_of(self.tree.game, self.sample.pilot)
        self.write(names)
        rows = [entry(name, at, reviewed=OBJECT) for name, (_, at) in zip(names, small, strict=True)]
        for reviewed, expected in ((None, "partial"), (OBJECT, "merged")):
            rows[1]["reviewed"] = reviewed
            document = {"schema": 1, "module": "overlay2", "entries": rows}
            self.sample.write("tree/proof/overlay2.json", json.dumps(document))
            self.assertEqual(self.states(self.status())[f"overlay2-{START:#010x}"], expected)

    def test_each_rank_needs_its_own_evidence(self) -> None:
        self.write(NAMES)
        rows = self.rows(4, reviewed=OBJECT)
        rows[0]["reviewed"], rows[2]["scenes"] = None, [{"name": "turn", "passages": 0}]
        rows[3]["scenes"] = [{"name": "turn", "passages": 1}]
        self.prove(rows)
        status = self.status()
        self.assertEqual([status.states[place].rank for place in self.places], ["equal", "reviewed", "reviewed", "done"])
        self.assertEqual(status.unreached, self.places[1:3])
        self.assertEqual(self.states(status)[self.names[0]], "partial")

    def test_what_is_held_is_named_with_its_cause(self) -> None:
        self.write(NAMES)
        rows = self.rows(3)
        rows[0]["verdict"] = "PARTIAL"
        self.prove(rows)
        status = self.status(stale=["two: its evidence is of another key"], remarks=[["PROTOTYPE", "three", "1 word", True]])
        self.assertEqual([cause for _, cause in status.held], [
            "PARTIAL", "stale: its evidence is of another key", "PROTOTYPE 1 word", "no evidence",
        ])
        self.assertFalse(status.is_sound)

    def test_a_function_outside_the_game_is_refused(self) -> None:
        other = self.sample.function("overlay2", START, origin="sdk")
        self.sample.function("overlay2", START + 8, origin="unknown")
        symbols = {"overlay1": [(name, at) for name, (_, at) in zip(NAMES, self.places, strict=True)], "overlay2": [("other", START)]}
        self.tree = self.sample.plant_tree(symbols, {})
        self.game, self.cut = self.tree.game, cut_of(self.tree.game, self.sample.pilot)
        self.assertTrue(self.status().is_sound)
        self.write(["other"])
        status = self.status()
        self.assertEqual(status.refused, [f"{shown(other)} is written in C and is not a function of the game"])
        self.assertFalse(status.is_sound)
        self.assertIn("without origin, left out of overlay2: 1 functions, 8 bytes, 0 called from the batches", status_table(status))
        self.assertEqual(status_document(status)["without_origin"][0]["functions"], 1)

    def test_a_refusal_that_names_no_function_is_told_for_each_tree(self) -> None:
        folder = self.create(0)
        status = self.status(folders=True, remarks=[["PROTOTYPE", "take", "1 word", True]])
        self.assertEqual(status.refused, [f"{root}: take: PROTOTYPE 1 word" for root in (folder.tree.root, self.tree.root)])
        self.assertFalse(status.is_sound)

    def test_a_stale_name_without_evidence_is_refused(self) -> None:
        self.write(["one"])
        with self.assertRaisesRegex(Refused, "check calls stale one, which has no evidence"):
            self.status(stale=["one: its evidence is of another key"])

    def test_a_function_out_of_reach_is_held_and_named(self) -> None:
        path = self.sample.root / "reach.json"
        path.write_text(json.dumps({"module": "overlay1", "never_valid": [{"address": f"{START:#010x}"}], "rarely_valid": [f"{START + SIZE:#010x}"]}))
        status = self.status(reach=[path])
        self.assertEqual(status.held, [(self.places[0], "no valid case"), (self.places[1], "few valid cases")])
        self.assertTrue(status.is_sound)
        path.write_text("{}")
        with self.assertRaisesRegex(Refused, "not a list written by the bench"):
            self.status(reach=[path])

    def test_evidence_without_its_c_is_refused(self) -> None:
        self.write(["two"])
        self.prove(self.rows(1))
        with self.assertRaisesRegex(Refused, "evidence of one, which is not written"):
            self.status()

    def test_a_folder_moves_only_by_its_evidence(self) -> None:
        self.create(0)
        self.assertEqual(self.states(self.status(folders=True))[self.names[0]], "writing")
        tree = "folders/work/tree"
        self.write(["one"], tree)
        self.assertEqual(self.states(self.status(folders=True))[self.names[0]], "writing")
        self.prove(self.rows(1), tree)
        self.assertEqual(self.states(self.status(folders=True))[self.names[0]], "proved")
        self.prove(self.rows(1, reviewed=OBJECT), tree)
        self.assertEqual(self.states(self.status(folders=True))[self.names[0]], "reviewed")

    def test_a_folder_that_cannot_be_read_does_not_pass(self) -> None:
        self.create(0)
        self.create(0, "again")
        status = self.status(folders=True)
        self.assertRegex(status.refused[0], "is already in")
        self.assertFalse(status.is_sound)
