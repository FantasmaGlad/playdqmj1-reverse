from __future__ import annotations

import random
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from bench.errors import Refused

TOKEN = re.compile(
    r"(?P<skip>\s+|//[^\n]*|/\*.*?\*/|^[ \t]*\#(?:\\\n|[^\n])*)"
    r"|(?P<text>\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')"
    r"|(?P<number>0[xX][0-9a-fA-F]+[uUlL]*|0[bB][01]+[uUlL]*|\d+\.\d+[fF]?|\d+[uUlL]*)"
    r"|(?P<name>[A-Za-z_]\w*)"
    r"|(?P<mark><<=|>>=|\.\.\.|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|[^\s\w])",
    re.DOTALL | re.MULTILINE,
)
SWAPPED = {
    "<": "<=", "<=": "<", ">": ">=", ">=": ">", "==": "!=", "!=": "==", "&&": "||", "||": "&&", "<<": ">>", ">>": "<<",
    "++": "--", "--": "++", "+=": "-=", "-=": "+=", "|=": "&=", "&=": "|=",
}
BINARY = {"+": "-", "-": "+", "*": "/", "/": "*", "%": "/", "&": "|", "|": "&"}
WORDS = {"true": "false", "false": "true", "u8": "s8", "s8": "u8", "u16": "s16", "s16": "u16"}
KEYWORDS = frozenset(
    "return if else for while do switch case default break continue goto sizeof const static struct union enum void int "
    "unsigned signed char short long volatile extern inline register bool u8 s8 u16 s16 u32 s32 u64 s64 true false NULL".split()
)
ASSIGNING = frozenset(("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "++", "--"))
STARTS = frozenset(("{", "}", ";"))
HEADED = frozenset(("if", "else", "while", "for", "case", "default"))
MOST_NAMES = 3


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int


type Edit = tuple[int, int, str]


@dataclass(frozen=True)
class Fault:
    function: str
    start: int
    end: int
    text: str
    line: int
    shown: str
    path: str = ""
    also: tuple[Edit, ...] = ()
    is_width: bool = False
    others: tuple[str, ...] = ()
    away: tuple[tuple[str, Edit], ...] = ()
    restored: tuple[tuple[str, Edit], ...] = ()

    @property
    def edits(self) -> tuple[str, tuple[Edit, ...]]:
        return self.path, tuple(sorted(((self.start, self.end, self.text), *self.also)))

    @property
    def places(self) -> tuple[tuple[str, Edit], ...]:
        return *((self.path, each) for each in self.edits[1]), *self.away

    def turned(self) -> Iterator[Fault]:
        for text in self.others:
            also, away = (tuple((*each[:-1], text) if each[-1] == self.text else each for each in edits) for edits in (self.also, (each for _, each in self.away)))
            paths = (path for path, _ in self.away)
            shown = self.shown.removesuffix(f"becomes {self.text or 'nothing'}") + f"becomes {text}"
            yield replace(self, text=text, also=also, away=tuple(zip(paths, away, strict=True)), others=(), shown=shown)

    def planted(self, source: str) -> str:
        for start, end, text in reversed(self.edits[1]):
            source = source[:start] + text + source[end:]
        return source


def tokens_of(source: str) -> list[Token]:
    found, at = [], 0
    while at < len(source):
        match = TOKEN.match(source, at)
        if match is None:
            raise Refused("source", source.count("\n", 0, at) + 1, "a character that is not C")
        if match.lastgroup != "skip":
            found.append(Token(match.lastgroup or "", match.group(), at, match.end()))
        at = match.end()
    return found


def bodies_of(tokens: list[Token]) -> dict[str, tuple[int, int]]:
    found, depth, nested, name, start = {}, 0, 0, "", 0
    for rank, token in enumerate(tokens):
        if token.text == "(" and depth == 0:
            if nested == 0 and tokens[rank - 1].kind == "name" and tokens[rank - 1].text != "__attribute__":
                name = tokens[rank - 1].text
            nested += 1
        elif token.text == ")" and depth == 0:
            nested -= 1
        elif token.text == "{":
            if depth == 0:
                start = rank
                is_body = tokens[rank - 1].text == ")"
            depth += 1
        elif token.text == "}":
            depth -= 1
            if depth == 0 and is_body and name:
                found[name] = start + 1, rank
        elif token.text == ";" and depth == 0:
            name = ""
    return found


def number_of(text: str) -> int:
    digits = text.rstrip("uUlL")
    if digits[:2].lower() in ("0x", "0b"):
        return int(digits, 0)
    return int(digits, 8 if digits[0] == "0" and not set(digits) & set("89") else 10)


def _decimal(text: str) -> Iterator[str]:
    whole, _, rest = text.partition(".")
    fraction = rest.rstrip("fF")
    places = len(fraction) if int(fraction) else 0
    value, tail = int(whole + fraction[:places]), rest[len(fraction) :]
    for changed in (value + 1, value - 1)[: 2 if value else 1]:
        digits = str(changed).zfill(places + 1)
        cut = len(digits) - places
        yield f"{digits[:cut]}.{digits[cut:] or fraction}{tail}"


def _number(text: str) -> Iterator[str]:
    if "." in text:
        yield from _decimal(text)
        return
    value, tail = number_of(text), text[len(text.rstrip("uUlL")) :]
    yield f"{value + 1}{tail}"
    if value:
        yield f"{value - 1}{tail}"


def _is_operand(token: Token) -> bool:
    return token.kind in ("name", "number") and token.text not in KEYWORDS or token.text in (")", "]")


def _changes(tokens: list[Token], rank: int, names: dict[bool, list[str]]) -> Iterator[str]:
    token, before = tokens[rank], tokens[rank - 1]
    if token.kind == "number":
        yield from _number(token.text)
    elif token.text in SWAPPED:
        yield SWAPPED[token.text]
    elif token.text in BINARY and _is_operand(before):
        yield BINARY[token.text]
    elif token.text == "!":
        yield ""
    elif token.text in WORDS:
        yield WORDS[token.text]
    elif token.text == "break":
        yield ""
    elif token.kind == "name" and token.text not in KEYWORDS and tokens[rank + 1].text != "(":
        others = [name for name in names[before.text in (".", "->")] if name != token.text]
        yield from others[:MOST_NAMES]


def _bare(inner: list[Token]) -> list[Token]:
    while inner and inner[0].text in HEADED:
        if inner[0].text in ("case", "default"):
            inner = inner[next((at for at, token in enumerate(inner) if token.text == ":"), len(inner)) + 1 :]
            continue
        inner, depth = inner[1:], 0
        while inner and (depth or inner[0].text == "("):
            depth += (inner[0].text == "(") - (inner[0].text == ")")
            inner = inner[1:]
    return inner


def _statements(tokens: list[Token], first: int, last: int) -> Iterator[tuple[int, int]]:
    start = first
    depth = 0
    for rank in range(first, last):
        text = tokens[rank].text
        depth += (text == "(") - (text == ")")
        if text in STARTS and not depth:
            inner = _bare(tokens[start:rank])
            if text == ";" and inner and _can_go(inner):
                yield inner[0].start, inner[-1].end
            start = rank + 1


def _can_go(inner: list[Token]) -> bool:
    if inner[0].text in KEYWORDS and inner[0].text not in ("u8", "s8") or inner[0].kind == "mark" and inner[0].text not in "*(+-":
        return False
    depth = 0
    is_set = False
    for token in inner:
        depth += (token.text in ("(", "[")) - (token.text in (")", "]"))
        is_set = is_set or depth == 0 and token.text in ASSIGNING
    is_declared = len(inner) > 1 and inner[0].kind == inner[1].kind == "name"
    is_call = inner[-1].text == ")" and inner[1].text == "(" or inner[0].text == "(" or _ends_with_a_call(inner)
    return depth == 0 and not is_declared and (is_set or is_call)


def _ends_with_a_call(inner: list[Token]) -> bool:
    depth = 0
    for rank in range(len(inner) - 1, 0, -1):
        depth += (inner[rank].text == ")") - (inner[rank].text == "(")
        if not depth:
            before = inner[rank - 1]
            return inner[rank].text == "(" and (before.text in (")", "]") or before.kind == "name" and before.text not in KEYWORDS)
    return False


def faults_in(source: str, functions: frozenset[str], rng: random.Random, path: str = "") -> list[Fault]:
    tokens = tokens_of(source)
    found = []
    for name, (first, last) in bodies_of(tokens).items():
        if name not in functions:
            continue
        inside = range(first, last)
        names: dict[bool, list[str]] = {True: [], False: []}
        for rank in inside:
            token = tokens[rank]
            group = names[tokens[rank - 1].text in (".", "->")]
            if token.kind == "name" and token.text not in KEYWORDS and tokens[rank + 1].text != "(" and token.text not in group:
                group.append(token.text)
        for group in names.values():
            rng.shuffle(group)
        for rank in inside:
            token = tokens[rank]
            found += [_fault(source, name, token.start, token.end, text, path) for text in _changes(tokens, rank, names)]
        found += [_fault(source, name, start, end, "", path) for start, end in _statements(tokens, first, last)]
    rng.shuffle(found)
    return found


def _fault(source: str, function: str, start: int, end: int, text: str, path: str) -> Fault:
    line = source.count("\n", 0, start) + 1
    held = " ".join(source[start:end].split())
    return Fault(function, start, end, text, line, f"{held} becomes {text or 'nothing'}", path)
