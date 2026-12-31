from __future__ import annotations

from bench.case import Call, Outcome
from bench.comparison import LONG_CASE
from bench.flags import signed
from bench.layout import lay_out
from bench.subject import Subject

type Limit = tuple[int, int, int, str]


def _is_within(arguments: tuple, word: int, low: int, high: int) -> bool:
    value = arguments[word]
    return not isinstance(value, int) or low <= value <= high or low <= signed(value) <= high


class Broken:
    def __init__(self, subject: Subject) -> None:
        self.subject, self.bounds = subject, subject.bench.bounds
        self._called: dict[int, list[Limit]] = {}

    def told(self, original: Outcome) -> set[str]:
        subject, found = self.subject, set()
        if original.is_escaped:
            found.add("an address of the stack goes to memory: what it aims at is not compared")
        if subject.is_bottomless:
            found.add(f"cases make more than {LONG_CASE} calls and are not compared to the end: bound what they count")
        if subject.repairs.false_domains:
            found.add(f"a line of domains.txt is false in the memory of the state at {min(subject.repairs.false_domains):#010x}")
        limits, results = self.bounds.results.get(subject.name), (original.result, signed(original.result))
        if limits is not None and not original.fault and not any(limits[0] <= value <= limits[1] for value in results):
            found.add(f"result {subject.name} {limits[0]} {limits[1]} is false: the original gives another value")
        for event in original.events:
            if isinstance(event, Call):
                found |= {told for word, low, high, told in self._limits_of(event.callee) if not _is_within(event.arguments, word, low, high)}
        return found

    def _limits_of(self, callee: int) -> list[Limit]:
        if callee not in self._called:
            self._called[callee] = self._named_limits(self.subject.placed.targets.get(callee, ""))
        return self._called[callee]

    def _named_limits(self, name: str) -> list[Limit]:
        unit, limits = self.subject.bench.program.units.get(name), self.bounds.parameters
        if unit is None or not limits:
            return []
        prototype = unit.types.prototypes[name]
        ranks = [rank for rank in lay_out(prototype).ranks if rank >= 0]
        shift = len(set(ranks)) - len(prototype.names)
        return [
            (word, *limits[named], f"parameter {named} {limits[named][0]} {limits[named][1]} is false: {name} receives another value")
            for word, rank in enumerate(ranks)
            if rank >= shift and (named := prototype.names[rank - shift]) in limits
        ]
