from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

from bench.source import KEYWORDS, Token

NAMED = {
    "u8": (8, False), "u16": (16, False), "u32": (32, False), "u64": (64, False),
    "s8": (8, True), "s16": (16, True), "s32": (32, True), "s64": (64, True),
}
SPELLED = frozenset(("unsigned", "signed", "char", "short", "int", "long"))
QUALIFIERS = frozenset(("const", "volatile", "register", "inline", "extern"))
WRITTEN = {
    (8, False): "unsigned char", (16, False): "unsigned short", (32, False): "unsigned int", (64, False): "unsigned long long",
    (8, True): "signed char", (16, True): "signed short", (32, True): "int", (64, True): "long long",
}
WORD = 32
SHORTEST = 8
ENDS_OF_DECLARATOR = frozenset(("=", ";", ",", "[", ")", ":"))
STARTS_OF_OPERAND = frozenset(("(", "*", "-", "!", "&", "~"))


@dataclass(frozen=True)
class Width:
    bits: int
    is_signed: bool

    @property
    def text(self) -> str:
        return WRITTEN[self.bits, self.is_signed]

    @property
    def is_narrow(self) -> bool:
        return self.bits < WORD

    def widened(self) -> Width:
        return Width(WORD, self.is_signed)

    def other(self) -> Width:
        return Width(WORD, not self.is_signed)


@dataclass(frozen=True)
class Typed:
    first: int
    last: int
    width: Width


def _spelled(words: Sequence[str]) -> Width:
    if "char" in words:
        return Width(8, "signed" in words)
    bits = 16 if "short" in words else 64 if words.count("long") > 1 else WORD
    return Width(bits, "unsigned" not in words)


def typed_at(tokens: list[Token], rank: int, named: Mapping[str, tuple[int, bool]] = NAMED) -> Typed | None:
    text = tokens[rank].text
    if text in named:
        return Typed(rank, rank + 1, Width(*named[text]))
    if text == "enum" and tokens[rank + 1].kind == "name":
        return Typed(rank, rank + 2, Width(SHORTEST, False))
    end = rank
    while end < len(tokens) and tokens[end].text in SPELLED:
        end += 1
    return Typed(rank, end, _spelled([each.text for each in tokens[rank:end]])) if end > rank else None


def types_in(tokens: list[Token], first: int, last: int, named: Mapping[str, tuple[int, bool]] = NAMED) -> Iterator[Typed]:
    rank = first
    while rank < last:
        found = typed_at(tokens, rank, named)
        if found is not None:
            yield found
        rank = rank + 1 if found is None else found.last


def is_static(tokens: list[Token], rank: int) -> bool:
    while rank and tokens[rank - 1].text in QUALIFIERS | {"static"}:
        rank -= 1
        if tokens[rank].text == "static":
            return True
    return False


def is_declaring(tokens: list[Token], found: Typed) -> bool:
    at = found.last
    while tokens[at].text in QUALIFIERS:
        at += 1
    is_named = tokens[at].kind == "name" and tokens[at].text not in KEYWORDS
    return is_named and tokens[at + 1].text in ENDS_OF_DECLARATOR and not is_static(tokens, found.first)


def is_cast(tokens: list[Token], found: Typed) -> bool:
    if tokens[found.first - 1].text != "(" or tokens[found.last].text != ")" or tokens[found.first - 2].text == "sizeof":
        return False
    after = tokens[found.last + 1]
    return after.kind == "number" or after.kind == "name" and after.text not in KEYWORDS or after.text in STARTS_OF_OPERAND
