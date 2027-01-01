from __future__ import annotations

from collections.abc import Callable

from bench.layout import Layout
from bench.states import State

DEVICES = ((0x04000000, 0x04002000), (0x04100000, 0x04100020))
MOST_INSTRUCTIONS = 200_000
MOST_CALLS = 32
GARBAGE = (0xBAD10001, 0xBAD10002, 0xBAD10003, 0xBAD1000C)


def is_device(address: int) -> bool:
    return any(low <= address < high for low, high in DEVICES)


class Setting:
    def __init__(self, state: State, program: bytes, known: frozenset[int], layouts: Callable[[int], Layout], through: bool) -> None:
        self.state, self.program, self.known, self.layouts, self.through = state, program, known, layouts, through
        self.cuts: frozenset[int] = frozenset()
        self.most_instructions = MOST_INSTRUCTIONS
        self.has_buffers = False
        self.is_constant: Callable[[int, int], bool] = lambda _address, _size: False
        self.formatted: frozenset[int] = frozenset()
        self.most_calls = MOST_CALLS
        self.runnable: tuple[tuple[int, int], ...] = ()
