from __future__ import annotations

import bisect
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from batching.csource import Body, Constant, Edit, bodies_of, constants_in, parameter_types, result_type, with_helpers
from batching.files import read_text
from batching.gamemap import Function, GameMap, Place
from batching.listing import Listing
from batching.tree import ROM, Tree, Written

TYPE, BOUND, JUSTIFIED, PLAIN = "type", "bound", "justified", "plain"
FAMILIES = (BOUND, JUSTIFIED, TYPE)
OTHER_SIGN = {"u8": "s8", "s8": "u8", "u16": "s16", "s16": "u16"}
NARROWER = {"u16": "u8", "s16": "u8", "int": "s16", "s32": "s16", "u32": "u16"}
RANGES, DOMAINS = ROM / "ranges.txt", ROM / "domains.txt"
INFEASIBLE, JUSTIFICATIONS = ROM / "infeasible.txt", ROM / "justified.txt"
MOST_ELEMENTS = 256
COMPARED = re.compile(r"cmp\w*\t(?P<register>\w+), #(?P<value>\d+)")
INDEXED = re.compile(r"\w+\tpc, \[?pc, (?P<register>\w+)")
WRITTEN = re.compile(r"(?P<name>\w+)\t(?P<register>\w+)(?:, (?P<from>\w+))?")
KEPT = ("add", "and", "asr", "lsl", "lsr", "mov", "sub")
CLOBBERED = ("r0", "r1", "r2", "r3", "ip")
SILENT = ("cmp", "cmn", "str", "teq", "tst")
FARTHEST_LOAD = 24


@dataclass(frozen=True)
class Fault:
    family: str
    function: str
    told: str
    edits: tuple[Edit, ...]
    rows: tuple[tuple[Path, str], ...] = ()
    touched: tuple[str, ...] = ()

    @property
    def identity(self) -> str:
        return f"{self.family} {self.function} {self.told}"

    def with_rows(self, *rows: tuple[Path, str]) -> Fault:
        return replace(self, rows=(*self.rows, *rows))


@dataclass(frozen=True)
class Field:
    base: int
    step: int
    count: int
    offset: int

    def row(self, function: str, most: int) -> str:
        return f"{function} {self.base:#010x} {self.step:#x} {self.count} {self.offset:#x} 1 {most}"


def loaded_at(listing: Listing, at: int, register: str) -> int | None:
    for before in range(at - 4, max(listing.function.address, at - 4 * FARTHEST_LOAD) - 4, -4):
        if listing.lines[before].is_call and register in CLOBBERED:
            return None
        read = WRITTEN.match(listing.lines[before].text)
        if read is None or before not in listing.reached or read["register"] != register or read["name"].startswith(SILENT):
            continue
        if read["name"].startswith("ldr"):
            return before
        if not read["name"].startswith(KEPT) or read["from"] is None:
            return None
        register = read["from"]
    return None


class Planter:
    def __init__(self, game: GameMap, tree: Tree, written: dict[Place, Written], listings: dict[Place, Listing]) -> None:
        self.game, self.tree, self.written, self.listings = game, tree, written, listings
        self.places = list(listings)
        self.texts: dict[Path, str] = {}
        self.bodies: dict[Path, list[Body]] = {}
        self.data = {module: [] for module, _ in tree.names}
        for module, address in sorted(tree.names):
            if not tree.is_function((module, address)):
                self.data[module].append(address)

    def text(self, path: Path) -> str:
        if path not in self.texts:
            self.texts[path] = read_text(self.tree.root / path)
        return self.texts[path]

    def bodies_in(self, path: Path) -> list[Body]:
        if path not in self.bodies:
            self.bodies[path] = list(bodies_of(path, self.text(path)))
        return self.bodies[path]

    def every(self) -> list[Fault]:
        found = (fault for place in self.places for fault in (*self._types(place), *self._constants(place)))
        return list(dict.fromkeys(found))

    def _users(self, name: str) -> tuple[str, ...]:
        place = self.tree.places[name]
        calling = [each for each in self.places if place in self._function(each).calls]
        return tuple(self.written[each].name for each in dict.fromkeys([*calling, *([place] if place in self.places else [])]))

    def _function(self, place: Place) -> Function:
        return self.game.functions(place[0])[place[1]]

    def _spans(self, name: str) -> list[tuple[Path, int, int]]:
        declared = self.tree.declarations.get(name)
        if declared is None or not declared.is_function:
            return []
        spans, written = [(declared.path, declared.start, declared.end)], self.written.get(self.tree.places[name])
        if written is not None:
            found = [body for body in self.bodies_in(written.source) if body.name == name]
            if len(found) != 1:
                return []
            spans.append((written.source, found[0].start, self.text(written.source).index("{", found[0].start)))
        return spans

    def _types(self, place: Place) -> Iterator[Fault]:
        for target in dict.fromkeys((place, *self._function(place).calls)):
            name = self.tree.names.get(target) if target[0] is not None else None
            spans = self._spans(name) if name is not None else []
            if not spans:
                continue
            lists = [parameter_types(self.text(path), start, end) for path, start, end in spans]
            if len({len(each) for each in lists}) == 1:
                for rank, types in enumerate(zip(*lists, strict=True)):
                    yield from self._change(TYPE, name, f"parameter {rank}", spans, types, OTHER_SIGN)
            results = tuple(result_type(self.text(path), start, end, name) for path, start, end in spans)
            for table in (OTHER_SIGN, NARROWER):
                yield from self._change(JUSTIFIED, name, "result", spans, results, table)

    def _change(
        self, family: str, name: str, part: str, spans: list[tuple[Path, int, int]], types: tuple, table: dict[str, str]
    ) -> Iterator[Fault]:
        if any(each is None for each in types) or len({each[1] for each in types}) != 1 or types[0][1] not in table:
            return
        old, new = types[0][1], table[types[0][1]]
        edits = tuple(Edit(path, start, old, new) for (path, _, _), (start, _) in zip(spans, types, strict=True))
        fault = Fault(family, name, f"{part} of type {new} in place of {old}", edits, (), self._users(name))
        if family == JUSTIFIED:
            fault = fault.with_rows((JUSTIFICATIONS, f"result {name}"))
        yield fault

    def _constants(self, place: Place) -> Iterator[Fault]:
        written = self.written[place]
        text = self.text(written.source)
        for body in with_helpers(written.name, self.bodies_in(written.source), text):
            for each in constants_in(body, text):
                new = f"{each.value + 1:#x}" if each.text.startswith("0x") else str(each.value + 1)
                line = text.count("\n", 0, each.start) + 1
                told = f"{each.sign} {new} in place of {each.text} at {written.source}:{line}"
                fault = Fault(PLAIN, written.name, told, (Edit(each.path, each.start, each.text, new),), (), (written.name,))
                yield fault
                yield from self._hidden(place, fault, each)

    def _hidden(self, place: Place, fault: Fault, constant: Constant) -> Iterator[Fault]:
        most = constant.value if constant.sign in (">", "<=", "...") else constant.value - 1
        if not 0 < most < 255:
            return
        for field in self._fields(place, constant.value):
            yield replace(fault, family=BOUND).with_rows((DOMAINS, field.row(fault.function, most)))

    def _fields(self, place: Place, value: int) -> list[Field]:
        loads = {int(each["at"], 16): each for each in self.game.accesses(place)}
        found = []
        for at, register in self._compared(place, value):
            access = loads.get(loaded_at(self.listings[place], at, register) or 0)
            if access is None or access["write"] or access["width"] != 1 or len(access["steps"]) > 1:
                continue
            base = access["base"]
            field = self._field(base["module"], int(base["address"], 16), access) if base["kind"] == "fixed" and base["module"] else None
            found += [field] if field is not None else []
        return list(dict.fromkeys(found))

    def _compared(self, place: Place, value: int) -> list[tuple[int, str]]:
        listing = self.listings[place]
        found = ((at, COMPARED.match(listing.lines[at].text)) for at in sorted(listing.reached))
        exact = [(at, read["register"]) for at, read in found if read is not None and abs(int(read["value"]) - value) <= 1]
        for each in self.game.flow(place)["jumps"]:
            at = int(each["address"], 16)
            read = INDEXED.match(listing.lines[at].text)
            if read is not None and 0 <= value - each["lowest"] < each["cases"]:
                exact.append((at, read["register"]))
        return exact

    def _field(self, module: str, base: int, access: dict) -> Field | None:
        starts = self.data.get(module, [])
        rank = bisect.bisect_right(starts, base) - 1
        if rank < 0:
            return None
        start = starts[rank]
        offset = base - start + int(access["offset"], 16)
        if not access["steps"]:
            return Field(start + offset, 1, 1, 0) if offset >= 0 else None
        step = access["steps"][0]
        room = (starts[rank + 1] - start) // step if rank + 1 < len(starts) else 0
        if step < 2 or not 0 < room or not 0 <= offset < step:
            return None
        return Field(start, step, min(room, MOST_ELEMENTS), offset)
