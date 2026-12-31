from __future__ import annotations

from dataclasses import dataclass, field

ANSWERS, FILLS, FILL, DEVICES = 12, 4, 32, 8

type Cell = tuple[int, int, int]


@dataclass(frozen=True)
class Case:
    registers: tuple[int, ...]
    stack: tuple[int, ...]
    answers: tuple[int, ...]
    fills: tuple[bytes, ...]
    devices: tuple[int, ...]
    poison: int
    is_lowered: bool = False
    is_long: bool = False
    memory: tuple[Cell, ...] = ()
    storm: dict[int, tuple[Cell, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Call:
    callee: int
    site: int
    arguments: tuple
    memory: dict[int, int]


@dataclass(frozen=True)
class Access:
    kind: str
    address: int
    size: int
    value: int
    memory: dict[int, int] | None = None


@dataclass
class Outcome:
    result: int
    high: int
    is_saved: bool
    memory: dict[int, int]
    events: list
    fault: str | None
    is_wild: bool
    is_escaped: bool = False


@dataclass(frozen=True)
class Verdict:
    case: Case
    original: Outcome
    ours: Outcome | None
    difference: str | None
    discarded: str | None
    cells: list[tuple[int, int]]
