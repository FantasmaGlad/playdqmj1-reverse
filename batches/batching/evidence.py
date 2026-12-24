from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from batching.errors import Refused
from batching.files import read_json
from batching.gamemap import MODULES, Place, address_of
from batching.prover import EQUAL, VERDICTS
from batching.tree import Tree

LARGEST_PROOF = 64 << 20
DIGEST = re.compile(r"[0-9a-f]{64}")
FIELDS = frozenset((
    "address", "name", "key", "rules", "verdict", "simulated", "real", "infeasible", "bounds", "mutants", "object", "interface",
    "reviewed", "scenes",
))
CASES = frozenset(("cases", "reached", "outcomes"))
JUSTIFIED = "justified"
FAULTS = frozenset(("sites", "planted", "refused", "equivalent", JUSTIFIED))
SCENE = frozenset(("name", "passages"))
SIMULATED_CASES, REAL_CASES, LEAST_PLANTED = 40_000, 500, 10


@dataclass(frozen=True)
class Evidence:
    place: Place
    name: str
    verdict: str
    is_reviewed: bool
    is_seen: bool


def _numbers(row: Any, fields: frozenset[str]) -> dict[str, int]:
    if not isinstance(row, dict) or row.keys() != fields:
        raise ValueError(f"{row!r} does not hold {', '.join(sorted(fields))}")
    if any(type(value) is not int or value < 0 for value in row.values()):
        raise ValueError(f"{row!r} holds something else than counts")
    return row


def _is_seen(scenes: Any) -> bool:
    if not isinstance(scenes, list) or any(not isinstance(each, dict) or each.keys() != SCENE for each in scenes):
        raise ValueError("the scenes are not names and passages")
    counts = [each["passages"] for each in scenes]
    if any(type(count) is not int or count < 0 for count in counts):
        raise ValueError("the passages of a scene are not a count")
    return any(counts)


def _doubt(simulated: dict[str, int], real: dict[str, int], mutants: dict[str, int]) -> str | None:
    if simulated["cases"] < SIMULATED_CASES or real["cases"] < REAL_CASES:
        return "too few cases"
    if simulated["reached"] != simulated["outcomes"] or real["reached"] > real["outcomes"]:
        return "outcomes that no case reaches"
    if mutants["planted"] != mutants["refused"] + mutants["equivalent"]:
        return "a planted fault neither refused nor equivalent"
    if mutants[JUSTIFIED] > mutants["equivalent"]:
        return "more faults justified than equivalent"
    if mutants["planted"] < max(1, min(LEAST_PLANTED, mutants["sites"])):
        return "too few planted faults"
    return None


def _entry(module: str, row: Any) -> Evidence:
    if not isinstance(row, dict) or row.keys() != FIELDS:
        told = sorted(map(str, row.keys() ^ FIELDS)) if isinstance(row, dict) else ["no fields"]
        raise ValueError(f"{', '.join(told)}: the bench writes exactly the fields of its schema, a state is never one")
    if row["verdict"] not in VERDICTS:
        raise ValueError(f"unknown verdict {row['verdict']!r}")
    for field in ("key", "object", "interface"):
        if not isinstance(row[field], str) or not DIGEST.fullmatch(row[field]):
            raise ValueError(f"{field} is not a fingerprint")
    if row["reviewed"] not in (None, row["object"]):
        raise ValueError("reviewed names another object than the one proved")
    _numbers({"infeasible": row["infeasible"], "bounds": row["bounds"]}, frozenset(("infeasible", "bounds")))
    simulated, real = _numbers(row["simulated"], CASES), _numbers(row["real"], CASES)
    mutants = _numbers({JUSTIFIED: 0, **row["mutants"]}, FAULTS)
    doubt = _doubt(simulated, real, mutants)
    if row["verdict"] == EQUAL and doubt is not None:
        raise ValueError(f"said equal with {doubt}")
    if row["verdict"] != EQUAL and row["reviewed"] is not None:
        raise ValueError(f"reviewed and {row['verdict']}")
    place = module, address_of(row["address"])
    return Evidence(place, row["name"], row["verdict"], row["reviewed"] is not None, _is_seen(row["scenes"]))


def _module(path: Path, module: str, tree: Tree) -> Iterator[Evidence]:
    document = read_json(path, LARGEST_PROOF)
    if not isinstance(document, dict) or document.keys() != {"schema", "module", "entries"}:
        raise Refused(path, 0, "not the evidence of a module")
    if document["schema"] != 1 or document["module"] != module or not isinstance(document["entries"], list):
        raise Refused(path, 0, f"not the evidence of {module} in the first schema")
    last = -1
    for rank, row in enumerate(document["entries"]):
        try:
            entry = _entry(module, row)
        except (KeyError, TypeError, ValueError) as error:
            raise Refused(path, 0, f"entry {rank}: {error}") from error
        if entry.place[1] <= last:
            raise Refused(path, 0, f"entry {rank}: {entry.name} is not in the order of the addresses")
        if tree.name(entry.place) != entry.name:
            raise Refused(path, 0, f"entry {rank}: {entry.name} is not the name that {module}.sym gives to {entry.place[1]:#010x}")
        last = entry.place[1]
        yield entry


def evidence_of(tree: Tree) -> dict[Place, Evidence]:
    found = {}
    for module in MODULES:
        path = tree.root / "proof" / f"{module}.json"
        if path.exists():
            found.update({entry.place: entry for entry in _module(path, module, tree)})
    return found
