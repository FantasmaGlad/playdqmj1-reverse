from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

from player.document import Node, open_document
from player.memory import MAIN

SCHEMA = 1
LARGEST_FILE = 64 << 10
PACE = Path(__file__).resolve().parents[1] / "pace.json"
CYCLES_PER_PICTURE = 560_190
NEVER = 1 << 62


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

    def lost(self) -> Counter[int]:
        found, before = Counter(), None
        for one in (*self.turns, *([self.unended] if self.unended else [])):
            played = 0 if before is None else one.frame - before - 1
            found[one.frame] += max(max(one.elapsed, played) - max(one.wanted, 1), 0)
            before = one.frame
        return +found

    def margins(self) -> tuple[float, float] | None:
        lost = self.lost()
        kept = [one.margin for one in self.turns if one.frame not in lost]
        return (median(kept), min(kept)) if kept else None


@dataclass(frozen=True)
class Behind:
    frame: int
    pictures: int


def _first_added(mine: list[int], theirs: list[int]) -> int:
    best = {0: (0, NEVER)}
    for index, frame in enumerate(theirs):
        ways = {}
        for added, (cost, first) in best.items():
            if index - added < len(mine):
                ways.setdefault(added, []).append((cost + abs(frame - mine[index - added]), first))
            if added < len(theirs) - len(mine):
                ways.setdefault(added + 1, []).append((cost, min(first, frame)))
        best = {added: min(found) for added, found in ways.items()}
    return best[len(theirs) - len(mine)][1]


def behind(original: Pace, other: Pace) -> Behind | None:
    mine, theirs = (sorted(one.lost().elements()) for one in (original, other))
    if len(theirs) <= len(mine):
        return None
    return Behind(_first_added(mine, theirs), len(theirs) - len(mine))


def slowest(original: Pace, other: Pace) -> tuple[int, float] | None:
    kept = {one.frame: one.margin for one in original.turns}
    given_up = [(kept[one.frame] - one.margin, one.frame)
                for one in other.turns if one.frame in kept]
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
