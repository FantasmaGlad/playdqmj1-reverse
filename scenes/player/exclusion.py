from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from player.document import Node, distinct, open_document
from player.memory import DTCM, PLACES, Span, region_at, span, word
from player.stream import PLAYER_SIZE

SCHEMA = 1
LARGEST_FILE = 64 << 10
MOST_EXCLUSIONS = 64
FILES, ROM, STACK, TAIL = "files", "rom", "stack", "tail"
DEAD = "dead"
SOUND, FRAME, STREAM = "sound", "frame", "stream"
SIZES = {
    FILES: (4, 64 << 10), ROM: (1, 512), STACK: (4, 16 << 10), DEAD: (4, 16 << 10), TAIL: (8, 1 << 10),
    SOUND: (4, 8 << 10), FRAME: (4, 4), STREAM: (PLAYER_SIZE, PLAYER_SIZE),
}
WHOLE_WORDS = (FILES, STACK, DEAD, TAIL, SOUND, FRAME, STREAM)
PARAMETERS = {"offset": (ROM,), "pointer": (STACK, DEAD), "watched": (SOUND,), "stack": (FRAME,)}
INTERRUPTS = "interrupts"
HEADER_SIZE = 0x200


@dataclass(frozen=True)
class Exclusion:
    name: str
    span: Span
    rule: str
    proof: str
    parameter: int | None = None
    watched: bool = False
    stack: Span | None = None

    def holds(self, address: int) -> bool:
        return self.stack.address <= address < self.stack.address + self.stack.size


@dataclass(frozen=True)
class Side:
    data: bytes
    header: bytes
    files_offset: int


def _parameter(rule: str, node: Node, size: int) -> int | None:
    if rule == ROM:
        return node.integer(0, HEADER_SIZE - size)
    if node.value == INTERRUPTS:
        return None
    pointer = node.address()
    region_at(pointer, 4)
    return pointer


def _exclusion(node: Node) -> Exclusion:
    required = {"name", "module", "address", "bytes", "rule", "proof"}
    fields = node.table(required, set(PARAMETERS))
    rule = fields["rule"].one_of(tuple(SIZES))
    for name, owners in PARAMETERS.items():
        if (rule in owners) != (name in fields):
            raise node.refuse(f"{name} goes with the rule {' or '.join(owners)} and no other")
    size = fields["bytes"].integer(*SIZES[rule])
    place = span(fields["module"].one_of(PLACES), fields["address"].address(), size, node.where)
    if rule in WHOLE_WORDS and (place.start % 4 or size % 4):
        raise node.refuse(f"the rule {rule} covers whole words")
    if rule in (STACK, DEAD) and place.module != DTCM:
        raise node.refuse(f"the rule {rule} covers the fast data")
    parameter = None
    if rule in (ROM, STACK, DEAD):
        parameter = _parameter(rule, fields["offset" if rule == ROM else "pointer"], size)
    watched = rule == SOUND and fields["watched"].boolean()
    return Exclusion(fields["name"].name(), place, rule, fields["proof"].text(), parameter, watched)


def _framed(node: Node, one: Exclusion, found: list[Exclusion]) -> Exclusion:
    if one.rule != FRAME:
        return one
    name = node.holding({"stack"})["stack"]
    stacks = {each.name: each.span for each in found if each.rule == STACK}
    return replace(one, stack=stacks[name.one_of(tuple(stacks))])


def _exclusions(node: Node) -> dict[str, Exclusion]:
    fields = node.table({"schema", "exclusions"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    entries = fields["exclusions"]
    found = [_exclusion(one) for one in entries.items(0, MOST_EXCLUSIONS)]
    distinct(entries, [one.name for one in found])
    if sum(one.watched for one in found) > 1:
        raise entries.refuse("an emulator watches one place at a time")
    pairs = zip(entries.items(0, MOST_EXCLUSIONS), found)
    found = [_framed(each, one, found) for each, one in pairs]
    whole = {(one.span, one.parameter) for one in found if one.rule == STACK}
    alone = [
        one for one in found if one.rule != DEAD or (one.span, one.parameter) not in whole
    ]
    for overlay in {one.span.module for one in alone} | {"arm9"}:
        places = sorted(
            (one.span.region.name, one.span.start, one.span.end)
            for one in alone if one.span.module in (overlay, "arm9", DTCM)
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


def _explained(one: Exclusion, mine: Side, other: Side) -> bool:
    if one.rule in (STACK, SOUND):
        return True
    if one.rule == FRAME:
        return one.holds(word(mine.data, 0)) and one.holds(word(other.data, 0))
    ends = slice(one.parameter, one.parameter + one.span.size)
    return (mine.data, other.data) == (mine.header[ends], other.header[ends])


def reconciled(one: Exclusion, mine: Side, other: Side) -> bytes:
    if one.rule == FILES:
        return _moved_files(mine, other)
    if one.rule == TAIL:
        return _counted(one, mine, other)
    return mine.data if _explained(one, mine, other) else other.data
