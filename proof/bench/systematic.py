from __future__ import annotations

import random
from collections.abc import Collection, Iterator
from dataclasses import dataclass

from bench.source import KEYWORDS, SWAPPED, Fault, Token, bodies_of, number_of, tokens_of
from bench.widths import Typed, is_cast, is_declaring, types_in

ORDERS = frozenset(("<", "<=", ">", ">="))
APART = ORDERS | {"!="}
OPENING, CLOSING = frozenset("([{"), frozenset(")]}")
DOWN = frozenset(("--", "-="))
NEARER, FARTHER = "-1 +", "1 +"


@dataclass(frozen=True)
class File:
    path: str
    text: str
    tokens: list[Token]
    bodies: dict[str, tuple[int, int]]

    def fault(self, name: str, first: int, last: int, text: str, shown: str = "") -> Fault:
        start = self.tokens[first].start
        end = self.tokens[last - 1].end if last > first else start
        held = " ".join(self.text[start:end].split())
        return Fault(name, start, end, text, self.text.count("\n", 0, start) + 1, shown or f"{held} becomes {text or 'nothing'}", self.path)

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


class Systematic:
    def __init__(self, files: list[File], functions: Collection[str], rng: random.Random) -> None:
        self.files, self.rng = files, rng
        self.own = [(file, name, *span) for file in files for name, span in file.bodies.items() if name in functions]
        inside = [(file.tokens[rank - 1], *file.tokens[rank : rank + 3]) for file, _, first, last in self.own for rank in range(first, last)]
        self.names = {token.text for _, token, *_ in inside if token.kind == "name" and token.text not in KEYWORDS}
        self.held = {name.text for _, token, name, *after in inside if token.text == "struct" and after and after[0].kind == "name"}

    def faults(self) -> list[Fault]:
        found: dict[tuple[str, int, int, str], Fault] = {}
        for file, name, first, last in self.own:
            for fault in (*self._loops(file, name, first, last), *self._orders(file, name, first, last), *self._widths(file, name, first, last)):
                found.setdefault((fault.path, fault.start, fault.end, fault.text), fault)
        for file in self.files:
            for fault in (*self._fields(file), *self._tables(file)):
                found.setdefault((fault.path, fault.start, fault.end, fault.text), fault)
        return list(found.values())

    @staticmethod
    def _orders(file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        for rank in range(first, last):
            if file.tokens[rank].text in ORDERS:
                yield file.fault(name, rank, rank + 1, SWAPPED[file.tokens[rank].text])

    def _loops(self, file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        for rank in range(first, last):
            if file.tokens[rank].text not in ("for", "while") or file.tokens[rank + 1].text != "(":
                continue
            low, high = rank + 2, file.closing(rank + 1)
            if file.tokens[rank].text == "while":
                yield from self._ends(file, name, (low, high), None)
                continue
            marks = [at for at in range(low, high) if file.tokens[at].text == ";"][:2]
            if len(marks) == 2:
                start = (low, marks[0]) if file.has(marks[1], high, DOWN) else None
                yield from self._ends(file, name, (marks[0] + 1, marks[1]), start)

    @staticmethod
    def _ends(file: File, name: str, condition: tuple[int, int], start: tuple[int, int] | None) -> Iterator[Fault]:
        low, high = condition
        signs = [rank for rank in range(low, high) if file.tokens[rank].text in APART]
        if not signs and start is not None:
            signs = [rank for rank in range(*start) if file.tokens[rank].text == "="]
        for rank in signs:
            bound = file.text[file.tokens[rank].start : file.tokens[rank + 1].end]
            for text, told in ((NEARER, "one less"), (FARTHER, "one more")):
                yield file.fault(name, rank + 1, rank + 1, f"{text} ", shown=f"the end of a loop, {bound}, becomes {told}")
        if not signs and file.has(low, high, DOWN):
            whole = file.text[file.tokens[low].start : file.tokens[high - 1].end]
            for text in (f"({whole}) > 1", f"({whole}) + 1"):
                yield file.fault(name, low, high, text)

    def _widths(self, file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        close = first - 2
        for found in types_in(file.tokens, file.opening(close), close):
            if is_declaring(file.tokens, found):
                yield from self._widened(file, name, found)
        for found in types_in(file.tokens, first, last):
            if is_declaring(file.tokens, found):
                yield from self._widened(file, name, found)
            elif is_cast(file.tokens, found):
                yield file.fault(name, found.first - 1, found.last + 1, "")

    @staticmethod
    def _widened(file: File, name: str, found: Typed) -> Iterator[Fault]:
        if found.width.is_narrow:
            yield file.fault(name, found.first, found.last, found.width.widened().text)

    def _fields(self, file: File) -> Iterator[Fault]:
        tokens = file.tokens
        for rank in range(len(tokens) - 2):
            if tokens[rank].text == "struct" and tokens[rank + 1].text in self.held and tokens[rank + 2].text == "{":
                for found in types_in(tokens, rank + 3, file.closing(rank + 2)):
                    if is_declaring(tokens, found):
                        yield from self._widened(file, f"struct {tokens[rank + 1].text}", found)

    def _tables(self, file: File) -> Iterator[Fault]:
        tokens = file.tokens
        inside = [(first, last) for each, _, first, last in self.own if each is file]
        for rank in range(3, len(tokens) - 1):
            name = file.table_before(rank) if tokens[rank].text == "{" and tokens[rank - 1].text == "=" else ""
            if not name:
                continue
            is_own = any(first <= rank < last for first, last in inside)
            if is_own or name in self.names and not any(first <= rank < last for first, last in file.bodies.values()):
                yield from self._entry(file, name, rank)

    def _entry(self, file: File, name: str, first: int) -> Iterator[Fault]:
        tokens, last = file.tokens, file.closing(first)
        entries = [
            rank for rank in range(first + 1, last)
            if tokens[rank - 1].text not in (".", "[") and tokens[rank + 1].text != "("
            and (tokens[rank].kind == "number" and "." not in tokens[rank].text or tokens[rank].kind == "name" and tokens[rank].text not in KEYWORDS)
        ]
        if not entries:
            return
        rank = self.rng.choice(entries)
        text = tokens[rank].text
        if tokens[rank].kind == "number":
            yield file.fault(name, rank, rank + 1, str(number_of(text) + 1))
            return
        others = sorted({tokens[each].text for each in entries if tokens[each].kind == "name"} - {text})
        yield file.fault(name, rank, rank + 1, self.rng.choice(others) if others else f"1 + {text}")
