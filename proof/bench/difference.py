from __future__ import annotations

from bench.case import Access, Call, Outcome
from bench.layout import Layout
from bench.machine import TOO_MANY_CALLS


def same_event(first: Call | Access, second: Call | Access) -> bool:
    if not isinstance(first, Call) or not isinstance(second, Call):
        return first == second
    if first.callee != second.callee or first.memory != second.memory or len(first.arguments) != len(second.arguments):
        return False
    return all(_same_argument(left, right) for left, right in zip(first.arguments, second.arguments, strict=True))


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


def _apart(original: Outcome, ours: Outcome) -> str | None:
    for rank, (first, second) in enumerate(zip(original.events, ours.events, strict=False)):
        if not same_event(first, second):
            return f"event {rank}: {_shown(first)}, ours {_shown(second)}"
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
    if original.memory != ours.memory:
        apart = sorted(set(original.memory.items()) ^ set(ours.memory.items()))[:4]
        return "memory " + ", ".join(f"{address:#010x}={byte:#04x}" for address, byte in apart)
    return None
