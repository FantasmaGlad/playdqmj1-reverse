from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from player.document import Node, distinct, open_document
from player.memory import DTCM, PLACES, Span, region_at, span, word

SCHEMA = 1
LARGEST_FILE = 64 << 10
MOST_EXCLUSIONS = 64
MOST_VALUES = 4
BITS, FILES, REGISTERS, ROM = "bits", "files", "registers", "rom"
SENDING, STACK, TAIL, VALUES = "sending", "stack", "tail", "values"
SIZES = {
    BITS: (4, 4), FILES: (4, 64 << 10), REGISTERS: (72, 72), ROM: (1, 512),
    SENDING: (8, 8), STACK: (4, 16 << 10), TAIL: (8, 1 << 10), VALUES: (1, 4),
}
WHOLE_WORDS = (BITS, FILES, REGISTERS, SENDING, STACK, TAIL)
PARAMETERS = {ROM: "offset", BITS: "mask", STACK: "pointer", VALUES: "values"}
INTERRUPTS = "interrupts"
HEADER_SIZE = 0x200


@dataclass(frozen=True)
class Exclusion:
    name: str
    span: Span
    rule: str
    proof: str
    parameter: int | tuple[int, ...] | None = None


@dataclass(frozen=True)
class Side:
    data: bytes
    header: bytes
    files_offset: int


def _parameter(rule: str, node: Node, size: int) -> int | tuple[int, ...] | None:
    if rule == ROM:
        return node.integer(0, HEADER_SIZE - size)
    if rule == BITS:
        mask = node.address()
        if mask.bit_count() != 1:
            raise node.refuse("expected a mask of one bit")
        return mask
    if rule == VALUES:
        values = [one.address() for one in node.items(2, MOST_VALUES)]
        distinct(node, values)
        return tuple(values)
    if node.value == INTERRUPTS:
        return None
    pointer = node.address()
    region_at(pointer, 4)
    return pointer


def _exclusion(node: Node) -> Exclusion:
    required = {"name", "module", "address", "bytes", "rule", "proof"}
    fields = node.table(required, set(PARAMETERS.values()))
    rule = fields["rule"].one_of(tuple(SIZES))
    for owner, name in PARAMETERS.items():
        if (rule == owner) != (name in fields):
            raise node.refuse(f"{name} goes with the rule {owner} and no other")
    size = fields["bytes"].integer(*SIZES[rule])
    place = span(fields["module"].one_of(PLACES), fields["address"].address(), size, node.where)
    if rule in WHOLE_WORDS and (place.start % 4 or size % 4):
        raise node.refuse(f"the rule {rule} covers whole words")
    if rule == STACK and place.module != DTCM:
        raise node.refuse(f"the rule {rule} covers the fast data")
    parameter = None
    if rule in PARAMETERS:
        parameter = _parameter(rule, fields[PARAMETERS[rule]], size)
    return Exclusion(fields["name"].name(), place, rule, fields["proof"].text(), parameter)


def _exclusions(node: Node) -> dict[str, Exclusion]:
    fields = node.table({"schema", "exclusions"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    entries = fields["exclusions"]
    found = [_exclusion(one) for one in entries.items(0, MOST_EXCLUSIONS)]
    distinct(entries, [one.name for one in found])
    for overlay in {one.span.module for one in found} | {"arm9"}:
        places = sorted(
            (one.span.region.name, one.span.start, one.span.end)
            for one in found if one.span.module in (overlay, "arm9", DTCM)
        )
        for before, after in zip(places, places[1:]):
            if before[0] == after[0] and after[1] < before[2]:
                raise entries.refuse("two exclusions overlap")
    return {one.name: one for one in found}


def load_exclusions(path: Path) -> dict[str, Exclusion]:
    return open_document(path, LARGEST_FILE, _exclusions)


def _moved_files(mine: Side, other: Side) -> bytes:
    shift = other.files_offset - mine.files_offset
    kept = bytearray(other.data)
    for at in range(0, len(mine.data), 4):
        if word(mine.data, at) + shift == word(other.data, at):
            kept[at:at + 4] = mine.data[at:at + 4]
    return bytes(kept)


def _counted(one: Exclusion, mine: Side, other: Side) -> bytes:
    count = word(mine.data, 0)
    if count != word(other.data, 0) or 4 * count + 4 > one.span.size:
        return other.data
    kept = 4 * count + 4
    return other.data[:kept] + mine.data[kept:]


def between_two_lists(mine: bytes, other: bytes) -> bool:
    ends = [word(data, 0) + word(data, 4) for data in (mine, other)]
    return ends[0] != ends[1] and 0 in (word(mine, 4), word(other, 4))


def _explained(one: Exclusion, mine: Side, other: Side) -> bool:
    if one.rule in (REGISTERS, STACK):
        return True
    if one.rule == VALUES:
        held = {int.from_bytes(side.data, "little") for side in (mine, other)}
        return held <= set(one.parameter)
    if one.rule == ROM:
        ends = slice(one.parameter, one.parameter + one.span.size)
        return (mine.data, other.data) == (mine.header[ends], other.header[ends])
    if one.rule == BITS:
        return not (word(mine.data, 0) ^ word(other.data, 0)) & ~one.parameter
    ends = [word(side.data, 0) + word(side.data, 4) for side in (mine, other)]
    return ends[0] == ends[1] or between_two_lists(mine.data, other.data)


def reconciled(one: Exclusion, mine: Side, other: Side) -> bytes:
    if one.rule == FILES:
        return _moved_files(mine, other)
    if one.rule == TAIL:
        return _counted(one, mine, other)
    return mine.data if _explained(one, mine, other) else other.data
