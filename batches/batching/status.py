from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from batching.cut import Batch, Cut
from batching.errors import Refused
from batching.evidence import evidence_of
from batching.files import read_json
from batching.folder import CARD, Folder
from batching.gamemap import GameMap, Place, address_of, shown
from batching.prover import EQUAL, Prover
from batching.scope import Scope
from batching.tree import Tree, Written

LOCATED, WRITTEN, PROVED, REVIEWED, DONE = "located", "written", "equal", "reviewed", "done"
RANKS = (LOCATED, WRITTEN, PROVED, REVIEWED, DONE)
FREE, WRITING, PARTIAL, MERGED = "free", "writing", "partial", "merged"
LARGEST_REACH = 16 << 20


@dataclass(frozen=True)
class State:
    rank: str
    cause: str = ""

    @property
    def number(self) -> int:
        return RANKS.index(self.rank)


@dataclass
class Reading:
    states: dict[Place, State]
    written: dict[Place, Written]
    refused: list[str]


@dataclass
class Status:
    states: dict[Place, State]
    names: dict[Place, str]
    modules: dict[str, Counter[str]]
    subsystems: dict[str, Counter[str]]
    batches: list[dict[str, Any]]
    scope: Scope
    held: list[tuple[Place, str]] = field(default_factory=list)
    unreached: list[Place] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)

    @property
    def is_sound(self) -> bool:
        return not self.refused and all(state.rank != WRITTEN for state in self.states.values())


def read_tree(tree: Tree, prover: Prover) -> Reading:
    written, evidence, checked = tree.written(), evidence_of(tree), prover.check(tree.root)
    names = {each.name for each in written.values()}
    for place, entry in evidence.items():
        if place not in written:
            raise Refused(tree.root / "proof", 0, f"holds the evidence of {entry.name}, which is not written in C")
    known = {entry.name for entry in evidence.values()}
    for name in checked.stale:
        if name not in known:
            raise Refused(prover.program, 0, f"check calls stale {name}, which has no evidence")
    states = {}
    for place, each in written.items():
        entry = evidence.get(place)
        if entry is None:
            states[place] = State(WRITTEN, "no evidence")
        elif each.name in checked.stale:
            states[place] = State(WRITTEN, f"stale: {checked.stale[each.name]}")
        elif each.name in checked.refusals:
            states[place] = State(WRITTEN, checked.refusals[each.name][0])
        elif entry.verdict != EQUAL:
            states[place] = State(WRITTEN, entry.verdict)
        else:
            states[place] = State(PROVED if not entry.is_reviewed else DONE if entry.is_seen else REVIEWED)
    refused = [f"{tree.root}: {name}: {checked.refusals[name][0]}" for name in sorted(checked.refusals.keys() - names)]
    return Reading(states, written, refused)


def out_of_reach(paths: Iterable[Path], cut: Cut) -> dict[Place, str]:
    found = {}
    for path in paths:
        document = read_json(path, LARGEST_REACH)
        try:
            for field_name, cause in (("rarely_valid", "few valid cases"), ("never_valid", "no valid case")):
                for row in document[field_name]:
                    place = document["module"], address_of(row["address"] if isinstance(row, dict) else row)
                    if place in cut.scope.functions:
                        found[place] = cause
        except (KeyError, TypeError, ValueError) as error:
            raise Refused(path, 0, f"not a list written by the bench: {error!r}") from error
    return found


def _batch_state(batch: Batch, merged: dict[Place, State], working: Reading | None) -> str:
    ranks = [merged[place].number for place in batch.places]
    if min(ranks) >= RANKS.index(REVIEWED):
        return MERGED
    if working is not None:
        weakest = min(working.states.get(place, State(LOCATED)).number for place in batch.places)
        return {RANKS.index(PROVED): "proved"}.get(weakest, WRITING if weakest < RANKS.index(PROVED) else REVIEWED)
    return PARTIAL if any(ranks) else FREE


class Reader:
    def __init__(self, game: GameMap, cut: Cut, prover: Prover) -> None:
        self.game, self.cut, self.prover = game, cut, prover

    def _folders(self, root: Path | None) -> tuple[dict[str, tuple[Path, Reading]], list[str]]:
        found: dict[str, tuple[Path, Reading]] = {}
        refused = []
        if root is not None and not root.is_dir():
            raise Refused(root, 0, "not a folder")
        for path in sorted(root.iterdir()) if root is not None else ():
            if not (path / CARD).is_file():
                continue
            try:
                folder = Folder(path, self.game, self.cut)
                name = folder.batch().name
                if name in found:
                    raise Refused(path, 0, f"{name} is already in {found[name][0]}")
                found[name] = path, read_tree(folder.tree, self.prover)
                refused += found[name][1].refused
            except Refused as error:
                refused.append(str(error))
        return found, refused

    def read(self, tree: Tree, folders: Path | None, ranked: list[Batch], reach: Iterable[Path]) -> Status:
        reading = read_tree(tree, self.prover)
        far = out_of_reach(reach, self.cut)
        scope = self.cut.scope.functions
        states = {place: reading.states.get(place, State(LOCATED, far.get(place, ""))) for place in scope}
        working, refused = self._folders(folders)
        modules: dict[str, Counter[str]] = {}
        subsystems: dict[str, Counter[str]] = {}
        for place, state in states.items():
            places = [modules.setdefault(place[0], Counter())]
            if place in reading.written:
                places.append(subsystems.setdefault(reading.written[place].subsystem, Counter()))
            for count in places:
                count.update({"functions": 1, "bytes": scope[place].size, state.rank: 1, f"{state.rank} bytes": scope[place].size})
        rows = []
        for batch in ranked:
            held = working.get(batch.name)
            state = _batch_state(batch, states, held[1] if held else None)
            counts = Counter(states[place].rank for place in batch.places)
            folder = held[0].name if held else None
            rows.append({"name": batch.name, "state": state, "folder": folder, "functions": len(batch.functions), **counts})
        names = {place: tree.name(place) or each.identity for place, each in scope.items()}
        status = Status(states, names, modules, dict(sorted(subsystems.items())), rows, self.cut.scope, refused=refused)
        status.held = [(place, state.cause) for place, state in states.items() if state.cause]
        status.unreached = [place for place, state in states.items() if state.rank == REVIEWED]
        extra = sorted(shown(place) for place in reading.written if place not in scope)
        status.refused += [*reading.refused, *(f"{each} is written in C and is not a function of the game" for each in extra)]
        return status
