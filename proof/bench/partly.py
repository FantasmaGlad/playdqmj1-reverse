from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from bench.case import UNDEFINED, Outcome, Told
from bench.decode import EQUAL, SIDES
from bench.difference import first_event_apart, memory_apart
from bench.watch import Coverage, Goals, Seen

LONGER = (1, 2, 8)

type Mark = tuple[int, int]


@dataclass
class Glimpses:
    kinds: dict[str, Coverage] = field(default_factory=dict)

    @property
    def seen(self) -> set[Seen]:
        return set().union(*(each.seen for each in self.kinds.values()))

    def add(self, kind: str, seen: set[Seen], blocks: set[tuple[int, int]]) -> None:
        coverage = self.kinds.setdefault(kind, Coverage())
        coverage.seen |= seen
        coverage.blocks |= blocks


def _bytes(value: Told, size: int) -> list[Told]:
    return list(value.to_bytes(size, "little")) if isinstance(value, int) else [(*value, rank) for rank in range(size)]


def marks_of(outcome: Outcome) -> list[Mark]:
    held: dict[int, Told] = {}
    marks, mark = [(0, 0)], 0
    for rank, address, size, value in outcome.log:
        for at, byte in enumerate(_bytes(value, size), address):
            first = outcome.base.get(at)
            for each in (held.get(at, first), byte):
                mark ^= hash((at, each)) if each != first else 0
            held[at] = byte
        marks.append((rank, mark))
    return marks


def _last(outcome: Outcome) -> Mark:
    return len(outcome.events), marks_of(outcome)[-1][1]


def _reached(outcome: Outcome) -> set[Mark]:
    marks, events = marks_of(outcome), len(outcome.events)
    found = set(marks)
    for (first, mark), (last, _) in zip(marks, [*marks[1:], (events, 0)], strict=True):
        found |= {(rank, mark) for rank in range(first, last + 1)}
    return found


def undefined_difference(original: Outcome, ours: Outcome) -> str | None:
    apart = first_event_apart(original, ours)
    if apart is not None:
        return apart
    is_stopped_alike = ours.is_cut and ours.fault == UNDEFINED and not original.is_alone
    if _last(original) in ({_last(ours)} if is_stopped_alike else _reached(ours)):
        return None
    before = f"{len(original.events)} events before an undefined value, ours {len(ours.events)}"
    if len(ours.events) < len(original.events):
        return f"ours: {ours.fault or 'it returns'}, {before}"
    if not ours.is_cut:
        return f"{before}: ours never leaves the memory as the original does there"
    if ours.fault != UNDEFINED:
        return f"ours: {ours.fault}"
    if len(ours.events) != len(original.events):
        return before
    return f"before an undefined value, {memory_apart(original, ours) or 'memory'}"


def _histories(outcome: Outcome) -> dict[int, list[Told]]:
    found: dict[int, list[Told]] = {}
    for _, address, size, value in outcome.log:
        for at, byte in enumerate(_bytes(value, size), address):
            history = found.setdefault(at, [])
            if byte != (history[-1] if history else outcome.base.get(at)):
                history.append(byte)
    return found


def _is_begun_by(whole: Outcome, first: Outcome) -> bool:
    if len(first.events) > len(whole.events):
        return False
    further = _histories(whole)
    return all(_starts(further.get(at, []), history) for at, history in _histories(first).items())


def _starts(whole: list[Told], first: list[Told]) -> bool:
    return whole[: len(first)] == first


def _is_within(part: list[Told], whole: list[Told]) -> bool:
    left = iter(whole)
    return all(any(each == byte for each in left) for byte in part)


def _rests_alike(original: tuple[Outcome, Outcome], ours: tuple[Outcome, Outcome]) -> bool:
    if any(len(first.events) > len(whole.events) for first, whole in ((original[0], ours[1]), (ours[0], original[1]))):
        return False
    base = ours[0].base | original[0].base
    theirs, mine = ([_histories(each) for each in played] for played in (original, ours))
    for at in set().union(*theirs, *mine):
        (first, whole), (own, own_whole) = ([each.get(at, []) for each in played] for played in (theirs, mine))
        if _starts(own_whole, first) and _starts(whole, own):
            continue
        is_settled = first == whole and own == own_whole
        if not is_settled or [base.get(at), *first][-1] != [base.get(at), *own][-1] or not _is_within(own, first):
            return False
    return True


def endless_difference(original: Outcome, ours: Outcome, longer: Callable[[bool, int], Outcome]) -> str | None:
    apart = first_event_apart(original, ours)
    if apart is not None:
        return apart
    whole = {False: original, True: ours}
    for bounded, is_ours in ((original, True), (ours, False)):
        for times in LONGER:
            whole[is_ours] = longer(is_ours, times) if times > 1 else whole[is_ours]
            if is_ours and whole[True].fault is None:
                return "ours: it returns where the original never ends"
            apart = first_event_apart(*((bounded, whole[True]) if is_ours else (whole[False], bounded)))
            if apart is not None:
                return apart
            if _is_begun_by(whole[is_ours], bounded):
                break
        else:
            whole[False] = whole[False] if not is_ours else longer(False, LONGER[-1])
            whole[True] = whole[True] if is_ours else longer(True, LONGER[-1])
            if whole[True].fault is None:
                return "ours: it returns where the original never ends"
            is_alike = _rests_alike((original, whole[False]), (ours, whole[True]))
            return None if is_alike else f"in a loop that never ends, {memory_apart(original, ours) or 'the events'}"
    return None


def seen_only_there(goals: Goals, wanted: frozenset[Seen], seen: set[Seen]) -> list[str]:
    found = [(at, side if isinstance(side, str) else SIDES[side] if kind == "outcome" else f"case {side}") for kind, at, side in goals.outcomes & seen]
    found += [(at, EQUAL) for at in goals.equalities if ("near", at, 0) in seen]
    found += [(at, "stored") for at, rank in goals.stores if ("store", at, rank) in seen]
    mine = sorted({(at, outcome) for _, at, outcome, _ in wanted & seen})
    return [*(f"{at:#010x} {told}" for at, told in sorted(set(found))), *(f"ours {at:#010x} {told}" for at, told in mine)]
