from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from batching.csource import bodies_of
from batching.faults import DOMAINS, JUSTIFICATIONS, RANGES, Fault
from batching.files import read_text
from batching.headers import blanked
from batching.records import Records
from batching.tree import Tree

SEPARATOR = " : "
DOMAIN, RESULT = "domain", "result"
NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
NUMBER = re.compile(rf"\b(?:\d+|{'|'.join(NUMBERS)})\b")
WIDTH = re.compile(r"\b(?:byte|half-word|word)\b")
WIDTHS = {"u8": "byte", "s8": "byte", "u16": "half-word", "s16": "half-word"}
WORD = re.compile(r"[A-Za-z_]\w*")
LINKS = frozenset(("against", "at", "by", "for", "from", "in", "is", "of", "on", "the", "to", "with"))


@dataclass(frozen=True)
class Reason:
    kind: str
    key: tuple[str, ...]
    text: str


def _single(word: str) -> str:
    return word.lower().removesuffix("s")


def _parts(name: str) -> set[str]:
    return {_single(part) for part in name.split("_") if part.isalpha()} - LINKS


def _value(text: str) -> int:
    return NUMBERS.index(text) if text in NUMBERS else int(text)


def _moved(text: str, before: int, after: int) -> str:
    def move(found: re.Match[str]) -> str:
        above = _value(found[0]) - before
        if above not in (0, 1):
            return found[0]
        value = after + above
        return NUMBERS[value] if found[0] in NUMBERS and value < len(NUMBERS) else str(value)

    return NUMBER.sub(move, text)


def _renamed(text: str, old: str, new: str) -> str:
    return re.sub(rf"\b{re.escape(old)}s?\b", new, text)


class Reasons:
    def __init__(self, tree: Tree, seed: int) -> None:
        self.tree, self.seed, self.records = tree, seed, Records(tree)
        self.known: list[Reason] = []
        for path in (DOMAINS, JUSTIFICATIONS, RANGES):
            for row in read_text(tree.root / path).splitlines():
                key, _, text = row.partition(SEPARATOR)
                words = tuple(key.split())
                self.known.append(Reason(DOMAIN if path == DOMAINS else words[0], words, text))
        self.words: dict[str, set[str]] = defaultdict(set)
        for name in tree.files():
            if name.suffix == ".c":
                text = read_text(tree.root / name)
                for body in bodies_of(name, text):
                    self.words[body.name] |= set(WORD.findall(blanked(text)[body.start : body.end]))
        self.every_word = set().union(*self.words.values())

    def reason(self, fault: Fault) -> str | None:
        path, key = fault.rows[0]
        found = self._of_field(fault, tuple(key.split())) if path == DOMAINS else self._of_result(fault)
        ranked = sorted(set(found), key=lambda text: hashlib.sha256(f"{self.seed} {key} {text}".encode()).digest())
        return ranked[0] if ranked else None

    def _base(self, word: str) -> int | str:
        name = word.removeprefix("@")
        return int(name, 16) if name.startswith("0x") else self.tree.places[name][1] if name in self.tree.places else name

    def _of_field(self, fault: Fault, key: tuple[str, ...]) -> list[str]:
        base, offset, top = self._base(key[1]), int(key[4], 0), int(key[6])
        rows = [each for each in self.known if each.kind == DOMAIN and not each.key[1].startswith("@")]
        for each in rows:
            first = int(each.key[4], 0)
            if self._base(each.key[1]) == base and first <= offset < first + int(each.key[5], 0):
                return []
        subject, found = self.records.subject(key[1], offset), []
        for each in rows:
            told = self.records.named_in(each.key[1], {word.removesuffix("s") for word in WORD.findall(each.text)})
            if subject is None or told is None:
                continue
            text = _renamed(each.text, told.removesuffix("s"), subject)
            foreign = (set(WORD.findall(text)) & self.every_word) - self.words[fault.function] - set(subject.split())
            if text != each.text and "0x" not in text and not foreign:
                found.append(_moved(text, int(each.key[6], 0), top))
        return found

    def _parameters(self, name: str) -> tuple[str, ...]:
        declared = self.tree.declarations.get(name)
        if declared is None or not declared.is_function:
            return ()
        inside = declared.text[declared.text.index("(") + 1 : declared.text.rindex(")")]
        return tuple(WORD.findall(each)[-1] for each in inside.split(",") if len(WORD.findall(each)) > 1)

    def _of_result(self, fault: Fault) -> list[str]:
        parameters, found = self._parameters(fault.function), []
        for each in self.known:
            if each.kind != RESULT or not parameters or self._parameters(each.key[1]) != parameters or "0x" in each.text:
                continue
            text = self._told_of(each, fault.function, {_single(word) for word in parameters})
            if text is not None:
                found.append(WIDTH.sub(WIDTHS[fault.edits[0].new], text))
        return found

    @staticmethod
    def _told_of(each: Reason, function: str, parameters: set[str]) -> str | None:
        old, new = _parts(each.key[1]), _parts(function)
        said = {_single(word) for word in WORD.findall(each.text)}
        if not (new | parameters) & said:
            return None
        left, rest = (old - new - parameters) & said, new - old - parameters
        if not left:
            return each.text
        return _renamed(each.text, left.pop(), rest.pop()) if len(left) == len(rest) == 1 else None
