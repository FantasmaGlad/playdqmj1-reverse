from __future__ import annotations

from collections.abc import Iterator

from bench.parsed import CLOSING, OPENING, File
from bench.source import Edit
from bench.widths import Typed

INTO = frozenset((".", "->"))
CHANGING = frozenset(("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "++", "--"))

type Own = tuple[File, str, int, int]
type Away = tuple[str, Edit]


class Unfollowed(Exception):
    pass


def cast_of(file: File, found: Typed) -> str:
    return f"({file.text[file.tokens[found.first].start : file.tokens[found.last - 1].end]})"


class Restored:
    def __init__(self, own: list[Own]) -> None:
        self.own = own

    def returned(self, name: str, cast: str) -> tuple[Away, ...]:
        found = []
        for file, _, first, last in self.own:
            for rank in range(first, last):
                if file.tokens[rank].text == name:
                    if file.tokens[rank + 1].text != "(":
                        return ()
                    found.append((file.path, file.edit(rank, rank, cast)))
        return tuple(found)

    def held(self, own: Own, name: str, cast: str) -> tuple[Away, ...]:
        file, _, first, last = own
        try:
            return tuple(self._written(file, first, last, name, cast, False))
        except Unfollowed:
            return ()

    def given(self, own: Own, name: str, at: int, cast: str) -> tuple[Away, ...]:
        try:
            return *self._arguments(own[1], at, cast), *self._written(own[0], own[2], own[3], name, cast, False)
        except Unfollowed:
            return ()

    def carried(self, name: str, cast: str) -> tuple[Away, ...]:
        try:
            if any(self._is_listed(file, rank) for file, _, first, last in self.own for rank in range(first, last)):
                return ()
            return tuple(each for file, _, first, last in self.own for each in self._written(file, first, last, name, cast, True))
        except Unfollowed:
            return ()

    def _arguments(self, name: str, at: int, cast: str) -> Iterator[Away]:
        for file, _, first, last in self.own:
            for rank in range(first, last):
                if file.tokens[rank].text != name:
                    continue
                parts = list(file.parts(rank + 1)) if file.tokens[rank + 1].text == "(" else []
                if at >= len(parts):
                    raise Unfollowed
                yield from self._around(file, *parts[at], cast)

    @staticmethod
    def _around(file: File, low: int, high: int, cast: str) -> Iterator[Away]:
        yield file.path, file.edit(low, low, f"{cast}(")
        end = file.tokens[high - 1].end
        yield file.path, (end, end, ")")

    @staticmethod
    def _is_listed(file: File, rank: int) -> bool:
        tokens = file.tokens
        if tokens[rank].text != "{" or tokens[rank - 1].text not in ("=", ")", "{", ","):
            return False
        is_block = tokens[rank - 1].text == ")" and any(each.text in (";", "{") for each in tokens[rank : file.closing(rank)][1:])
        is_plain = tokens[rank + 1].text in (".", "}") or tokens[rank + 1].text == "0" and tokens[rank + 2].text == "}"
        return not is_block and not is_plain

    def _written(self, file: File, first: int, last: int, name: str, cast: str, is_field: bool) -> Iterator[Away]:
        tokens = file.tokens
        for rank in range(first, last):
            if tokens[rank].text != name or (tokens[rank - 1].text in INTO) is not is_field:
                continue
            after, start = rank + 1, self._start(file, rank)
            while tokens[after].text == "[":
                after = file.closing(after) + 1
            if tokens[after].text in CHANGING or tokens[start - 1].text in ("&", "++", "--"):
                raise Unfollowed
            if tokens[after].text == "=" and tokens[after + 1].text != "{":
                yield from self._around(file, after + 1, self._end(file, after + 1), cast)
            elif tokens[after].text == "=" and after > rank + 1 and tokens[after + 2].text not in ("}", "0"):
                raise Unfollowed

    @staticmethod
    def _start(file: File, rank: int) -> int:
        while file.tokens[rank - 1].text in INTO:
            rank -= 2
            while file.tokens[rank].text in CLOSING:
                rank = file.opening(rank) - (file.tokens[file.opening(rank) - 1].kind == "name")
        return rank

    @staticmethod
    def _end(file: File, rank: int) -> int:
        while file.tokens[rank].text not in (";", ",") and file.tokens[rank].text not in CLOSING:
            rank = file.closing(rank) + 1 if file.tokens[rank].text in OPENING else rank + 1
        return rank
