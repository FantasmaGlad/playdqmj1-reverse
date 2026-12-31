from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass

from bench.parsed import CLOSING, File
from bench.source import KEYWORDS
from bench.widest import GROUPS

BEFORE_A_NAME = frozenset(("*", "const", "volatile"))
STEPS = frozenset((".", "->"))

type Own = tuple[File, str, int, int]
type Held = tuple[str, int]


@dataclass(frozen=True)
class Place:
    root: str
    group: str = ""
    level: int = 0
    end: int = 0


def _declarator(file: File, rank: int) -> tuple[int, int]:
    stars = 0
    while file.tokens[rank].text in BEFORE_A_NAME:
        stars += file.tokens[rank].text == "*"
        rank += 1
    return rank, stars


def declared(file: File, first: int, last: int) -> dict[str, Held]:
    found: dict[str, Held] = {}
    for rank in range(first, last - 2):
        if file.tokens[rank].text not in GROUPS or file.tokens[rank + 1].kind != "name":
            continue
        group, at = file.tokens[rank + 1].text, rank + 2
        while at < last:
            at, stars = _declarator(file, at)
            named = file.tokens[at]
            if named.kind != "name" or named.text in KEYWORDS:
                break
            at += 1
            while file.tokens[at].text == "[":
                at, stars = file.closing(at) + 1, stars + 1
            found.setdefault(named.text, (group, stars))
            while at < last and file.tokens[at].text not in (",", ";", ")"):
                at = file.closing(at) + 1 if file.tokens[at].text in ("(", "{", "[") else at + 1
            if at >= last or file.tokens[at].text != ",":
                break
            at += 1
    return found


class Contracts:
    def __init__(self, own: list[Own], proved: str, game: Collection[str], fields: Mapping[str, Mapping[str, Held]]) -> None:
        self.game, self.fields = game, fields
        self.names = {name for _, name, _, _ in own}
        self.groups: set[str] = set()
        for each in own:
            file, name, first, last = each
            low, _ = file.head(first)
            self.known = declared(file, low, last)
            given = declared(file, low, first).items() if name == proved else ()
            self.lent = {named for named, (_, level) in given if level}
            self.groups |= {*self._passed(each), *self._copied(each)}
        self._carry()

    def _carry(self) -> None:
        todo = list(self.groups)
        while todo:
            for group, level in self.fields.get(todo.pop(), {}).values():
                if not level and group not in self.groups:
                    self.groups.add(group)
                    todo.append(group)

    def _passed(self, own: Own) -> Iterator[str]:
        file, _, first, last = own
        for rank in range(first, last):
            text = file.tokens[rank].text
            if text not in self.game or text in self.names or file.tokens[rank + 1].text != "(":
                continue
            for low, high in file.parts(rank + 1):
                place = self._place(file, low, high)
                if place.group:
                    yield place.group

    def _copied(self, own: Own) -> Iterator[str]:
        file, _, first, last = own
        for rank in range(first, last):
            if file.tokens[rank].text != "=":
                continue
            left = self._place(file, self._start(file, rank), rank)
            right = self._place(file, rank + 1, last)
            whole = [each for each in (left, right) if each.group and not each.level]
            if whole and any(self._is_of_the_game(each) for each in (left, right)):
                yield whole[0].group

    def _is_of_the_game(self, place: Place) -> bool:
        return place.root in self.lent or place.root in self.game and place.root not in self.known

    @staticmethod
    def _start(file: File, rank: int) -> int:
        rank -= 1
        while file.tokens[rank].text in CLOSING:
            rank = file.opening(rank) - 1
        while file.tokens[rank - 1].text in STEPS:
            rank -= 2
            while file.tokens[rank].text in CLOSING:
                rank = file.opening(rank) - 1
        return rank - 1 if file.tokens[rank - 1].text == "*" and file.tokens[rank - 2].kind != "name" else rank

    def _place(self, file: File, low: int, high: int) -> Place:
        tokens, level = file.tokens, 0
        while low < high and (tokens[low].text in ("&", "*", "(")):
            if tokens[low].text == "(":
                close = file.closing(low)
                is_cast = close + 1 < high and tokens[close + 1].kind == "name" or tokens[close + 1].text in ("&", "*")
                low = close + 1 if is_cast else low + 1
                continue
            level += 1 if tokens[low].text == "&" else -1
            low += 1
        if low >= high or tokens[low].kind != "name":
            return Place("")
        root = tokens[low].text
        if root not in self.known:
            return Place(root)
        group, stars = self.known[root]
        return self._walked(file, low + 1, high, Place(root, group, level + stars))

    def _walked(self, file: File, at: int, high: int, place: Place) -> Place:
        group, level = place.group, place.level
        while at < high and file.tokens[at].text in ("[", *STEPS):
            if file.tokens[at].text == "[":
                at, level = file.closing(at) + 1, level - 1
                continue
            held = self.fields.get(group, {}).get(file.tokens[at + 1].text)
            if held is None:
                return Place(place.root)
            (group, level), at = held, at + 2
        return Place(place.root, group, level, at)
