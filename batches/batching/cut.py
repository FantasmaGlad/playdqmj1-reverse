from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from batching.errors import Refused
from batching.files import rows_of
from batching.gamemap import MODULES, Function, GameMap, Place, shown
from batching.levels import levels_of
from batching.scope import Scope, scope_of

MOST_BYTES = 4608
FEWEST_BYTES = 3072
ALONE = 2048
MOST_FUNCTIONS = 60
PILOT = "pilot"
PILOT_FILE = Path(__file__).resolve().parents[1] / "pilot.txt"
ROW = re.compile(r"(?P<module>[a-z0-9-]+) (?P<address>0x[0-9a-f]{8})")


@dataclass(frozen=True)
class Batch:
    name: str
    functions: tuple[Function, ...]
    distinct: int
    level: float
    top: int
    callers: int

    @property
    def places(self) -> list[Place]:
        return [each.place for each in self.functions]

    @property
    def size(self) -> int:
        return sum(each.size for each in self.functions)


@dataclass
class Cut:
    scope: Scope
    levels: dict[Place, int]
    models: dict[Place, Place]
    batches: list[Batch] = field(default_factory=list)

    def batch(self, name: str) -> Batch:
        found = next((each for each in self.batches if each.name == name), None)
        if found is None:
            raise Refused("the plan", 0, f"no batch is named {name}")
        return found

    def group(self, place: Place) -> list[Function]:
        model = self.models.get(place, place)
        return [each for each in self.scope.functions.values() if self.models.get(each.place, each.place) == model]


def pilot_of(path: Path, scope: Scope) -> set[Place]:
    found: list[Place] = []
    for line, row in rows_of(path):
        read = ROW.fullmatch(row)
        if read is None:
            raise Refused(path, line, "write <module> 0x<eight lowercase digits>")
        place = read["module"], int(read["address"], 16)
        if place not in scope.functions:
            raise Refused(path, line, f"{row} is not a function of the game")
        if found and (MODULES.index(place[0]), place[1]) <= (MODULES.index(found[-1][0]), found[-1][1]):
            raise Refused(path, line, f"{row} is not in the order of the modules and addresses")
        found.append(place)
    return set(found)


def _models(scope: Scope) -> dict[Place, Place]:
    first: dict[str, Place] = {}
    models = {}
    for place, each in scope.functions.items():
        model = first.setdefault(each.signature, place)
        if model != place:
            if scope.functions[model].size != each.size:
                raise Refused("the map", 0, f"{shown(place)} and {shown(model)} share a signature, not a size")
            models[place] = model
    return models


def _slices(functions: list[Function], repeated: dict[Place, Place]) -> list[list[Function]]:
    found: list[list[Function]] = []
    current: list[Function] = []
    size = 0
    for each in functions:
        weight = 0 if each.place in repeated else each.size
        if current and (weight > ALONE or size + weight > MOST_BYTES or len(current) == MOST_FUNCTIONS):
            found.append(current)
            current, size = [], 0
        current.append(each)
        size += weight
        if weight > ALONE:
            found.append(current)
            current, size = [], 0
    return [*found, current] if current else found


def cut_of(game: GameMap, pilot: Path = PILOT_FILE) -> Cut:
    scope = scope_of(game)
    levels, models = levels_of(scope.calls), _models(scope)
    first = pilot_of(pilot, scope)
    callers = Counter(target for targets in scope.calls.values() for target in set(targets))
    cut = Cut(scope, levels, models)

    def add(name: str, functions: list[Function]) -> None:
        ranks = [levels[each.place] for each in functions]
        distinct = sum(each.size for each in functions if each.place not in models)
        called = sum(callers[each.place] for each in functions)
        batch = Batch(name, tuple(functions), distinct, sum(ranks) / len(ranks), max(ranks), called)
        cut.batches.append(batch)

    if first:
        add(PILOT, [each for place, each in scope.functions.items() if place in first])
    for module in MODULES:
        left = [each for place, each in scope.functions.items() if each.module == module and place not in first]
        for functions in _slices(left, models):
            add(f"{module}-{functions[0].address:#010x}", functions)
    return cut
