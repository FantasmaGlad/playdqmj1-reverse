from __future__ import annotations

from collections.abc import Iterator

from bench.parsed import CLOSING, OPENING, File
from bench.source import Edit
from bench.widths import Typed

INTO = frozenset((".", "->"))
CHANGING = frozenset(("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "++", "--"))

type Own = tuple[File, str, int, int]
type Away = tuple[str, Edit]

FITS = "__extension__ ({ __auto_type fits_ = ("


class Unfollowed(Exception):
    pass


def cast_of(file: File, found: Typed) -> str:
    return f"({file.text[file.tokens[found.first].start : file.tokens[found.last - 1].end]})"


def checks_of(restored: tuple[Away, ...]) -> tuple[Away, ...]:
    found: list[Away] = []
    for (path, (low, _, cast)), (_, (end, _, _)) in zip(restored[::2], restored[1::2], strict=False):
        if not cast.endswith(")("):
            return ()
        kept = f"{cast[:-1]}fits_"
        found += ((path, (low, low, FITS)), (path, (end, end, f"); if (fits_ != {kept}) __builtin_trap(); {kept}; }})")))
    return tuple(found)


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

    def held(self, own: Own, name: str, cast: str, is_only_read: bool = False) -> tuple[Away, ...]:
        file, _, first, last = own
        try:
            return tuple(self._written(file, first, last, name, cast, False, is_only_read))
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
        for own in self.own:
            yield from self._called(own, name, at, cast, set())

    def _called(self, own: Own, name: str, at: int, cast: str, met: set[tuple[str, str]]) -> Iterator[Away]:
        file, _, first, last = own
        for rank in range(first, last):
            if file.tokens[rank].text != name or file.tokens[rank - 1].text in INTO:
                continue
            if file.tokens[rank + 1].text != "(":
                yield from self._handed(file, rank, at, cast, met)
                continue
            parts = list(file.parts(rank + 1))
            if at >= len(parts):
                raise Unfollowed
            yield from self._around(file, *parts[at], cast)

    def _handed(self, file: File, rank: int, at: int, cast: str, met: set[tuple[str, str]]) -> Iterator[Away]:
        opened = rank - 1
        while file.tokens[opened].text not in ("(", "{", ";"):
            opened = file.opening(opened) - 1 if file.tokens[opened].text in CLOSING else opened - 1
        place = next((each for each, span in enumerate(file.parts(opened)) if span == (rank, rank + 1)), None)
        helper = next((each for each in self.own if each[1] == file.tokens[opened - 1].text), None)
        if file.tokens[opened].text != "(" or place is None or helper is None:
            raise Unfollowed
        given = list(helper[0].parts(helper[0].opening(helper[2] - 2)))
        if place >= len(given):
            raise Unfollowed
        named = self._parameter(helper[0], *given[place])
        if (helper[1], named) not in met:
            met.add((helper[1], named))
            yield from self._called(helper, named, at, cast, met)

    @staticmethod
    def _parameter(file: File, low: int, high: int) -> str:
        aimed = (file.tokens[rank + 2].text for rank in range(low, high - 2) if [each.text for each in file.tokens[rank : rank + 2]] == ["(", "*"])
        return next(aimed, file.tokens[high - 1].text)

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

    def _written(self, file: File, first: int, last: int, name: str, cast: str, is_field: bool, is_only_read: bool = False) -> Iterator[Away]:
        tokens = file.tokens
        for rank in range(first, last):
            if tokens[rank].text != name or (tokens[rank - 1].text in INTO) is not is_field:
                continue
            after, start = rank + 1, self._start(file, rank)
            while tokens[after].text == "[":
                after = file.closing(after) + 1
            if tokens[after].text in CHANGING or tokens[start - 1].text in ("++", "--") or tokens[start - 1].text == "&" and not is_only_read:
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
