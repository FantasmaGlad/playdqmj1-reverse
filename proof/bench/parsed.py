from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass

from bench.source import Edit, Fault, Token, bodies_of, tokens_of

OPENING, CLOSING = frozenset("([{"), frozenset(")]}")


@dataclass(frozen=True)
class File:
    path: str
    text: str
    tokens: list[Token]
    bodies: dict[str, tuple[int, int]]

    def fault(self, name: str, first: int, last: int, text: str, shown: str = "") -> Fault:
        start, end, _ = self.edit(first, last, text)
        held = " ".join(self.text[start:end].split())
        return Fault(name, start, end, text, self.text.count("\n", 0, start) + 1, shown or f"{held} becomes {text or 'nothing'}", self.path)

    def edit(self, first: int, last: int, text: str) -> Edit:
        start = self.tokens[first].start
        return start, self.tokens[last - 1].end if last > first else start, text

    def closing(self, first: int) -> int:
        depth = 0
        for rank in range(first, len(self.tokens)):
            depth += (self.tokens[rank].text in OPENING) - (self.tokens[rank].text in CLOSING)
            if not depth:
                return rank
        return len(self.tokens) - 1

    def opening(self, last: int) -> int:
        depth = 0
        for rank in range(last, -1, -1):
            depth += (self.tokens[rank].text in CLOSING) - (self.tokens[rank].text in OPENING)
            if not depth:
                return rank
        return 0

    def parts(self, first: int) -> Iterator[tuple[int, int]]:
        last, low, rank = self.closing(first), first + 1, first + 1
        while rank < last:
            if self.tokens[rank].text == ",":
                yield low, rank
                low = rank + 1
            rank = self.closing(rank) + 1 if self.tokens[rank].text in OPENING else rank + 1
        if low < last:
            yield low, last

    def head(self, first: int) -> tuple[int, int]:
        named = self.opening(first - 2) - 1
        low = named
        while low and self.tokens[low - 1].text not in (";", "}"):
            low -= 1
        return low, named

    def lines_of(self, first: int, last: int) -> range:
        ends = (self.tokens[self.head(first)[0]].start, self.tokens[last].end)
        low, high = (self.text.count("\n", 0, at) + 1 for at in ends)
        return range(low, high + 1)

    def table_before(self, rank: int) -> str:
        first = rank
        while first and self.tokens[first - 1].text not in (";", "{", "}"):
            first -= 1
        pairs = zip(self.tokens[first:rank], self.tokens[first + 1 : rank], strict=False)
        return next((name.text for name, after in pairs if name.kind == "name" and after.text == "["), "")

    def has(self, first: int, last: int, texts: Collection[str]) -> bool:
        return any(each.text in texts for each in self.tokens[first:last])


def file_of(path: str, text: str) -> File:
    tokens = tokens_of(text)
    return File(path, text, tokens, bodies_of(tokens))
