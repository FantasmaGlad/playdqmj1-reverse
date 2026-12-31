from __future__ import annotations

from collections.abc import Callable, Iterator

from bench.flags import MASK, signed
from bench.source import KEYWORDS, Token, bodies_of, number_of, tokens_of

PRODUCTS, SUMS, SHIFTS = ("*", "/", "%"), ("+", "-"), ("<<", ">>")
LEVELS = {name: level for level, group in enumerate((("|",), ("^",), ("&",), SHIFTS, SUMS, PRODUCTS)) for name in group}
UNARY: dict[str, Callable[[int], int]] = {"-": lambda value: -value, "~": lambda value: ~value, "+": lambda value: value}
BINARY: dict[str, Callable[[int, int], int]] = {
    "|": lambda left, right: left | right, "^": lambda left, right: left ^ right, "&": lambda left, right: left & right,
    "+": lambda left, right: left + right, "-": lambda left, right: left - right, "*": lambda left, right: left * right,
    "<<": lambda left, right: left << right, ">>": lambda left, right: left >> right,
    "/": lambda left, right: abs(left) // abs(right) * (1 if (left < 0) == (right < 0) else -1),
}
BINARY["%"] = lambda left, right: left - right * BINARY["/"](left, right)
WIDEST, DEEPEST = 1 << 64, 64
ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "a": 7, "b": 8, "f": 12, "v": 11}

type Part = tuple[int, int]


def _letter(text: str) -> int | None:
    inner = text[1:-1]
    if len(inner) == 1:
        return ord(inner)
    if inner[:2] == "\\x":
        return int(inner[2:], 16)
    if inner[:1] == "\\" and inner[1:].isdigit():
        return int(inner[1:], 8)
    return ESCAPES.get(inner[1:], ord(inner[1])) if len(inner) == 2 and inner[0] == "\\" else None


class Written:
    def __init__(self, text: str) -> None:
        self.tokens = tokens_of(text)
        self.bodies = bodies_of(self.tokens)
        self.named: dict[str, int] = {}
        self.objects: dict[str, Part] = dict(self._objects())
        for rank, token in enumerate(self.tokens):
            if token.text == "enum":
                self._enumerate(rank + 1)

    def _is(self, at: int, text: str) -> bool:
        return at < len(self.tokens) and self.tokens[at].text == text

    def _objects(self) -> Iterator[tuple[str, Part]]:
        depth, name, start = 0, "", 0
        for rank, token in enumerate(self.tokens):
            if token.text in ("(", "[", "{"):
                depth += 1
            elif token.text in (")", "]", "}"):
                depth -= 1
            elif depth:
                continue
            elif token.text in ("=", ";", ","):
                if start and token.text != "=":
                    yield name, (start, rank)
                start = rank + 1 if token.text == "=" else 0
            elif token.kind == "name" and not start:
                name = token.text

    def _enumerate(self, at: int) -> None:
        while at < len(self.tokens) and self.tokens[at].kind == "name":
            at += 1
        if not self._is(at, "{"):
            return
        at, value = at + 1, -1
        while at < len(self.tokens) and self.tokens[at].kind == "name":
            name, value, at = self.tokens[at].text, value + 1, at + 1
            if self._is(at, "="):
                given = self._sum(at + 1, 0, set())
                value = value if given is None else given[0]
            self.named[name] = value
            while at < len(self.tokens) and not (self._is(at, ",") or self._is(at, "}")):
                at += 1
            at += 1

    def _one(self, at: int, found: set[int], depth: int) -> tuple[int, int] | None:
        if at >= len(self.tokens) or depth > DEEPEST:
            return None
        token = self.tokens[at]
        if token.kind == "number" and "." not in token.text:
            return number_of(token.text), at + 1
        if token.kind == "text" and token.text[0] == "'":
            value = _letter(token.text)
            return None if value is None else (value, at + 1)
        if token.text in self.named:
            return self.named[token.text], at + 1
        if token.text in UNARY:
            inner = self._one(at + 1, found, depth + 1)
            return None if inner is None else self._kept(UNARY[token.text](inner[0]), inner[1], found)
        if token.text != "(":
            return None
        end = self._type_end(at + 1)
        if end:
            return self._one(end, found, depth + 1)
        held = self._sum(at + 1, 0, found, depth + 1)
        return (held[0], held[1] + 1) if held is not None and self._is(held[1], ")") else None

    def _type_end(self, at: int) -> int:
        start = at
        while at < len(self.tokens) and (self.tokens[at].kind == "name" and self.tokens[at].text not in self.named or self._is(at, "*")):
            at += 1
        return at + 1 if at > start and self._is(at, ")") else 0

    @staticmethod
    def _kept(value: int, at: int, found: set[int]) -> tuple[int, int]:
        value = value if -WIDEST < value < WIDEST else value % WIDEST
        found.add(value)
        return value, at

    def _sum(self, at: int, least: int, found: set[int], depth: int = 0) -> tuple[int, int] | None:
        held = self._one(at, found, depth)
        while held is not None:
            value, at = held
            found.add(value)
            sign = self.tokens[at].text if at < len(self.tokens) else ""
            if LEVELS.get(sign, -1) < least:
                break
            right = self._sum(at + 1, LEVELS[sign] + 1, found, depth + 1)
            if right is None or sign in ("/", "%") and not right[0] or sign in SHIFTS and not 0 <= right[0] < 64:
                break
            held = self._kept(BINARY[sign](value, right[0]), right[1], found)
        return held

    def _parts(self, functions: frozenset[str], known: frozenset[str]) -> Iterator[Part]:
        todo, met = sorted(functions), set()
        while todo:
            name = todo.pop()
            if name in met:
                continue
            met.add(name)
            for part in (each[name] for each in (self.bodies, self.objects) if name in each):
                yield part
                todo += [token.text for token in self.tokens[slice(*part)] if self._is_followed(token, known)]

    @staticmethod
    def _is_followed(token: Token, known: frozenset[str]) -> bool:
        return token.kind == "name" and token.text not in KEYWORDS and token.text not in known

    def tokens_of(self, functions: frozenset[str], known: frozenset[str]) -> Iterator[Token]:
        return (token for part in self._parts(functions, known) for token in self.tokens[slice(*part)])

    def found(self, functions: frozenset[str], known: frozenset[str]) -> set[int]:
        found: set[int] = set()
        for low, high in self._parts(functions, known):
            for at in range(low, high):
                self._sum(at, 0, found)
        return found

    def values(self, functions: frozenset[str], known: frozenset[str]) -> frozenset[int]:
        return frozenset(signed(value + by & MASK) for value in self.found(functions, known) for by in (-1, 0, 1))
