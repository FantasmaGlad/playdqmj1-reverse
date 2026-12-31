from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from player.cartridge import Cartridge, identify
from player.document import Node, open_document
from player.entry import home, way
from player.errors import Refused
from player.explained import Words
from player.function import Function
from player.memory import DTCM, FAST_CODE, ITCM, MODULES, Span, region_at, span
from player.moved import Moves
from player.whole_rom import check_rest

SCHEMA = 1
LARGEST_LISTING = 64 << 20
MOST_FUNCTIONS, MOST_WRITES = 20_000, 200_000
LARGEST_WRITE = 1 << 20
BLOCK = 4096


@dataclass(frozen=True)
class Written:
    span: Span
    data: bytes


@dataclass(frozen=True)
class Listing:
    rom: str
    built: str
    functions: tuple[Function, ...]
    writes: tuple[Written, ...]


@dataclass(frozen=True)
class Built:
    cartridge: Cartridge
    functions: tuple[Function, ...]
    writes: tuple[Written, ...]
    numbers: tuple[Span, ...] = ()

    def laid_anew(self) -> set[str]:
        return {one.module for one in self.functions if not one.keeps_its_entry}


def _counter(node: Node) -> int | None:
    if node.value is None:
        return None
    counter = node.address()
    if counter % 4:
        raise node.refuse("a counter is a whole word")
    region_at(counter, 4)
    return counter


def _check_counter(node: Node, counter: int, writes: tuple[Written, ...]) -> None:
    for one in writes:
        at = counter - one.span.address
        if 0 <= at <= len(one.data) - 4:
            if any(one.data[at:at + 4]):
                raise node.refuse(f"the counter at {counter:#010x} does not start at zero")
            return
    raise node.refuse(f"the counter at {counter:#010x} is in no write")


def _function(node: Node) -> Function:
    fields = node.table({"module", "address", "name", "placed", "entry", "counter", "written"})
    module, address = fields["module"].one_of(MODULES), fields["address"].address()
    span(module, address, 4, node.where)
    placed, entry = fields["placed"].address(), fields["entry"].address()
    for pointer in (placed, entry):
        region_at(pointer & ~1, 2)
    return Function(
        module, address, fields["name"].text(200), placed, entry, _counter(fields["counter"]),
        fields["written"].boolean(),
    )


def _written(node: Node) -> Written:
    fields = node.table({"module", "address", "bytes"})
    text = fields["bytes"].text(2 * LARGEST_WRITE)
    try:
        data = bytes.fromhex(text)
    except ValueError as error:
        raise fields["bytes"].refuse("expected bytes in hexadecimal") from error
    module, address = fields["module"].one_of(MODULES), fields["address"].address()
    return Written(span(module, address, len(data), node.where), data)


def _listing(node: Node) -> Listing:
    fields = node.table({"schema", "rom", "built", "functions", "writes"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    functions = tuple(_function(one) for one in fields["functions"].items(1, MOST_FUNCTIONS))
    counters = [one.counter for one in functions if one.counter is not None]
    entries = [(one.module, one.address) for one in functions]
    for values, what in ((counters, "counter"), (entries, "function")):
        if len(set(values)) != len(values):
            raise fields["functions"].refuse(f"a {what} is listed twice")
    writes = tuple(_written(one) for one in fields["writes"].items(1, MOST_WRITES))
    writes = tuple(sorted(writes, key=lambda one: (one.span.module, one.span.address)))
    for before, after in zip(writes, writes[1:]):
        if before.span.module == after.span.module and after.span.start < before.span.end:
            raise fields["writes"].refuse(f"two writes overlap at {after.span.text()}")
    for counter in counters:
        _check_counter(fields["functions"], counter, writes)
    return Listing(fields["rom"].sha256(), fields["built"].sha256(), functions, writes)


def differing(left: bytes, right: bytes) -> Iterator[int]:
    for block in range(0, len(left), BLOCK):
        one, other = left[block:block + BLOCK], right[block:block + BLOCK]
        if one != other:
            yield from (block + k for k, (x, y) in enumerate(zip(one, other)) if x != y)


def _check_module(
    original: Cartridge, built: Cartridge, module: str, writes: list[Written]
) -> None:
    before, after = original.images[module], built.images[module]
    if module == ITCM:
        before = before.ljust(len(after), b"\0")
    if len(before) != len(after) or original.base_of(module) != built.base_of(module):
        raise Refused(f"{built.path}: {module} has changed size or place")
    listed = bytearray(before)
    for one in writes:
        start = one.span.address - built.base_of(module)
        if start < 0 or start + len(one.data) > len(after):
            raise Refused(f"{built.path}: the write at {one.span.text()} is out of the module")
        listed[start:start + len(one.data)] = one.data
    wrong = next(differing(bytes(listed), after), None)
    if wrong is not None:
        address = built.base_of(module) + wrong
        raise Refused(f"{built.path}: the listing is not the rom at {module} {address:#010x}")


def _check_entry(built: Cartridge, function: Function) -> None:
    start = function.address - built.base_of(function.module)
    if not 0 <= start <= len(built.images[function.module]) - 4:
        raise Refused(f"{built.path}: {function.name} is out of {function.module}")


def _check_places(built: Cartridge, functions: tuple[Function, ...]) -> None:
    places = [(home(built, one.module, one.placed & ~1), one.placed & ~1) for one in functions]
    if len(set(places)) != len(places):
        raise Refused(f"{built.path}: a place is listed twice")


def _check_place(original: Cartridge, function: Function) -> None:
    counter = function.counter
    if counter is None or FAST_CODE.holds(counter, 4) and counter >= original.fast_code_end:
        return
    place = f"the counter at {counter:#010x} is in a place of the original"
    raise Refused(f"{function.name}: {place}")


def open_built(path: Path, original: Cartridge, atlas: Path) -> Built:
    listing = open_document(path.with_suffix(".json"), LARGEST_LISTING, _listing)
    if listing.rom != original.sha256:
        raise Refused(f"{path}: built from the rom {listing.rom}, not from {original.sha256}")
    cartridge = identify(path, listing.built)
    for module in MODULES:
        writes = [one for one in listing.writes if one.span.module == module]
        _check_module(original, cartridge, module, writes)
    same = cartridge.images[DTCM] == original.images[DTCM]
    if not same or cartridge.zeroed != original.zeroed:
        raise Refused(f"{path}: the fast data differ and no listing can say it")
    check_rest(original.path, cartridge.path)
    _check_places(cartridge, listing.functions)
    for function in listing.functions:
        _check_entry(cartridge, function)
        _check_place(original, function)
        if way(cartridge, function, function.entry) is None:
            where = f"{function.name} has its entry at {function.entry:#010x}"
            raise Refused(f"{path}: {where}, which does not lead to its code")
        if function.written and function.counter is None and not function.keeps_its_entry:
            raise Refused(f"{path}: {function.name} has a new entry and no counter to prove it")
    moves = Moves(original, cartridge, listing.functions, atlas)
    moves.check()
    return Built(cartridge, listing.functions, listing.writes, Words(moves).check())
