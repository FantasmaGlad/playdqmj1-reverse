from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass

from bench.parsed import CLOSING, OPENING, File
from bench.source import KEYWORDS, tokens_of
from bench.views import SEEN, Views
from bench.widest import GROUPS
from bench.widths import QUALIFIERS, is_static, typed_at

DEFINED = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?:\([^)\n]*\))?((?:\\\n|[^\n])*)", re.MULTILINE)
ATTRIBUTE = "__attribute__"
SHOWN = 6
HARMLESS = frozenset("noinline noipa noclone always_inline unused used fallthrough aligned packed pure noreturn naked cold hot".split())
RESERVED = frozenset(("_Bool", "_Static_assert", "__asm__", "__volatile__", "__extension__", "__func__"))
STRANGE = frozenset("typeof typeof_unqual auto asm alignas constexpr thread_local".split())
BUILTIN = "__builtin_"
UNKNOWN = "a narrow type that no rule knows here"

type Own = tuple[File, str, int, int]
type Span = tuple[int, int]
type Site = tuple[File, int, int]


def macros_in(files: Iterable[File]) -> dict[str, File]:
    found = {}
    for file in files:
        for name, body in DEFINED.findall(file.text):
            text = body.replace("\\\n", " ").strip()
            found[name] = File("", text, tokens_of(f" {text}"), {})
    return found


def said_by(macros: Mapping[str, File], used: Collection[str]) -> set[str]:
    found: set[str] = set()
    todo = [name for name in used if name in macros]
    seen = set(todo)
    while todo:
        names = {token.text for token in macros[todo.pop()].tokens if token.kind == "name"}
        found |= names
        todo += [each for each in names if each in macros and each not in seen]
        seen |= names
    return found


@dataclass(frozen=True)
class Kept:
    named: Mapping[str, tuple[int, bool]]
    planted: Mapping[str, list[Span]]
    contracts: Collection[str]


class Inventory:
    def __init__(self, files: list[File], own: list[Own], proved: str, kept: Kept) -> None:
        self.files, self.own, self.proved, self.kept = files, own, proved, kept
        self.macros = macros_in(files)
        self.typedefs: dict[str, list[Site]] = {}
        self.tags: dict[str, list[Site]] = {}
        for file in files:
            for rank, token in enumerate(file.tokens):
                if token.text == "typedef":
                    self._define(file, rank)
                elif token.text in GROUPS and file.tokens[opened := self._opened(file, rank)].text == "{":
                    for each in self._names(file, rank + 1, opened):
                        self.tags.setdefault(each, []).append((file, opened + 1, file.closing(opened)))

    def unknown(self) -> list[str]:
        found = {}
        aliases = {name: any(file.has(low, high, ("*",)) for file, low, high in sites) for name, sites in self.typedefs.items() if name not in self.kept.named}
        for file, at in Views(self.files, self.own, self.kept.named, aliases).seen():
            found[self._told(file, at, SEEN)] = None
        for file, first, last in (*self._bodies(), *self._kept_apart()):
            for each, at in self._left(file, first, last, frozenset()):
                found[self._told(each, at, UNKNOWN)] = None
        return list(found)

    @staticmethod
    def _told(file: File, at: int, cause: str) -> str:
        line = file.text.count("\n", 0, file.tokens[at].start) + 1
        return f"{file.path}:{line}: {' '.join(token.text for token in file.tokens[at : at + SHOWN])}: {cause}"

    def _bodies(self) -> Iterator[Site]:
        for file, name, first, last in self.own:
            yield file, first if name == self.proved else file.head(first)[0], last

    def _kept_apart(self) -> Iterator[Site]:
        used = {token.text for file, _, first, last in self.own for token in file.tokens[first:last]}
        for file in self.files:
            depth = 0
            for rank, token in enumerate(file.tokens):
                depth += (token.text in OPENING) - (token.text in CLOSING)
                if depth or token.text != "static":
                    continue
                end = self._end(file, rank, frozenset((";", "=", "(", "{")))
                if file.tokens[end].text in (";", "=") and not file.has(rank, end, ("const",)) and used & {each.text for each in file.tokens[rank:end]}:
                    yield file, rank, end

    @staticmethod
    def _end(file: File, rank: int, stops: frozenset[str]) -> int:
        while rank < len(file.tokens) - 1 and file.tokens[rank].text not in stops:
            rank = file.closing(rank) + 1 if file.tokens[rank].text in OPENING else rank + 1
        return min(rank, len(file.tokens) - 1)

    @staticmethod
    def _opened(file: File, rank: int) -> int:
        rank += 1
        while rank < len(file.tokens) - 1 and (file.tokens[rank].kind == "name" and file.tokens[rank].text not in KEYWORDS):
            rank = file.closing(rank + 1) + 1 if file.tokens[rank + 1].text == "(" else rank + 1
        return min(rank, len(file.tokens) - 1)

    @staticmethod
    def _names(file: File, first: int, last: int) -> Iterator[str]:
        while first < last:
            is_called = file.tokens[first + 1].text == "("
            if not is_called:
                yield file.tokens[first].text
            first = file.closing(first + 1) + 1 if is_called else first + 1

    def _define(self, file: File, rank: int) -> None:
        end, at = self._end(file, rank, frozenset(";")), rank + 1
        while at < end:
            token, after = file.tokens[at], file.tokens[at + 1]
            if token.text in OPENING:
                if after.text == "*":
                    self.typedefs.setdefault(file.tokens[at + 2].text, []).append((file, rank + 1, end))
                at = file.closing(at) + 1
                continue
            if token.kind == "name" and token.text not in KEYWORDS and after.text in (",", ";", "[", ATTRIBUTE):
                self.typedefs.setdefault(token.text, []).append((file, rank + 1, end))
            at += 1

    def _left(self, file: File, first: int, last: int, seen: frozenset[str]) -> Iterator[tuple[File, int]]:
        rank = first
        while rank < last:
            token, found = file.tokens[rank], typed_at(file.tokens, rank, self.kept.named)
            if found is not None:
                if found.width.is_narrow and not self._is_known(file, found.first, found.last):
                    yield file, rank
                rank = found.last
                continue
            if token.text == ATTRIBUTE:
                end = file.closing(rank + 1)
                if any(each.kind == "name" and each.text.strip("_") not in HARMLESS for each in file.tokens[rank + 1 : end]):
                    yield file, rank
                rank = end
            elif token.text in STRANGE or token.text == "enum" or token.text.startswith("_") and token.text not in RESERVED and not token.text.startswith(BUILTIN):
                yield file, rank
            elif token.text in GROUPS:
                yield from self._of_group(file, rank, seen)
            elif token.kind == "name" and token.text not in seen and file.tokens[rank - 1].text not in (".", "->"):
                if self._is_hiding(file, rank, seen | {token.text}):
                    yield file, rank
            rank += 1

    def _is_hiding(self, file: File, rank: int, seen: frozenset[str]) -> bool:
        name = file.tokens[rank].text
        if name in self.macros:
            body = self.macros[name]
            return any(self._left(body, 0, len(body.tokens), seen))
        if name not in self.typedefs or self._is_known(file, rank, rank + 1):
            return False
        if not file.path and any(site[0].has(*site[1:], ("*",)) for site in self.typedefs[name]):
            return True
        return any(each for site in self.typedefs[name] for each in self._left(*site, seen))

    def _of_group(self, file: File, rank: int, seen: frozenset[str]) -> Iterator[tuple[File, int]]:
        opened = self._opened(file, rank)
        if file.tokens[opened].text == "{" or self._is_known(file, rank, rank + 2):
            return
        for tag in self._names(file, rank + 1, opened):
            if tag not in seen and tag not in self.kept.contracts:
                for site in self.tags.get(tag, ()):
                    yield from self._left(*site, seen | {tag})

    def _is_known(self, file: File, first: int, last: int) -> bool:
        tokens = file.tokens
        start, end = tokens[first].start, tokens[last - 1].end
        if any(low < end and start < high for low, high in self.kept.planted.get(file.path, ())):
            return True
        if first > 1 and tokens[first - 1].text == "(" and tokens[first - 2].text == "sizeof":
            return True
        return self._is_constant(file, first) or self._is_aimed(file, last)

    @staticmethod
    def _is_constant(file: File, first: int) -> bool:
        low = first
        while low and file.tokens[low - 1].text in QUALIFIERS | {"static"}:
            low -= 1
        return is_static(file.tokens, first) and file.has(low, first, ("const",))

    def _is_aimed(self, file: File, last: int) -> bool:
        tokens, at = file.tokens[last:], 0
        while at < len(tokens) and tokens[at].text in QUALIFIERS:
            at += 1
        if [each.text for each in tokens[at : at + 2]] == ["(", "*"] and [each.text for each in tokens[at + 3 : at + 5]] == [")", "["]:
            return True
        if at >= len(tokens) or tokens[at].text != "*":
            return False
        if not file.path:
            return [each.text for each in tokens[at + 1 : at + 2]] == [")"] and [each.kind for each in tokens[at + 2 : at + 3]] == ["number"]
        ends = self._stops(file, last + at)
        return ends[-1] == ")" or all(each == "*" for each in ends[:-1])

    @staticmethod
    def _stops(file: File, rank: int) -> list[str]:
        found = []
        while rank < len(file.tokens):
            token = file.tokens[rank]
            if token.text in (";", *CLOSING) or token.text == "{" and file.tokens[rank - 1].text == ")":
                return [*found, token.text]
            if token.text == "," and rank + 1 < len(file.tokens):
                found.append(file.tokens[rank + 1].text)
            rank = file.closing(rank) + 1 if token.text in OPENING else rank + 1
        return [*found, ";"]
