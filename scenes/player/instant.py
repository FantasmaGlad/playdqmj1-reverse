from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from player.document import Node, distinct, open_document
from player.memory import MAIN

SCHEMA = 1
LARGEST_FILE = 64 << 10
MOST_CONDITIONS = 8
INSTANTS = Path(__file__).resolve().parents[1] / "instants.json"
REST, POINT = "rest", "point"


@dataclass(frozen=True)
class Condition:
    address: int
    mask: int
    value: int


@dataclass(frozen=True)
class Instants:
    point: int
    rest: tuple[Condition, ...]

    def order(self) -> str:
        words = [f"await {self.point:08x} {len(self.rest)}"]
        words += [f"{one.address:08x} {one.mask:08x} {one.value:08x}" for one in self.rest]
        return " ".join(words)


def _condition(node: Node) -> Condition:
    fields = node.table({"name", "address", "mask", "value", "proof"})
    fields["name"].name()
    fields["proof"].text()
    address, mask, value = (fields[name].address() for name in ("address", "mask", "value"))
    if address % 4 or not MAIN.holds(address, 4):
        raise node.refuse("a condition is on a whole word of the main memory")
    if not mask or value & ~mask:
        raise node.refuse("the value goes out of the mask")
    return Condition(address, mask, value)


def _instants(node: Node) -> Instants:
    fields = node.table({"schema", "point", "rest"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    point = fields["point"].table({"address", "proof"})
    point["proof"].text()
    entries = fields["rest"].items(1, MOST_CONDITIONS)
    rest = tuple(_condition(one) for one in entries)
    distinct(fields["rest"], [one.address for one in rest])
    return Instants(point["address"].address(), rest)


def load_instants(path: Path = INSTANTS) -> Instants:
    return open_document(path, LARGEST_FILE, _instants)
