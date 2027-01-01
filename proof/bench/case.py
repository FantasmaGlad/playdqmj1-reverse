from __future__ import annotations

from dataclasses import dataclass, field

from bench.aimed import Aim

UNDEFINED, ENDLESS = "undefined", "endless"
ANSWERS, FILLS, FILL, DEVICES = 12, 4, 32, 8

type Cell = tuple[int, int, int]
type Told = int | tuple[int, int]


def with_answer(answers: tuple[int, ...], rank: int, value: int) -> tuple[int, ...]:
    whole = answers * (rank // len(answers) + 1)
    return (*whole[:rank], value, *whole[rank + 1 :])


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
    aims: dict[int, Aim] = field(default_factory=dict, compare=False)
    is_whole: bool = field(default=True, compare=False)


@dataclass(frozen=True)
class Access:
    kind: str
    address: int
    size: int
    value: int
    memory: dict[int, int] | None = None
    aims: dict[int, Aim] = field(default_factory=dict, compare=False)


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
    is_cut: bool = False
    is_alone: bool = False
    aims: dict[int, Aim] = field(default_factory=dict)
    log: list[tuple[int, int, int, Told]] = field(default_factory=list)
    base: dict[int, int] = field(default_factory=dict)

    @property
    def is_measured(self) -> bool:
        return not self.fault or self.fault == UNDEFINED and self.is_cut


@dataclass(frozen=True)
class Verdict:
    case: Case
    original: Outcome
    ours: Outcome | None
    difference: str | None
    discarded: str | None
    cells: list[tuple[int, int]]

    @property
    def is_partial(self) -> bool:
        return self.discarded is not None and self.original.is_cut and self.ours is not None
