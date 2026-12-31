from __future__ import annotations

import functools
import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import replace

from bench.contracts import Contracts, declared
from bench.inventory import Inventory, Kept
from bench.parsed import CLOSING, OPENING, File
from bench.pointed import Pointed
from bench.restored import Restored, cast_of
from bench.source import KEYWORDS, Edit, Fault, Token, number_of
from bench.widest import GROUPS
from bench.widths import NAMED, QUALIFIERS, WORD, WRITTEN, Typed, is_cast, is_declaring, types_in

FEWEST_BITS, MOST_BITS = 8, 16
TIGHTER = frozenset(("*", "/", "%", "+", "-", "<<", ">>", "<", "<=", ">", ">=", "==", "!="))
ENDS_OF_STATEMENT = frozenset((";", ",", ")"))

CONSTANT = re.compile(r"^[ \t]*(?:#[ \t]*define[ \t]+)?([A-Za-z_]\w*)(?:[ \t]*=[ \t]*|[ \t]+)\(?(0[xX][0-9a-fA-F]+|0[bB][01]+|\d+)[uUlL]*\)?[ \t]*,?[ \t]*$", re.MULTILINE)

type Own = tuple[File, str, int, int]


def _is_low_mask(token: Token, constants: Mapping[str, int]) -> bool:
    if token.text not in constants and (token.kind != "number" or "." in token.text):
        return False
    value = constants[token.text] if token.text in constants else number_of(token.text)
    return not value & value + 1 and FEWEST_BITS <= value.bit_length() <= MOST_BITS


class Wider:
    def __init__(self, files: list[File], own: list[Own], proved: str, game: Collection[str] = ()) -> None:
        self.files, self.own, self.proved = files, own, proved
        self.restored = Restored(own, files)
        self.constants = {name: number_of(value) for each in files for name, value in CONSTANT.findall(each.text)}
        self.named = NAMED | dict(self._names())
        self.used = {token.text for file, name, first, last in own for token in file.tokens[file.head(first)[0] : last]}
        self.helpers = {(file.path, name): (first, last) for file, name, first, last in own if self._is_helper(file, name, first)}
        self.pointed = Pointed(files, own, self.used, self.named)
        self.contracts = Contracts(own, proved, game, self._groups()).groups
        self.held = self._held() - self.contracts

    @functools.cached_property
    def unknown(self) -> list[str]:
        planted: dict[str, list[tuple[int, int]]] = {}
        for path, (start, end, _) in (each for fault in self.faults() for each in fault.places):
            planted.setdefault(path, []).append((start, end))
        return Inventory(self.files, self.own, self.proved, Kept(self.named, planted, self.contracts)).unknown()

    def faults(self) -> Iterator[Fault]:
        for file, name, first, last in self.own:
            for fault in (*self._returned(file, name, first), *self._declared(file, name, first, last), *self.masks(file, name, first, last)):
                yield replace(fault, is_width=True)
        for file in self.files:
            yield from (replace(fault, is_width=True) for fault in self._fields(file))

    def _types(self, file: File, first: int, last: int) -> Iterator[Typed]:
        return types_in(file.tokens, first, last, self.named)

    def _names(self) -> Iterator[tuple[str, tuple[int, bool]]]:
        for file in self.files:
            for rank, token in enumerate(file.tokens):
                found = next(types_in(file.tokens, rank + 1, rank + 2), None) if token.text == "typedef" else None
                if found is not None and found.width.is_narrow and file.tokens[found.last].kind == "name" and file.tokens[found.last + 1].text == ";":
                    yield file.tokens[found.last].text, (found.width.bits, found.width.is_signed)

    def _is_helper(self, file: File, name: str, first: int) -> bool:
        return name != self.proved and file.has(*file.head(first), ("static",))

    def _groups(self) -> dict[str, dict[str, tuple[str, int]]]:
        return {
            file.tokens[rank + 1].text: declared(file, rank + 3, file.closing(rank + 2))
            for file in self.files for rank in range(len(file.tokens) - 2) if self._is_defined(file, rank)
        }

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
                for found in self._types(file, rank + 3, file.closing(rank + 2)):
                    if not is_declaring(file.tokens, found):
                        continue
                    if file.tokens[found.last + 1].text == ":":
                        yield from self._bits(file, name, found)
                    elif found.width.is_narrow:
                        yield replace(self._widened(file, name, found), restored=self._carried(file, found))

    def _carried(self, file: File, found: Typed) -> tuple[tuple[str, Edit], ...]:
        named = self._named(file, found)
        after, depth = self._declarator(file, found, named)
        return self.restored.carried(named, cast_of(file, found), depth) if file.tokens[after].text == ";" else ()

    @staticmethod
    def _declarator(file: File, found: Typed, named: str) -> tuple[int, int]:
        after, depth = next(rank for rank in range(found.last, len(file.tokens)) if file.tokens[rank].text == named) + 1, 0
        while file.tokens[after].text == "[":
            after, depth = file.closing(after) + 1, depth + 1
        return after, depth

    @staticmethod
    def _bits(file: File, name: str, found: Typed) -> Iterator[Fault]:
        named, count = file.tokens[found.last].text, file.tokens[found.last + 2]
        if count.kind == "number" and number_of(count.text) < WORD:
            texts = (f"{each.text} {named}" for each in (found.width.widened(), found.width.other()))
            yield replace(file.fault(name, found.first, found.last + 3, next(texts)), others=tuple(texts))

    @staticmethod
    def _widened(file: File, name: str, found: Typed) -> Fault:
        return replace(file.fault(name, found.first, found.last, found.width.widened().text), others=(found.width.other().text,))

    def _returned(self, file: File, name: str, first: int) -> Iterator[Fault]:
        if (file.path, name) in self.helpers:
            low, named = file.head(first)
            for found in self._types(file, low, named):
                if found.width.is_narrow and all(each.text in QUALIFIERS for each in file.tokens[found.last : named]):
                    aims = tuple(self._pointers(found)) if self._is_aimed_at(name) else ()
                    yield replace(self._widened(file, name, found), away=aims, restored=() if aims else self.restored.returned(name, cast_of(file, found)))

    def _is_aimed_at(self, name: str) -> bool:
        return any(
            token.text == name and file.tokens[rank + 1].text != "(" for file, _, first, last in self.own for rank, token in enumerate(file.tokens[first:last], first)
        )

    def _pointers(self, wanted: Typed) -> Iterator[tuple[str, Edit]]:
        for file in self.files:
            spans = [(file.head(first)[0], last) for each, _, first, last in self.own if each is file]
            for found in self._types(file, 0, len(file.tokens) - 3):
                after = file.tokens[found.last : found.last + 4]
                if found.width != wanted.width or [each.text for each in after[:2]] != ["(", "*"]:
                    continue
                if any(low <= found.first < last for low, last in spans) or next((each.text for each in after if each.kind == "name"), "") in self.used:
                    yield file.path, file.edit(found.first, found.last, found.width.widened().text)
        for (path, name), (first, _) in self.helpers.items():
            file = next(each for each in self.files if each.path == path)
            for found in self._types(file, *file.head(first)) if self._is_aimed_at(name) else ():
                if found.width == wanted.width and file.tokens[found.last].text != "*":
                    yield path, file.edit(found.first, found.last, found.width.widened().text)

    def _declared(self, file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        close = first - 2
        given = () if name == self.proved else self._types(file, file.opening(close), close)
        for found in (*given, *self._types(file, first, last)):
            if is_declaring(file.tokens, found):
                if found.width.is_narrow:
                    own = file, name, first, last
                    aims = tuple(dict.fromkeys(self._aims(file, (first, last), self._named(file, found), found, set())))
                    also = tuple(edit for path, edit in aims if path == file.path)
                    away = tuple(each for each in aims if each[0] != file.path) + (tuple(dict.fromkeys(self._passed(own, found))) if found.first < first else ())
                    is_only_read = bool(aims) and self._is_only_read(own, self._named(file, found))
                    restored = self._cast(own, found, is_only_read) if is_only_read or not aims else ()
                    yield replace(self._widened(file, name, found), also=also, away=away, restored=restored)
            elif found.first > first and is_cast(file.tokens, found):
                others = (f"({WRITTEN[WORD, False]})", f"({WRITTEN[WORD, True]})") if found.width.is_narrow else ()
                yield replace(file.fault(name, found.first - 1, found.last + 1, ""), others=others)

    def _passed(self, own: Own, found: Typed) -> Iterator[tuple[str, Edit]]:
        file, name, first, _ = own
        if (file.path, name) not in self.helpers or not self._is_aimed_at(name):
            return
        parts = list(file.parts(file.opening(first - 2)))
        at = next(rank for rank, (low, high) in enumerate(parts) if low <= found.first < high)
        aimed = [(each, start) for each, other, start, _ in self.own if (each.path, other) in self.helpers and self._is_aimed_at(other)]
        place = file.path, file.edit(found.first, found.last, found.width.widened().text)
        yield from (each for each in self.pointed.given(at, len(parts), found, aimed) if each != place)

    def _body(self, file: File, rank: int) -> Own | None:
        if file.tokens[rank + 1].text != "(":
            return None
        found = [each for each in self.own if each[1] == file.tokens[rank].text and (each[0].path, each[1]) in self.helpers]
        return next((each for each in found if each[0] is file), found[0] if found else None)

    def _is_only_read(self, own: Own, name: str) -> bool:
        file, _, first, last = own
        tokens, lent = file.tokens, 0
        for rank in range(first, last):
            body = self._body(file, rank)
            if body is not None:
                given = [body[0].tokens[low].text == "const" for low, _ in body[0].parts(body[0].opening(body[2] - 2))]
                parts = [[each.text for each in tokens[low:high]] for low, high in file.parts(rank + 1)]
                lent += sum(is_read and part == ["&", name] for is_read, part in zip(given, parts, strict=False))
        found = [tokens[rank + 1].text for rank in range(first, last) if tokens[rank].text == name]
        taken = sum(tokens[rank].text == "&" and tokens[rank + 1].text == name for rank in range(first, last))
        return 0 < lent == taken and "[" not in found

    def _cast(self, own: Own, found: Typed, is_only_read: bool = False) -> tuple[tuple[str, Edit], ...]:
        file, _, first, _ = own
        named, cast = self._named(file, found), cast_of(file, found)
        if found.first < first:
            parts = file.parts(file.opening(first - 2))
            return self.restored.given(own, named, next(rank for rank, (low, high) in enumerate(parts) if low <= found.first < high), cast)
        at, held = self._declarator(file, found, named)
        depth = 0
        while depth or file.tokens[at].text not in (";", ","):
            depth += (file.tokens[at].text in OPENING) - (file.tokens[at].text in CLOSING)
            at += 1
        return self.restored.held(own, named, cast, held, is_only_read) if file.tokens[at].text == ";" else ()

    @staticmethod
    def _named(file: File, found: Typed) -> str:
        return next(each.text for each in file.tokens[found.last :] if each.kind == "name" and each.text not in KEYWORDS)

    def _aims(self, file: File, span: tuple[int, int], name: str, wanted: Typed, met: set[tuple[str, int]]) -> Iterator[tuple[str, Edit]]:
        tokens = file.tokens
        for rank in range(*span):
            body = self._body(file, rank)
            if body is None:
                continue
            aimed = body[0]
            parameters = list(aimed.parts(aimed.opening(body[2] - 2)))
            for at, (low, high) in enumerate(file.parts(rank + 1)):
                if (tokens[rank].text, at) in met or at >= len(parameters) or not self._is_address(tokens[low:high], name):
                    continue
                for found in self._types(aimed, *parameters[at]):
                    if found.width == wanted.width and (aimed.tokens[found.last].text == "*" or aimed.tokens[found.last + 1].text == "["):
                        met.add((tokens[rank].text, at))
                        yield aimed.path, aimed.edit(found.first, found.last, found.width.widened().text)
                        yield from self._aims(aimed, body[2:], self._named(aimed, found), wanted, met)

    @staticmethod
    def _is_address(given: list[Token], name: str) -> bool:
        texts = [each.text for each in given]
        return texts[:2] == ["&", name] or texts[:1] == [name] and texts[1:2] != ["["]

    def masks(self, file: File, name: str, first: int, last: int) -> Iterator[Fault]:
        tokens = file.tokens
        for rank in range(first, last):
            if not _is_low_mask(tokens[rank], self.constants):
                continue
            before, after = tokens[rank - 1].text, tokens[rank + 1].text
            if before == "&" and after not in TIGHTER or before == "&=" and after in ENDS_OF_STATEMENT:
                yield file.fault(name, rank - 1, rank + 1, "")
            elif after == "&" and before not in TIGHTER | {"~", "!"}:
                yield file.fault(name, rank, rank + 2, "")
