from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from bench.errors import Refused
from bench.states import State

NULL_SHARE = 2


@dataclass(frozen=True)
class Given:
    name: str
    row: str
    base: int
    is_pointer: bool
    step: int
    count: int
    admits_null: bool = False
    within: tuple[int, int] | None = None

    @property
    def size(self) -> int:
        return self.step * self.count

    def start(self, read: Callable[[int, int], int]) -> int:
        return read(self.base, 4) if self.is_pointer else self.base

    def answer(self, value: int, start: int) -> int:
        if self.admits_null:
            if not value & (1 << NULL_SHARE) - 1:
                return 0
            value >>= NULL_SHARE
        return start + value % self.count * self.step

    def holds(self, address: int, start: int) -> bool:
        if not address:
            return self.admits_null
        past = address - start
        return 0 <= past < self.size and not past % self.step


def start_in(state: State, given: Given) -> int | None:
    def read(address: int, size: int) -> int:
        found = (content[address - low : address - low + size] for low, content in state.parts if low <= address <= low + len(content) - size)
        return int.from_bytes(next(found, b""), "little")

    start = given.start(read)
    is_held = any(low <= start and start + given.size <= low + len(content) for low, content in state.parts)
    return start if is_held and not start % 4 else None


def tables_in(state: State, asked: Iterable[Given | None]) -> Iterator[tuple[int, Given]]:
    for given in asked:
        start = None if given is None else start_in(state, given)
        if given is not None and start is None:
            raise Refused("ranges.txt", 0, f"{given.row}: the state {state.name} has no such table")
        if given is not None and start is not None:
            yield start, given
