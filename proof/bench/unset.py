from __future__ import annotations

import functools
from collections.abc import Iterable
from typing import TYPE_CHECKING

from unicorn import UC_HOOK_CODE, Uc
from unicorn import arm_const as names

from bench.decode import Code
from bench.early import Early

if TYPE_CHECKING:
    from bench.gamemap import Function
    from bench.machine import Processor
    from bench.subject import Subject

SLOT = "stack-"
PASSED = ("r2", "r3")


def row_of(function: str, place: str) -> str:
    return f"unset {function} {place}"


def registers_in(places: Iterable[str]) -> frozenset[str]:
    return frozenset(each for each in places if not each.startswith(SLOT) and each not in PASSED)


def slots_in(function: str, places: Iterable[str]) -> dict[int, str]:
    return {int(each.removeprefix(SLOT)): row_of(function, each) for each in places if each.startswith(SLOT)}


class Called:
    def __init__(self, processor: Processor, name: str, code: Code, places: frozenset[str]) -> None:
        self.processor, self.slots = processor, slots_in(name, places)
        start, registers = code.function.address, tuple(sorted(registers_in(places)))
        processor.hook(UC_HOOK_CODE, self._on_entry, start, start)
        self.early = Early(processor, code, registers, {each: row_of(name, each) for each in registers}, True)

    def _on_entry(self, uc: Uc, _address: int, _size: int, _data: object) -> None:
        top = uc.reg_read(names.UC_ARM_REG_SP)
        self.processor.leave_below(top)
        self.early.enter(top)
        self.processor.lent |= {top - depth: row for depth, row in self.slots.items()}


class Watched:
    def __init__(self, own: Early | None, called: tuple[Called, ...]) -> None:
        self.own, self.called = own, called

    @property
    def found(self) -> dict[str, int]:
        return {} if self.own is None else self.own.found

    def begin(self) -> None:
        for each in (*(() if self.own is None else (self.own,)), *(each.early for each in self.called)):
            each.begin()


class Unset:
    def __init__(self, subject: Subject) -> None:
        self.subject, self.lines = subject, subject.bench.bounds.unset
        self.places = frozenset(self.lines.get(subject.name, ()))

    @functools.cached_property
    def _called(self) -> tuple[tuple[str, Code], ...]:
        subject, bench = self.subject, self.subject.bench
        found = []
        for name in sorted(self.lines.keys() - {subject.name}) if subject.through else ():
            module, address = bench.symbols.by_name[name].place
            function: Function | None = subject.callee(address) if module in subject.modules else None
            if function is not None and function.module == module:
                found.append((name, Code(function, bench.images.part(module, address, function.size))))
        return tuple(found)

    def watched(self) -> Watched | None:
        subject, name = self.subject, self.subject.name
        processor, excused = subject.original, registers_in(self.places)
        unusual = () if subject.through else subject.function.flow.unusual
        registers = tuple(dict.fromkeys((*unusual, *sorted(excused))))
        own = Early(processor, subject.code, registers, {each: row_of(name, each) for each in excused}) if registers else None
        processor.unset = slots_in(name, self.places)
        processor.unpassed = {rank: row_of(name, each) for rank, each in enumerate(PASSED, 2) if each in self.places}
        called = tuple(Called(processor, each, code, frozenset(self.lines[each])) for each, code in self._called)
        return Watched(own, called) if own is not None or called else None

    def never_read(self, touched: Iterable[str]) -> list[str]:
        rows = {row_of(self.subject.name, each) for each in self.places}
        return [f"{row} is justified and no case reads it" for row in sorted(rows - set(touched))]
