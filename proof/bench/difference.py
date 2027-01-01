from __future__ import annotations

from bench.aimed import bytes_apart
from bench.case import Access, Call, Outcome
from bench.layout import Layout
from bench.machine import TOO_MANY_CALLS

MOST_SHOWN = 4

type Trait = str | int | tuple[str, int]


def same_event(first: Call | Access, second: Call | Access) -> bool:
    if not isinstance(first, Call) or not isinstance(second, Call):
        return first == second or _same_access(first, second)
    if first.callee != second.callee or bytes_apart(first.memory, second.memory, first.aims, second.aims) or not _is_as_long(first, second):
        return False
    return all(_same_argument(left, right) for left, right in zip(first.arguments, second.arguments, strict=first.is_whole))


def _is_as_long(first: Call, second: Call) -> bool:
    return len(first.arguments) == len(second.arguments) or not first.is_whole and len(first.arguments) < len(second.arguments)


def _same_access(first: Call | Access, second: Call | Access) -> bool:
    if not isinstance(first, Access) or not isinstance(second, Access) or first.memory is None or second.memory is None:
        return False
    is_same = (first.kind, first.address, first.size, first.value) == (second.kind, second.address, second.size, second.value)
    return is_same and not bytes_apart(first.memory, second.memory, first.aims, second.aims)


def _same_argument(first: object, second: object) -> bool:
    if not isinstance(first, tuple) or not isinstance(second, tuple):
        return first == second
    return len(first[1]) == len(second[1]) and all(
        left is None or left == right for left, right in zip(first[1], second[1], strict=True)
    )


def _shown(event: Call | Access) -> str:
    if isinstance(event, Access):
        after = "" if event.memory is None else f" after {len(event.memory)} changed bytes"
        return f"{event.kind} {event.address:#010x} {event.size} {event.value:#x}{after}"
    arguments = [f"{value:#x}" if isinstance(value, int) else "stack" for value in event.arguments]
    return f"call {event.callee:#010x}({', '.join(arguments)}) after {len(event.memory)} changed bytes"


def difference_so_far(original: Outcome, ours: Outcome) -> str | None:
    if ours.fault != TOO_MANY_CALLS:
        return f"ours: {ours.fault or 'it returns'} where the original goes on calling"
    return _apart(original, ours)


def first_event_apart(original: Outcome, ours: Outcome) -> str | None:
    for rank, (first, second) in enumerate(zip(original.events, ours.events, strict=False)):
        if not same_event(first, second):
            return f"event {rank}: {_shown(first)}, ours {_shown(second)}"
    return None


def _apart(original: Outcome, ours: Outcome) -> str | None:
    apart = first_event_apart(original, ours)
    if apart is not None:
        return apart
    if len(original.events) != len(ours.events):
        return f"{len(original.events)} events, ours {len(ours.events)}"
    return None


def difference_of(original: Outcome, ours: Outcome, layout: Layout) -> str | None:
    if ours.fault:
        return f"ours: {ours.fault}"
    if not ours.is_saved:
        return "ours: a saved register or the stack is lost"
    if layout.result.form != "void" and original.result != ours.result:
        return f"result {original.result:#x}, ours {ours.result:#x}"
    if layout.result.form == "wide" and original.high != ours.high:
        return f"high half of the result {original.high:#x}, ours {ours.high:#x}"
    apart = _apart(original, ours)
    if apart is not None:
        return apart
    return memory_apart(original, ours)


def _traits_of_events(first: Call | Access, second: Call | Access) -> set[Trait]:
    if type(first) is not type(second):
        return {"kind"}
    found: set[Trait] = {address for address, _ in bytes_apart(first.memory or {}, second.memory or {}, first.aims, second.aims)}
    if isinstance(first, Access):
        return found | {name for name in ("kind", "address", "size", "value") if getattr(first, name) != getattr(second, name)}
    if first.callee != second.callee or not _is_as_long(first, second):
        return {"kind"}
    return found | {("argument", rank) for rank, pair in enumerate(zip(first.arguments, second.arguments, strict=False)) if not _same_argument(*pair)}


def _traits_at_the_end(first: Outcome, second: Outcome, layout: Layout) -> set[Trait]:
    found: set[Trait] = {address for address, _ in bytes_apart(first.memory, second.memory, first.aims, second.aims)}
    names = ["fault", "is_saved"]
    if first.fault is None and layout.result.form != "void":
        names += ["result", "high"] if layout.result.form == "wide" else ["result"]
    return found | {name for name in names if getattr(first, name) != getattr(second, name)}


def traits_apart(first: Outcome, second: Outcome, layout: Layout) -> tuple[int, set[Trait]]:
    for rank, pair in enumerate(zip(first.events, second.events, strict=False)):
        if not same_event(*pair):
            return rank, _traits_of_events(*pair)
    count = min(len(first.events), len(second.events))
    return count, {"count"} if len(first.events) != len(second.events) else _traits_at_the_end(first, second, layout)


def memory_apart(original: Outcome, ours: Outcome) -> str | None:
    apart = bytes_apart(original.memory, ours.memory, original.aims, ours.aims)[:MOST_SHOWN]
    return "memory " + ", ".join(f"{address:#010x}={byte:#04x}" for address, byte in apart) if apart else None
