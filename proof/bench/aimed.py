from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

WORD = 4
OWN = (0, 0)


@dataclass(frozen=True)
class Aim:
    place: tuple[int, int]
    shown: tuple[int | None, ...] = ()


@dataclass(frozen=True)
class Stored:
    value: int
    entry: int
    depth: int

    @property
    def place(self) -> tuple[int, int]:
        return (self.entry, self.depth - self.value) if self.value < self.depth else OWN


def told_by(stored: Stored | None, value: int) -> int | tuple[int, int]:
    return value if stored is None or stored.value != value else stored.place


def aims_of(aimed: Mapping[int, Stored], now: Mapping[int, int], shown: Callable[[int], tuple[int | None, ...]]) -> dict[int, Aim]:
    return {
        address: Aim(stored.place, shown(stored.value) if stored.place == OWN else ())
        for address, stored in aimed.items()
        if all(now.get(address + rank) == byte for rank, byte in enumerate(stored.value.to_bytes(WORD, "little")))
    }


def same_aim(first: Aim, second: Aim) -> bool:
    return first.place == second.place and len(first.shown) == len(second.shown) and all(
        left is None or left == right for left, right in zip(first.shown, second.shown, strict=True)
    )


def bytes_apart(
    first: Mapping[int, int], second: Mapping[int, int], theirs: Mapping[int, Aim], ours: Mapping[int, Aim]
) -> list[tuple[int, int]]:
    if first == second:
        return []
    apart = set(first.items()) ^ set(second.items())
    same = {word for word, aim in theirs.items() if word in ours and same_aim(aim, ours[word])}
    excused = {word + rank for word in same for rank in range(WORD)}
    return sorted(each for each in apart if each[0] not in excused)
