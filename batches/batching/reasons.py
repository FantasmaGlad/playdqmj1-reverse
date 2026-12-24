from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from batching.csource import bodies_of
from batching.faults import DOMAINS, INFEASIBLE, JUSTIFICATIONS, RANGES, Fault
from batching.files import read_text
from batching.headers import blanked
from batching.tree import Tree

SEPARATOR = " : "
DOMAIN, OUTCOME = "domain", "outcome"
KINDS = {DOMAINS: DOMAIN, INFEASIBLE: OUTCOME}
MOST = 6
NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
NUMBER = re.compile(rf"\b(?:\d+|{'|'.join(NUMBERS)})\b")
WIDTH = re.compile(r"\b(?:byte|half-word|word)\b")
WIDTHS = {"u8": "byte", "s8": "byte", "u16": "half-word", "s16": "half-word"}


@dataclass(frozen=True)
class Reason:
    kind: str
    key: str
    text: str


def _kind(path: Path, key: str) -> str:
    return KINDS.get(path) or key.partition(" ")[0]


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


class Reasons:
    def __init__(self, tree: Tree, seed: int) -> None:
        self.seed, self.known = seed, list[Reason]()
        for path in (DOMAINS, INFEASIBLE, JUSTIFICATIONS, RANGES):
            for row in read_text(tree.root / path).splitlines():
                key, _, text = row.partition(SEPARATOR)
                self.known.append(Reason(_kind(path, key), key, text))
        self.words: dict[str, set[str]] = defaultdict(set)
        for name in tree.files():
            if name.suffix == ".c":
                text = read_text(tree.root / name)
                for body in bodies_of(name, text):
                    self.words[body.name] |= set(re.findall(r"[A-Za-z_]\w*", blanked(text)[body.start : body.end]))

    def reason(self, fault: Fault, path: Path, key: str) -> str | None:
        kind = _kind(path, key)
        found = [each for each in self.known if each.kind == kind and self._can_move(each, key)]
        if not found:
            return None
        nearest = min(found, key=lambda each: self._distance(each, fault.function, key))
        if kind == DOMAIN:
            return _moved(nearest.text, int(nearest.key.split()[MOST], 0), int(key.split()[MOST], 0))
        width = WIDTHS.get(fault.edits[0].new)
        return WIDTH.sub(width, nearest.text) if kind != OUTCOME and width is not None else nearest.text

    @staticmethod
    def _can_move(each: Reason, key: str) -> bool:
        return "0x" not in each.text or each.key.split()[0] == key.split()[0]

    def _distance(self, each: Reason, function: str, key: str) -> tuple[int, str]:
        said = set(re.findall(r"[A-Za-z_]\w*", each.text)) - self.words[function]
        strange = sum(any(word in words for words in self.words.values()) for word in said)
        shared = len(set(each.key.split()) & set(key.split()))
        return strange - shared, hashlib.sha256(f"{self.seed} {key} {each.key} {each.text}".encode()).hexdigest()
