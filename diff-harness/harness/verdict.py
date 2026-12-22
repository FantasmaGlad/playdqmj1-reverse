from __future__ import annotations

from collections.abc import Mapping
from enum import Enum

from harness.benches import BENCHES, Bench
from harness.report import Outcome

SHOWN_CHANGES = 12


class Verdict(Enum):
    OK = "OK"
    KNOWN_GAP = "KNOWN_GAP"
    INCOMPLETE = "INCOMPLETE"
    DIVERGES = "DIVERGES"

    @property
    def conforms(self) -> bool:
        return self in (Verdict.OK, Verdict.KNOWN_GAP)


def judge(bench: Bench, outcome: Outcome, whole: bool) -> tuple[Verdict, list[str]]:
    flaws = bench.gap.flaws if bench.gap else ()
    reasons = [f"known gap {flaw.name}: {flaw.reason}" for flaw in flaws]
    if not whole:
        return (Verdict.DIVERGES, reasons) if outcome.divergences else (Verdict.OK, [])
    lost = bench.lost(outcome.counts)
    if bench.gap:
        changes = list(bench.gap.changes(outcome.divergences))
        settled, told = Verdict.KNOWN_GAP, [*reasons, *_shortened(changes), *lost]
    else:
        changes, settled, told = outcome.divergences, Verdict.OK, lost
    return (Verdict.DIVERGES if changes else Verdict.INCOMPLETE if lost else settled), told


def _shortened(changes: list[str]) -> list[str]:
    hidden = len(changes) - SHOWN_CHANGES
    more = [f"{hidden} more changes of the gap"] if hidden > 0 else []
    return [*changes[:SHOWN_CHANGES], *more]


def conform(verdicts: Mapping[str, Verdict]) -> bool:
    return bool(verdicts) and all(verdict.conforms for verdict in verdicts.values())


def conclusion(verdicts: Mapping[str, Verdict]) -> str:
    if not conform(verdicts):
        return "diverges"
    gaps = [_named_gap(name) for name, one in verdicts.items() if one is Verdict.KNOWN_GAP]
    return f"conforms, except for the known gaps of {'; '.join(gaps)}" if gaps else "conforms"


def _named_gap(bench: str) -> str:
    return f"{bench} ({', '.join(flaw.name for flaw in BENCHES[bench].gap.flaws)})"
