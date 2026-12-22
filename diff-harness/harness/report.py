from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

ABSENT = "absent"
SHOWN_DIFFERENCES = 6


class Difference(NamedTuple):
    name: str
    expected: str
    actual: str

    def __str__(self) -> str:
        return f"{self.name}: expected {self.expected}, got {self.actual}"


@dataclass(frozen=True)
class Divergence:
    case: str
    place: str
    differences: tuple[Difference, ...]
    fallback: str = ""

    def text(self) -> str:
        shown = "; ".join(map(str, self.differences[:SHOWN_DIFFERENCES]))
        hidden = len(self.differences) - SHOWN_DIFFERENCES
        more = f"; {hidden} more" if hidden > 0 else ""
        name = f" {self.fallback}" if self.fallback else ""
        return f"{self.place}{name}: {shown}{more}"


@dataclass
class Outcome:
    counts: Counter[str] = field(default_factory=Counter)
    divergences: list[Divergence] = field(default_factory=list)
    notes: dict[str, list[str]] = field(default_factory=dict)

    def absorb(self, other: Outcome) -> None:
        self.counts.update(other.counts)
        self.notes |= other.notes
        self.divergences += other.divergences


def compare(
    expected: Mapping[str, object], actual: Mapping[str, object]
) -> tuple[Difference, ...]:
    if expected == actual:
        return ()
    names = [*expected, *(name for name in actual if name not in expected)]
    pairs = ((name, expected.get(name, ABSENT), actual.get(name, ABSENT)) for name in names)
    return tuple(
        Difference(name, str(wanted), str(found))
        for name, wanted, found in pairs
        if str(wanted) != str(found)
    )


def fault(case: str, place: str, error: Exception) -> Divergence:
    return Divergence(case, place, (Difference("run", "a result", str(error)),))


def pairs(counts: Iterable[tuple[str, object]]) -> str:
    return " ".join(f"{name}={value}" for name, value in counts)
