from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from batching.errors import Refused
from batching.gamemap import Function, GameMap, Place, shown
from batching.listing import Images, Listing

CALL, DATA, CONSTANT = "function", "address", "constant"


@dataclass(frozen=True)
class Slot:
    name: str
    kind: str
    offsets: tuple[int, ...]


@dataclass(frozen=True)
class Model:
    functions: tuple[Function, ...]
    slots: tuple[Slot, ...]
    rows: tuple[tuple[tuple[str | None, int], ...], ...]

    @property
    def place(self) -> Place:
        return self.functions[0].place

    def shown(self, name: Callable[[Place], str], only: Collection[Place] | None = None) -> list[str]:
        rows = [f"REPEATED {len(self.functions)} times, first at {shown(self.place)} {name(self.place)}"]
        for slot in self.slots:
            places = " ".join(f"+{offset:#x}" for offset in slot.offsets)
            rows.append(f"{slot.name}: {slot.kind}, in the first body at {places}")
        rows.append("function | " + " | ".join(slot.name for slot in self.slots) if self.slots else "the bodies are the same")
        kept = [each for each in zip(self.functions, self.rows, strict=True) if only is None or each[0].place in {self.place, *only}]
        for function, values in kept:
            told = [_value(value, name) for value in values]
            rows.append(" | ".join([f"{shown(function.place)} {name(function.place)}", *told]))
        if len(kept) < len(self.functions):
            rows.append(f"{len(self.functions) - len(kept)} more in other batches")
        return rows

    def as_rows(self) -> dict:
        return {
            "schema": 1,
            "model": {"module": self.functions[0].module, "address": f"{self.functions[0].address:#010x}"},
            "slots": [
                {"name": slot.name, "kind": slot.kind, "offsets": [f"{each:#x}" for each in slot.offsets]} for slot in self.slots
            ],
            "functions": [
                {
                    "module": function.module,
                    "address": f"{function.address:#010x}",
                    "values": [{"module": module, "value": f"{value:#010x}"} for module, value in values],
                }
                for function, values in zip(self.functions, self.rows, strict=True)
            ],
        }


def _value(value: tuple[str | None, int], name: Callable[[Place], str]) -> str:
    module, number = value
    return f"{number:#x}" if module is None else f"{name((module, number))} ({shown((module, number))})"


def _pointed(game: GameMap, function: Function, value: int) -> str | None:
    known = {module for module, address, _ in function.data if address == value} | {
        module for module, address in function.calls if address == value
    }
    if len(known) == 1:
        return known.pop()
    for module in dict.fromkeys((function.module, "arm9", "arm9-itcm")):
        image = game.images[module]
        if image.start <= value < image.start + image.size:
            return module
    return None


def _differing(listings: Sequence[Listing]) -> list[int]:
    first = listings[0]
    size = first.function.size
    if any(each.function.size != size for each in listings):
        raise Refused("the map", 0, f"the bodies of {shown(first.function.place)} differ in size")
    shift = first.function.address
    found = []
    for offset in range(0, size, 4):
        words = {each.word(each.function.address + offset) for each in listings}
        is_call = shift + offset in first.reached and _leads_out(first, shift + offset)
        if len(words) > 1 or is_call:
            found.append(offset)
    return found


def _leads_out(listing: Listing, at: int) -> bool:
    target = listing.lines[at].target
    return target is not None and not listing.function.address <= target < listing.function.end


def _values(game: GameMap, listings: Sequence[Listing], offset: int) -> tuple[str, tuple[tuple[str | None, int], ...]]:
    values: list[tuple[str | None, int]] = []
    kinds = set()
    for listing in listings:
        at = listing.function.address + offset
        if at in listing.reached and _leads_out(listing, at):
            target = listing.lines[at].target
            modules = {module for module, address in listing.function.calls if address == target}
            values.append((modules.pop() if len(modules) == 1 else None, target or 0))
            kinds.add(CALL)
        elif at in listing.literals:
            value = listing.literals[at]
            module = _pointed(game, listing.function, value)
            values.append((module, value))
            kinds.add(CONSTANT if module is None else CALL if game.function((module, value)) else DATA)
        else:
            raise Refused("the map", 0, f"{shown((listing.function.module, at))} differs and is neither a call nor a literal")
    return kinds.pop() if len(kinds) == 1 else CONSTANT, tuple(values)


def model_of(game: GameMap, images: Images, functions: Sequence[Function]) -> Model:
    found = images.listings(functions)
    listings = [found[each.place] for each in functions]
    columns: dict[tuple[str, tuple[tuple[str | None, int], ...]], list[int]] = {}
    for offset in _differing(listings):
        kind, values = _values(game, listings, offset)
        if len(set(values)) > 1:
            columns.setdefault((kind, values), []).append(offset)
    slots, ranks = [], dict.fromkeys((CALL, DATA, CONSTANT), 0)
    for (kind, _), offsets in columns.items():
        ranks[kind] += 1
        slots.append(Slot(f"{kind}_{ranks[kind]}", kind, tuple(offsets)))
    rows = zip(*(values for _, values in columns), strict=True) if columns else ((),) * len(functions)
    return Model(tuple(functions), tuple(slots), tuple(rows))
