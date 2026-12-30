from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from statistics import median

from player.document import Node, open_document
from player.memory import MAIN

SCHEMA = 1
LARGEST_FILE = 64 << 10
PACE = Path(__file__).resolve().parents[1] / "pace.json"
CYCLES_PER_PICTURE = 560_190


@dataclass(frozen=True)
class Counters:
    elapsed: int
    wanted: int

    def order(self) -> str:
        return f"pace {self.elapsed:08x} {self.wanted:08x}"


@dataclass(frozen=True)
class Turn:
    frame: int
    wanted: int
    elapsed: int
    asked: int
    since: int

    @property
    def margin(self) -> float:
        return max(self.wanted, 1) - self.asked - self.since / CYCLES_PER_PICTURE


@dataclass(frozen=True)
class Unended:
    frame: int
    wanted: int
    elapsed: int


@dataclass
class Pace:
    turns: list[Turn] = field(default_factory=list)
    unended: Unended | None = None

    def add(self, turns: list[Turn], unended: Unended) -> None:
        self.turns += turns
        self.unended = unended

    def losses(self) -> list[tuple[int, int]]:
        found, before = [], None
        for one in (*self.turns, *([self.unended] if self.unended else [])):
            played = 0 if before is None else one.frame - before - 1
            lost = max(max(one.elapsed, played) - max(one.wanted, 1), 0)
            found.append((one.frame, lost))
            before = one.frame
        return found

    def lost(self) -> Counter[int]:
        found = Counter()
        for frame, pictures in self.losses():
            found[frame] += pictures
        return +found

    def margins(self) -> tuple[float, float] | None:
        lost = self.lost()
        kept = [one.margin for one in self.turns if one.frame not in lost]
        return (median(kept), min(kept)) if kept else None


@dataclass(frozen=True)
class Behind:
    turn: int
    frame: int
    pictures: int
    turns: int


def behind(original: Pace, other: Pace) -> Behind | None:
    pairs = zip_longest(original.losses(), other.losses(), fillvalue=(0, 0))
    more = [(turn, frame, lost - allowed)
            for turn, ((_, allowed), (frame, lost)) in enumerate(pairs, 1) if lost > allowed]
    if not more:
        return None
    turn, frame, _ = more[0]
    return Behind(turn, frame, sum(pictures for *_, pictures in more), len(more))


def unpaired(original: Pace, other: Pace) -> list[str]:
    reasons = [
        f"pictures that turn {turn} wants, at picture {theirs.frame}: "
        f"{mine.wanted}, then {theirs.wanted}"
        for turn, (mine, theirs) in enumerate(zip(original.turns, other.turns), 1)
        if mine.wanted != theirs.wanted
    ][:1]
    if len(original.turns) != len(other.turns):
        reasons.append("turns ended by the main loop: "
                       f"{len(original.turns)}, then {len(other.turns)}")
    return reasons


def slowest(original: Pace, other: Pace) -> tuple[int, float] | None:
    given_up = [(mine.margin - theirs.margin, theirs.frame)
                for mine, theirs in zip(original.turns, other.turns)]
    if not given_up:
        return None
    margin, frame = max(given_up)
    return frame, margin


def _counter(node: Node) -> int:
    fields = node.table({"address", "proof"})
    fields["proof"].text(600)
    address = fields["address"].address()
    if address % 4 or not MAIN.holds(address, 4):
        raise node.refuse("a counter is a whole word of the main memory")
    return address


def _counters(node: Node) -> Counters:
    fields = node.table({"schema", "elapsed", "wanted"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    elapsed, wanted = _counter(fields["elapsed"]), _counter(fields["wanted"])
    if elapsed == wanted:
        raise node.refuse("the two counters are at the same place")
    return Counters(elapsed, wanted)


def load_pace(path: Path = PACE) -> Counters:
    return open_document(path, LARGEST_FILE, _counters)
