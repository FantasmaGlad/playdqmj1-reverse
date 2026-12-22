from __future__ import annotations

from collections.abc import Mapping
from enum import Enum

from harness.benches import Bench
from harness.report import Outcome


class Verdict(Enum):
    OK = "OK"
    KNOWN_GAP = "KNOWN_GAP"
    INCOMPLETE = "INCOMPLETE"
    DIVERGES = "DIVERGES"

    @property
    def conforms(self) -> bool:
        return self in (Verdict.OK, Verdict.KNOWN_GAP)


def judge(bench: Bench, outcome: Outcome, whole: bool) -> tuple[Verdict, list[str]]:
    if not whole:
        return (Verdict.DIVERGES if outcome.divergences else Verdict.OK), []
    lost = bench.lost(outcome.counts)
    if bench.gap:
        changes = list(bench.gap.changes(outcome.divergences))
        settled, told = Verdict.KNOWN_GAP, [f"known gap: {bench.gap.reason}", *changes, *lost]
    else:
        changes, settled, told = outcome.divergences, Verdict.OK, lost
    return (Verdict.DIVERGES if changes else Verdict.INCOMPLETE if lost else settled), told


def conform(verdicts: Mapping[str, Verdict]) -> bool:
    return bool(verdicts) and all(verdict.conforms for verdict in verdicts.values())


def conclusion(verdicts: Mapping[str, Verdict]) -> str:
    if not conform(verdicts):
        return "diverges"
    gaps = [name for name, verdict in verdicts.items() if verdict is Verdict.KNOWN_GAP]
    return f"conforms, except for the known gap of {' and '.join(gaps)}" if gaps else "conforms"
