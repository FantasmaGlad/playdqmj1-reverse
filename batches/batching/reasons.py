from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from batching.faults import JUSTIFICATIONS, RANGES, Fault
from batching.files import read_text
from batching.tells import WORD, Tells, parts, single
from batching.tree import Tree

SEPARATOR = " : "
RESULT = "result"
WIDTH = re.compile(r"\b(?:byte|half-word|word)\b")
WIDTHS = {"u8": "byte", "s8": "byte", "u16": "half-word", "s16": "half-word"}


@dataclass(frozen=True)
class Reason:
    function: str
    text: str


def _renamed(text: str, old: str, new: str) -> str:
    return re.sub(rf"\b{re.escape(old)}s?\b", new, text)


class Reasons:
    def __init__(self, tree: Tree, seed: int) -> None:
        self.seed, self.tells = seed, Tells(tree)
        self.known: list[Reason] = []
        for path in (JUSTIFICATIONS, RANGES):
            for row in read_text(tree.root / path).splitlines():
                key, _, text = row.partition(SEPARATOR)
                words = key.split()
                self.known += [Reason(words[1], text)] if words[0] == RESULT else []

    def reason(self, fault: Fault) -> str | None:
        key = fault.rows[0][1]
        ranked = sorted(set(self._of_result(fault)), key=lambda text: hashlib.sha256(f"{self.seed} {key} {text}".encode()).digest())
        return ranked[0] if ranked else None

    def _of_result(self, fault: Fault) -> list[str]:
        parameters, found = self.tells.parameters(fault.function), []
        for each in self.known:
            if not parameters or self.tells.parameters(each.function) != parameters or "0x" in each.text:
                continue
            text = self._told_of(each, fault.function, {single(word) for word in parameters})
            if text is not None:
                found.append(WIDTH.sub(WIDTHS[fault.edits[0].new], text))
        return found

    @staticmethod
    def _told_of(each: Reason, function: str, parameters: set[str]) -> str | None:
        old, new = parts(each.function), parts(function)
        said = {single(word) for word in WORD.findall(each.text)}
        if not (new | parameters) & said:
            return None
        left, rest = (old - new - parameters) & said, new - old - parameters
        if not left:
            return each.text
        return _renamed(each.text, left.pop(), rest.pop()) if len(left) == len(rest) == 1 else None
