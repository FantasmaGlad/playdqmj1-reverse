from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from bench.parsed import File
from bench.source import KEYWORDS
from bench.widest import GROUPS
from bench.widths import QUALIFIERS, typed_at

PLAIN = frozenset(("void", "bool", "_Bool", "float", "double"))
STARTS = frozenset((";", "{", "}", "(", ",", ")", ":"))
SEEN = "an object of the stack is seen through another type"

type Own = tuple[File, str, int, int]
type Named = Mapping[str, tuple[int, bool]]


@dataclass(frozen=True)
class Held:
    base: tuple[str, ...]
    level: int
    is_array: bool


class Views:
    def __init__(self, files: list[File], own: list[Own], named: Named, aliases: Mapping[str, bool]) -> None:
        self.own, self.named, self.aliases = own, named, aliases
        self.fields: dict[str, set[Held]] = {}
        self.of_tag: dict[tuple[tuple[str, ...], str], set[Held]] = {}
        for file in files:
            for rank, token in enumerate(file.tokens):
                if token.text in GROUPS:
                    opened = next((at for at in range(rank + 1, min(rank + 12, len(file.tokens))) if file.tokens[at].text in ("{", ";", ")", "*", "=")), rank)
                    for name, held in self._declared(file, opened + 1, file.closing(opened)) if file.tokens[opened].text == "{" else ():
                        self.fields.setdefault(name, set()).add(held)
                        self.of_tag.setdefault(((token.text, file.tokens[rank + 1].text), name), set()).add(held)

    def seen(self) -> Iterator[tuple[File, int]]:
        for file, _, first, last in self.own:
            known = dict(self._declared(file, file.head(first)[0], last))
            places = [(rank, each) for rank in range(first, last) if (each := self._address(file, rank, known)) is not None]
            aimed = {name for rank, _ in places if (name := self._left(file, rank)) in known and known[name].level}
            places += [(rank, known[file.tokens[rank].text].base) for rank in range(first, last) if file.tokens[rank].text in aimed and file.tokens[rank - 1].text not in (".", "->")]
            for rank, base in places:
                if self._is_other(file, rank, base, known):
                    yield file, rank

    def _type(self, file: File, rank: int) -> tuple[tuple[str, ...], int] | None:
        tokens = file.tokens
        while tokens[rank].text in QUALIFIERS | {"static"}:
            rank += 1
        found = typed_at(tokens, rank, self.named)
        if found is not None:
            return tuple(each.text for each in tokens[rank : found.last]), found.last
        if tokens[rank].text in GROUPS and tokens[rank + 1].kind == "name":
            return (tokens[rank].text, tokens[rank + 1].text), rank + 2
        return ((tokens[rank].text,), rank + 1) if tokens[rank].text in PLAIN or tokens[rank].text in self.aliases else None

    def _declared(self, file: File, first: int, last: int) -> Iterator[tuple[str, Held]]:
        tokens = file.tokens
        for rank in range(first, last):
            found = self._type(file, rank) if rank == first or tokens[rank - 1].text in STARTS else None
            at = last if found is None else found[1]
            while at < last:
                level = 0
                while tokens[at].text in QUALIFIERS | {"*"}:
                    level, at = level + (tokens[at].text == "*"), at + 1
                if tokens[at].kind != "name" or tokens[at].text in KEYWORDS:
                    break
                yield tokens[at].text, Held(found[0], level, tokens[at + 1].text == "[")
                while at < last and tokens[at].text not in (",", ";", ")"):
                    at = file.closing(at) + 1 if tokens[at].text in ("(", "[", "{") else at + 1
                if at >= last or tokens[at].text != "," or self._type(file, at + 1) is not None:
                    break
                at += 1

    def _address(self, file: File, rank: int, known: Mapping[str, Held]) -> tuple[str, ...] | None:
        tokens = file.tokens
        is_taken = tokens[rank].text == "&" and not (tokens[rank - 1].kind in ("name", "number") and tokens[rank - 1].text not in KEYWORDS or tokens[rank - 1].text == "]")
        at = rank + is_taken
        while is_taken and tokens[at].text == "(":
            at += 1
        held = known.get(tokens[at].text) if tokens[rank - 1].text not in (".", "->") else None
        if held is None or held.level and not held.is_array:
            return None
        at, found = at + 1, {held}
        while tokens[at].text in (".", "["):
            is_field = tokens[at].text == "."
            found = self._field(found, tokens[at + 1].text) if is_field else {Held(each.base, each.level, False) for each in found}
            at = at + 2 if is_field else file.closing(at) + 1
        if tokens[at].text == "->" or not is_taken and not any(each.is_array for each in found):
            return None
        return next(iter(found)).base if len(found) == 1 else ("",)

    def _field(self, holders: set[Held], name: str) -> set[Held]:
        found = [self.of_tag.get((each.base, name)) for each in holders]
        return set().union(*(each if each is not None else self.fields.get(name, set()) for each in found))

    @staticmethod
    def _left(file: File, rank: int) -> str:
        return file.tokens[rank - 2].text if file.tokens[rank - 1].text == "=" else ""

    def _is_other(self, file: File, rank: int, base: tuple[str, ...], known: Mapping[str, Held]) -> bool:
        tokens = file.tokens
        while tokens[rank - 1].text == "(" and (tokens[rank - 2].kind != "name" or tokens[rank - 2].text in KEYWORDS):
            rank -= 1
        if tokens[rank - 1].text == ")":
            opened = file.opening(rank - 1)
            found = self._type(file, opened + 1)
            return found is not None and all(each.text in QUALIFIERS | {"*"} for each in tokens[found[1] : rank - 1])
        name = self._left(file, rank)
        if name:
            targets = {known[name]} if name in known and tokens[rank - 3].text not in (".", "->") else self.fields.get(name, set())
            return any(each.base != base and (each.level or each.base[0] in self.aliases) for each in targets)
        return self._is_given(file, rank, base)

    def _is_given(self, file: File, rank: int, base: tuple[str, ...]) -> bool:
        opened = rank - 1
        while opened and file.tokens[opened].text not in ("(", "{", ";", "["):
            opened = file.opening(opened) - 1 if file.tokens[opened].text in (")", "]", "}") else opened - 1
        helper = next((each for each in self.own if each[1] == file.tokens[opened - 1].text), None)
        at = next((each for each, (low, _) in enumerate(file.parts(opened)) if low == rank), None) if file.tokens[opened].text == "(" else None
        if helper is None or at is None:
            return False
        parts = list(helper[0].parts(helper[0].opening(helper[2] - 2)))
        found = self._type(helper[0], parts[at][0]) if at < len(parts) else None
        return found is None or found[0] != base
