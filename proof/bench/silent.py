from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from bench.bounds import SILENT

if TYPE_CHECKING:
    from bench.subject import Subject

MOST_SHOWN = 12
UNSEEN = "stores never seen to change memory"


def _said(subject: Subject) -> set[int]:
    return {address for address, outcome in subject.infeasible if outcome == SILENT}


def _refused(subject: Subject) -> Iterator[str]:
    stores, changing = subject.code.stores(), {each[1] for each in subject.confirmed.seen if each[0] == "store"}
    for address in sorted(_said(subject)):
        if address not in stores:
            yield f"{address:#010x} is said silent and is no write to the memory"
        elif address in changing:
            yield f"{address:#010x} is said silent and changes the memory"


def _never_changing(subject: Subject) -> set[int]:
    seen = subject.confirmed.seen
    executed = {each[1] for each in seen if each[0] in ("store", "silent", "frame")}
    unseen = {each for each in subject.goals.stores if each[0] in executed and ("store", *each) not in seen}
    return {each[0] for each in unseen if ("silent", *each) in seen or ("frame", *each) not in seen}


def told_silent(subject: Subject, is_named: bool) -> list[str]:
    left = sorted(_never_changing(subject) - _said(subject)) if is_named else []
    told = [f"{UNSEEN}: {subject.name} {address:#010x} {SILENT}" for address in left[:MOST_SHOWN]]
    more = [f"{UNSEEN}: {len(left) - MOST_SHOWN} more"] if len(left) > MOST_SHOWN else []
    return [*_refused(subject), *told, *more]
