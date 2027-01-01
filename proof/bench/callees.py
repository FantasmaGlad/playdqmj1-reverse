from __future__ import annotations

import random
from collections.abc import Iterator
from pathlib import Path

from bench.case import FILL, FILLS, Case
from bench.checks import Remark
from bench.errors import Refused
from bench.gamemap import Function
from bench.given import Given, start_in
from bench.layout import REGISTERS, Layout, unknown
from bench.machine import WORD, Processor
from bench.objects import POINTERS
from bench.setting import Setting
from bench.states import State, states_with
from bench.types import Kind
from bench.workbench import Bench

PLAYED, MOST_DRAWN, NEAR = 1_000, 4_000, 4


def _drawn(kind: Kind, turn: int, rng: random.Random) -> int:
    if kind.form == "pointer":
        return rng.choice(POINTERS)
    span = kind.high - kind.low + 1
    if span <= PLAYED:
        return kind.low + turn % span
    edges = kind.low + rng.randrange(NEAR), kind.high - rng.randrange(NEAR), max(kind.low, 0) + rng.randrange(1 << 10)
    return rng.choice((*edges, rng.randint(kind.low, kind.high)))


class Callee:
    def __init__(self, bench: Bench, state: State, function: Function, layout: Layout) -> None:
        self.bench, self.state, self.function, self.layout = bench, state, function, layout
        modules = [bench.game.module(name) for name in state.modules]
        known = frozenset(address for module in modules for address in module.functions)
        self.setting = Setting(state, bytes(4), known, lambda _: unknown(REGISTERS), True)
        self.setting.runnable = tuple(module.code for module in modules if module.functions)

    def _kinds(self) -> tuple[Kind, ...]:
        kinds, given = self.layout.words, self.layout.given
        if given is None or given.within is None:
            return kinds
        low, high = given.within
        if not kinds or kinds[0].form != "integer" or not kinds[0].low <= low <= high <= kinds[0].high:
            raise Refused("ranges.txt", 0, f"{given.row}: the first argument is no integer that holds {low} to {high}")
        return kinds[0].within(low, high), *kinds[1:]

    def answers(self) -> Iterator[tuple[tuple[int, ...], int]]:
        rng, function, kinds = random.Random(self.function.address), self.function, self._kinds()
        processor = self._processor()
        for turn in range(MOST_DRAWN):
            words = tuple(_drawn(kind, turn if len(kinds) == 1 else rng.randrange(PLAYED), rng) for kind in kinds)
            whole = (*words, *(0,) * (REGISTERS - len(words)))
            case = Case(whole[:REGISTERS], whole[REGISTERS:], (0,), (bytes(FILL),) * FILLS, (0,), 0)
            outcome = processor.run(function.address, function.is_thumb, case, 4 * len(case.stack))
            if not outcome.fault:
                yield words, outcome.result
            if processor.is_worn:
                processor.close()
                processor = self._processor()
        processor.close()

    def _processor(self) -> Processor:
        return Processor(self.setting, ((self.function.address, self.function.end),))



def _layout(bench: Bench, name: str) -> Layout | None:
    for unit in bench.program.units.values():
        if name in unit.types.prototypes:
            return bench.bounds.layout(name, unit.types.prototypes[name])
    return None


def refusal_of(bench: Bench, state: State, given: Given, layout: Layout) -> str | None:
    function, start = bench.game.function(bench.symbols.by_name[given.name].place), start_in(state, given)
    if function is None or start is None:
        return f"the state {state.name} has no such table"
    played = 0
    for words, result in Callee(bench, state, function, layout).answers():
        if not given.holds(result, start):
            told = f"{result:#010x}, which is no row of the table" if result else "zero, which the line does not declare"
            return f"{given.name}({', '.join(f'{word & WORD:#x}' for word in words)}) gives {told}, in the state {state.name}"
        played += 1
        if played == PLAYED:
            return None
    return f"{played} of {MOST_DRAWN} calls of {given.name} end, {PLAYED} needed, in the state {state.name}"


def verify(bench: Bench, state: State, name: str) -> None:
    unit = bench.program.unit(name)
    for target in sorted(bench.bounds.rows.keys() & set(bench.program.place(name, unit).targets.values())):
        layout = bench.bounds.layout(target, unit.types.prototypes[target]) if target in unit.types.prototypes else _layout(bench, target)
        given = bench.bounds.rows[target]
        refusal = f"no C declares {target}" if layout is None else refusal_of(bench, state, given, layout)
        if refusal is not None:
            raise Refused(bench.bounds.folder / "ranges.txt", 0, f"{given.row}: {refusal}")


def remarks_of_rows(bench: Bench, root: Path | None) -> Iterator[Remark]:
    for name, given in sorted(bench.bounds.rows.items()):
        layout = _layout(bench, name)
        if layout is None:
            yield Remark("ROWS", name, "no C declares this function", True)
            continue
        if root is None:
            yield Remark("ROWS", name, "not played, no folder of states is named", False)
            continue
        states = [state for state in states_with(root, bench.symbols.by_name[name].module) if start_in(state, given) is not None]
        refusals = [refusal for state in states if (refusal := refusal_of(bench, state, given, layout)) is not None]
        for refusal in refusals:
            yield Remark("ROWS", name, refusal, True)
        if not states:
            yield Remark("ROWS", name, "no state has loaded the table", True)
        elif not refusals:
            yield Remark("ROWS", name, f"{PLAYED} answers of the original are rows, in {len(states)} state{'s' if len(states) > 1 else ''}", False)
