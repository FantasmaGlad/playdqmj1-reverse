from __future__ import annotations

import random
from collections.abc import Collection, Iterator

from bench.parsed import File
from bench.source import KEYWORDS, SWAPPED, Edit, Fault, number_of
from bench.wider import Wider

ORDERS = frozenset(("<", "<=", ">", ">="))
APART = ORDERS | {"!="}
DOWN = frozenset(("--", "-="))
NEARER, FARTHER = "-1 +", "1 +"


class Systematic:
    def __init__(self, files: list[File], functions: Collection[str], proved: str, rng: random.Random, game: Collection[str] = ()) -> None:
        self.files, self.rng = files, rng
        self.own = [(file, name, *span) for file in files for name, span in file.bodies.items() if name in functions]
        inside = [token for file, _, first, last in self.own for token in file.tokens[first:last]]
        self.names = {token.text for token in inside if token.kind == "name" and token.text not in KEYWORDS}
        self.wider = Wider(files, self.own, proved, game)

    def faults(self) -> list[Fault]:
        found: dict[tuple[str, tuple[Edit, ...]], Fault] = {}
        for fault in (*self.wider.faults(), *self._others()):
            found.setdefault(fault.edits, fault)
        return list(found.values())

    def _others(self) -> Iterator[Fault]:
        for file, name, first, last in self.own:
            yield from self._loops(file, name, first, last)
            yield from self._orders(file, name, first, last)
        for file in self.files:
            yield from self._tables(file)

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
