from __future__ import annotations

import gc
import random
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from bench.case import ANSWERS, DEVICES, FILL, FILLS, UNDEFINED, Call, Case
from bench.errors import Refused
from bench.files import read_json
from bench.gamemap import LARGEST_MAP, Function, GameMap
from bench.layout import REGISTERS, Layout, unknown
from bench.machine import Processor
from bench.memory import LAST_PAGE
from bench.objects import POINTERS
from bench.session import Session
from bench.setting import Setting
from bench.states import State
from bench.workers import each_apart

TRIES = 60
SEED = 5
CHUNK = 64
SPARE = 4
MOST_INSTRUCTIONS = 20_000
MOST_KEPT = 20
VALUES = (0, 1, 2, 3, 4, 7, 8, 255, -1, 100)
GAME, UNKNOWN = "game", frozenset((None, "unknown"))
SPARSE = frozenset(("overlay2",))


@dataclass
class Tally:
    address: int
    valid: int = 0
    faults: Counter = field(default_factory=Counter)
    is_filled: bool = False


def functions_of_the_game(game: GameMap, module: str) -> list[Function]:
    path = game.folder / module / "notes.json"
    try:
        rows = read_json(path, LARGEST_MAP)["entries"]
        origins = {int(row["address"], 16): row.get("origin", {}).get("value") for row in rows}
    except (KeyError, TypeError, ValueError) as error:
        raise Refused(path, 0, f"not the notes of a module: {error!r}") from error
    known = game.module(module)
    told = [origins.get(address) for address in known.starts]
    after = _nearest(told)
    before = _nearest(told[::-1])[::-1]
    return [
        known.functions[address]
        for rank, address in enumerate(known.starts)
        if told[rank] == GAME or module not in SPARSE and told[rank] in UNKNOWN and before[rank] == after[rank] == GAME
    ]


def _nearest(told: list[str | None]) -> list[str | None]:
    found, last = [], None
    for origin in told:
        last = last if origin in UNKNOWN else origin
        found.append(last)
    return found


class Explorer:
    def __init__(self, game: GameMap, module: str, state: State) -> None:
        self.game, self.module = game, module
        known = frozenset(address for each in state.modules for address in game.module(each).functions)
        self.modules = state.modules
        setting = Setting(state, b"", known, self._layout, False)
        setting.most_instructions = MOST_INSTRUCTIONS
        self.pure, self.setting = game.pure(), setting
        self.processor = Processor(setting, self.pure)

    def _layout(self, address: int) -> Layout:
        order = sorted(self.modules, key=lambda module: module != self.module)
        found = next((each for module in order if (each := self.game.function((module, address))) is not None), None)
        return unknown(REGISTERS if found is None else found.flow.words)

    def _case(self, rng: random.Random, kept: list[tuple[Case, list[tuple[int, int]]]]) -> Case:
        answers = tuple(rng.choice((*VALUES, POINTERS[2])) for _ in range(ANSWERS))
        if kept and rng.random() < 0.7:
            case, cells = rng.choice(kept)
            changed = tuple(self._cell(rng, *cell) for cell in rng.sample(cells, min(2, len(cells))))
            return replace(case, memory=(*case.memory, *changed), answers=answers)
        words = tuple(rng.choice(VALUES) if rng.random() < 0.5 else rng.choice(POINTERS[:3]) for _ in range(REGISTERS + SPARE))
        fills = tuple(bytes(rng.choice(VALUES) & 255 for _ in range(FILL)) for _ in range(FILLS))
        devices = tuple(rng.getrandbits(32) for _ in range(DEVICES))
        return Case(words[:REGISTERS], words[REGISTERS:], answers, fills, devices, 0)

    def _cell(self, rng: random.Random, address: int, size: int) -> tuple[int, int, int]:
        held = self.processor.pristine(address, size) if size == 4 else 1
        return address, rng.choice(VALUES) & (-1 if held % 4 else -4), size

    def explore(self, function: Function) -> Tally:
        rng, tally = random.Random(f"{SEED} {function.address}"), Tally(function.address)
        inside = self.processor.inside = ((function.address, function.end), *self.pure)
        kept: list[tuple[Case, list[tuple[int, int]]]] = []
        for _ in range(TRIES):
            case = self._case(rng, kept)
            if self.processor.is_worn:
                self.processor.close()
                gc.collect()
                self.processor = Processor(self.setting, inside)
            outcome = self.processor.run(function.address, function.is_thumb, case)
            if outcome.fault is None:
                tally.valid += 1
            else:
                tally.faults[outcome.fault] += 1
                calls = (event for event in outcome.events if isinstance(event, Call))
                gave = any(isinstance(value, tuple) for call in calls for value in call.arguments)
                tally.is_filled = tally.is_filled or outcome.fault == UNDEFINED and gave
            if len(kept) < MOST_KEPT:
                owner = self.game.module(self.module)
                kept.append((case, [cell for cell in self.processor.reads if owner.owner(cell[0]) is None and cell[0] < LAST_PAGE]))
        return tally


def survey(session: Session, module: str) -> dict:
    game, state = session.game, session.state(module)
    functions = functions_of_the_game(game, module)
    chunks = [functions[at : at + CHUNK] for at in range(0, len(functions), CHUNK)]

    def work(rank: int) -> list[Tally]:
        explorer = Explorer(game, module, state)
        return [explorer.explore(function) for function in chunks[rank]]

    tallies = sorted(_gathered(each_apart(work, range(len(chunks)), session.choice.jobs)), key=lambda each: each.address)
    return {
        "schema": 1,
        "module": module,
        "functions": len(functions),
        "never_valid": [
            {"address": f"{each.address:#010x}", "faults": dict(sorted(each.faults.items()))} for each in tallies if not each.valid
        ],
        "rarely_valid": [f"{each.address:#010x}" for each in tallies if 0 < each.valid < TRIES // 10],
        "stack_filled": [f"{each.address:#010x}" for each in tallies if each.is_filled],
    }


def _gathered(answers: Iterator[tuple[int, list[Tally] | None, str]]) -> Iterator[Tally]:
    for rank, tallies, cause in answers:
        if tallies is None:
            raise Refused("reach", 0, f"the functions of chunk {rank} are lost: {cause}")
        yield from tallies
