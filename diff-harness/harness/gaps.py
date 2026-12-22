from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator, Mapping
from typing import NamedTuple

from harness.report import Divergence

DIGEST_SIZE = 8


class Flaw(NamedTuple):
    name: str
    reason: str


class Known(NamedTuple):
    cases: int
    digest: str


NONE = Known(0, "")


class Gap(NamedTuple):
    flaws: tuple[Flaw, ...]
    known: Mapping[str, Known]

    def _changed(self, found: Mapping[str, Known]) -> set[str]:
        names = self.known.keys() | found.keys()
        return {name for name in names if found.get(name) != self.known.get(name)}

    def changes(self, divergences: Iterable[Divergence]) -> Iterator[str]:
        found = tally(divergences)
        for name in sorted(self._changed(found)):
            yield _change(name, self.known.get(name, NONE), found.get(name, NONE))

    def suspects(self, divergences: list[Divergence]) -> list[Divergence]:
        changed = self._changed(tally(divergences))
        return [one for one in divergences if any(name in changed for name, _ in _entries(one))]


def _change(name: str, known: Known, found: Known) -> str:
    if known.cases == found.cases:
        return f"{name}: {known.cases} cases known to diverge, with other values {found.digest}"
    return f"{name}: {known.cases} cases known to diverge, {found.cases} do {found.digest}".rstrip()


def _entries(one: Divergence) -> Iterator[tuple[str, str]]:
    kind, colon, _ = one.case.partition(":")
    prefix, place = f"{kind} " if colon else "", f"{one.case} {one.place}"
    if one.fallback:
        yield f"{prefix}{one.fallback}", f"{place}: {'; '.join(map(str, one.differences))}"
        return
    for difference in one.differences:
        yield f"{prefix}{difference.name}", f"{place}: {difference}"


def freeze(*lines: str) -> Known:
    text = "\n".join(sorted(lines)).encode("utf-8")
    return Known(len(lines), hashlib.blake2b(text, digest_size=DIGEST_SIZE).hexdigest())


def tally(divergences: Iterable[Divergence]) -> dict[str, Known]:
    lines: dict[str, list[str]] = {}
    for one in divergences:
        for name, line in _entries(one):
            lines.setdefault(name, []).append(line)
    return {name: freeze(*found) for name, found in lines.items()}
