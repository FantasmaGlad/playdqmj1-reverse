from __future__ import annotations

from dataclasses import dataclass

from bench.given import Given
from bench.types import VOID, WORD, WORD_KIND, Kind, Prototype

REGISTERS = 4
PADDING = Kind("padding", WORD, 0, (1 << 32) - 1)
LOW_HALF, HIGH_HALF = Kind("low half", WORD, 0, (1 << 32) - 1), Kind("high half", WORD, 0, (1 << 32) - 1)


@dataclass(frozen=True)
class Layout:
    result: Kind
    words: tuple[Kind, ...]
    ranks: tuple[int, ...]
    is_variadic: bool = False
    given: Given | None = None


def rank_of(argument: str) -> int:
    return int(argument[1:]) if argument.startswith("r") else REGISTERS + int(argument.removeprefix("stack"))


def lay_out(prototype: Prototype) -> Layout:
    result, words, ranks = prototype.result, [], []
    if result.form == "structure":
        if result.size > WORD:
            words.append(Kind("pointer", result.size))
            ranks.append(0)
            result = VOID
        else:
            result = WORD_KIND
    shift = len(words)
    for rank, kind in enumerate(prototype.parameters, shift):
        if kind.form == "wide":
            if len(words) % 2:
                words.append(PADDING)
                ranks.append(-1)
            pieces = [LOW_HALF, HIGH_HALF]
        elif kind.form == "structure":
            pieces = [WORD_KIND] * ((kind.size + WORD - 1) // WORD)
        else:
            pieces = [kind]
        words.extend(pieces)
        ranks.extend([rank] * len(pieces))
    return Layout(result, tuple(words), tuple(ranks), prototype.is_variadic)


def unknown(words: int) -> Layout:
    return Layout(WORD_KIND, (WORD_KIND,) * words, tuple(range(words)))
