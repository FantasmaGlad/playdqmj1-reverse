from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from batching.errors import Refused
from batching.gamemap import GAME, MODULES, UNKNOWN, Function, GameMap, Place, shown

SCATTERED = "overlay2"


@dataclass(frozen=True)
class LeftOut:
    function: Function
    callers: tuple[Place, ...]


@dataclass(frozen=True)
class Scope:
    functions: dict[Place, Function]
    doubtful: frozenset[Place]
    calls: dict[Place, tuple[Place, ...]]
    unnamed_calls: tuple[tuple[Place, int], ...]
    left_out: tuple[LeftOut, ...]


def _is_between_game(ranked: list[Function], rank: int) -> bool:
    before = next((each.origin for each in reversed(ranked[:rank]) if each.origin != UNKNOWN), None)
    after = next((each.origin for each in ranked[rank + 1 :] if each.origin != UNKNOWN), None)
    return before == after == GAME


def _chosen(game: GameMap, module: str) -> tuple[list[Function], set[Place]]:
    ranked = list(game.functions(module).values())
    certain = [each for each in ranked if each.origin == GAME]
    doubtful: set[Place] = set()
    if module != SCATTERED:
        guessed = [
            each for rank, each in enumerate(ranked) if each.origin == UNKNOWN and _is_between_game(ranked, rank)
        ]
        doubtful = {each.place for each in guessed}
        certain = sorted(certain + guessed, key=lambda each: each.address)
    return certain, doubtful


def _left_out(game: GameMap, functions: dict[Place, Function]) -> Iterator[LeftOut]:
    callers = defaultdict(list)
    for place, each in functions.items():
        for target in dict.fromkeys(each.calls):
            callers[target].append(place)
    for each in game.every():
        if each.origin == UNKNOWN and each.place not in functions:
            yield LeftOut(each, tuple(callers[each.place]))


def scope_of(game: GameMap) -> Scope:
    functions: dict[Place, Function] = {}
    doubtful: set[Place] = set()
    for module in MODULES:
        found, guessed = _chosen(game, module)
        functions |= {each.place: each for each in found}
        doubtful |= guessed
    if not functions:
        raise Refused(game.folder, 0, "no function of the game")
    for each in functions.values():
        if each.is_thumb:
            raise Refused(game.folder, 0, f"{shown(each.place)} is a Thumb function, no function of the game is")
    calls, unnamed = {}, []
    for place, each in functions.items():
        known = [(module, address) for module, address in each.calls if module is not None]
        calls[place] = tuple(target for target in known if target in functions and target != place)
        unnamed += [(place, address) for module, address in each.calls if module is None]
    return Scope(functions, frozenset(doubtful), calls, tuple(unnamed), tuple(_left_out(game, functions)))
