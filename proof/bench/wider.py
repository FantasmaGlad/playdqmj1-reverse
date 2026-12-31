from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from bench.parsed import File
from bench.source import KEYWORDS, Edit, Fault, Token, number_of
from bench.widths import QUALIFIERS, Typed, is_cast, is_declaring, types_in

GROUPS = frozenset(("struct", "union"))
FEWEST_BITS, MOST_BITS = 8, 16
TIGHTER = frozenset(("*", "/", "%", "+", "-", "<<", ">>", "<", "<=", ">", ">=", "==", "!="))
ENDS_OF_STATEMENT = frozenset((";", ",", ")"))

type Own = tuple[File, str, int, int]


def _is_low_mask(token: Token) -> bool:
    if token.kind != "number" or "." in token.text:
        return False
    value = number_of(token.text)
    return not value & value + 1 and FEWEST_BITS <= value.bit_length() <= MOST_BITS


class Wider:
    def __init__(self, files: list[File], own: list[Own], proved: str) -> None:
        self.files, self.own, self.proved = files, own, proved
        self.helpers = {(file.path, name): (first, last) for file, name, first, last in own if self._is_helper(file, name, first)}
        self.held = self._held()

    def faults(self) -> Iterator[Fault]:
        for file, name, first, last in self.own:
            for fault in (*self._returned(file, name, first), *self._declared(file, name, first, last), *self._masks(file, name, first, last)):
                yield replace(fault, is_width=True)
        for file in self.files:
            yield from (replace(fault, is_width=True) for fault in self._fields(file))

    def _is_helper(self, file: File, name: str, first: int) -> bool:
        return name != self.proved and file.has(*file.head(first), ("static",))

    def _held(self) -> set[str]:
        carried: dict[str, set[str]] = {}
        for file in self.files:
            for rank in range(len(file.tokens) - 2):
                if self._is_defined(file, rank):
                    carried.setdefault(file.tokens[rank + 1].text, set()).update(self._by_value(file, rank + 3, file.closing(rank + 2)))
        found: set[str] = set()
        todo = [each for file, name, first, last in self.own for each in self._by_value(file, first if name == self.proved else file.head(first)[0], last)]
        while todo:
            name = todo.pop()
            if name not in found:
                found.add(name)
                todo += carried.get(name, ())
        return found

    @staticmethod
    def _is_defined(file: File, rank: int) -> bool:
        return file.tokens[rank].text in GROUPS and file.tokens[rank + 1].kind == "name" and file.tokens[rank + 2].text == "{"

    @staticmethod
    def _by_value(file: File, first: int, last: int) -> Iterator[str]:
        for rank in range(first, last - 2):
            group, name, after, then = file.tokens[rank : rank + 4]
            if group.text in GROUPS and name.kind == "name" and (after.kind == "name" or after.text == ")" and then.text == "{"):
                yield name.text

    def _fields(self, file: File) -> Iterator[Fault]:
        for rank in range(len(file.tokens) - 2):
            if self._is_defined(file, rank) and file.tokens[rank + 1].text in self.held:
                name = f"{file.tokens[rank].text} {file.tokens[rank + 1].text}"
                for found in types_in(file.tokens, rank + 3, file.closing(rank + 2)):
                    if found.width.is_narrow and is_declaring(file.tokens, found):
                        yield self._widened(file, name, found)

    @staticmethod
    def _widened(file: File, name: str, found: Typed) -> Fault:
        return file.fault(name, found.first, found.last, found.width.widened().text)

    def _returned(self, file: File, name: str, first: int) -> Iterator[Fault]:
        if (file.path, name) in self.helpers:
            low, named = file.head(first)
            for found in types_in(file.tokens, low, named):
                if found.width.is_narrow and all(each.text in QUALIFIERS for each in file.tokens[found.last : named]):
                    yield self._widened(file, name, found)

    def _declared(self, file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        close = first - 2
        for found in (*types_in(file.tokens, file.opening(close), close), *types_in(file.tokens, first, last)):
            if is_declaring(file.tokens, found):
                if found.width.is_narrow:
                    aims = self._aims(file, (first, last), self._named(file, found), found, set())
                    yield replace(self._widened(file, name, found), also=tuple(dict.fromkeys(aims)))
            elif found.first > first and is_cast(file.tokens, found):
                yield file.fault(name, found.first - 1, found.last + 1, "")

    @staticmethod
    def _named(file: File, found: Typed) -> str:
        return next(each.text for each in file.tokens[found.last :] if each.kind == "name" and each.text not in KEYWORDS)

    def _aims(self, file: File, span: tuple[int, int], name: str, wanted: Typed, met: set[tuple[str, int]]) -> Iterator[Edit]:
        tokens = file.tokens
        for rank in range(*span):
            body = self.helpers.get((file.path, tokens[rank].text)) if tokens[rank + 1].text == "(" else None
            if body is None:
                continue
            parameters = list(file.parts(file.opening(body[0] - 2)))
            for at, (low, high) in enumerate(file.parts(rank + 1)):
                if (tokens[rank].text, at) in met or at >= len(parameters) or not self._is_address(tokens[low:high], name):
                    continue
                for found in types_in(tokens, *parameters[at]):
                    if found.width == wanted.width and (tokens[found.last].text == "*" or tokens[found.last + 1].text == "["):
                        met.add((tokens[rank].text, at))
                        yield file.edit(found.first, found.last, found.width.widened().text)
                        yield from self._aims(file, body, self._named(file, found), wanted, met)

    @staticmethod
    def _is_address(given: list[Token], name: str) -> bool:
        texts = [each.text for each in given]
        return texts[:2] == ["&", name] or texts[:1] == [name] and texts[1:2] != ["["]

    @staticmethod
    def _masks(file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        tokens = file.tokens
        for rank in range(first, last):
            if not _is_low_mask(tokens[rank]):
                continue
            before, after = tokens[rank - 1].text, tokens[rank + 1].text
            if before == "&" and after not in TIGHTER or before == "&=" and after in ENDS_OF_STATEMENT:
                yield file.fault(name, rank - 1, rank + 1, "")
            elif after == "&" and before not in TIGHTER | {"~", "!"}:
                yield file.fault(name, rank, rank + 2, "")
