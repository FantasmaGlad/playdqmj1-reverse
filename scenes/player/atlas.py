from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from player.cartridge import Cartridge
from player.document import Node, open_document
from player.errors import Refused
from player.memory import REGION_OF

SCHEMA = 1
LARGEST_FACTS = 16 << 20
MOST_FUNCTIONS = 20_000
ARM, THUMB = "arm", "thumb"


@dataclass(frozen=True)
class Body:
    size: int
    mode: str


@dataclass(frozen=True)
class Facts:
    module: str
    image: str
    bodies: dict[int, Body]


def _facts(node: Node) -> Facts:
    fields = node.holding({"schema", "module", "image", "functions"})
    fields["schema"].integer(SCHEMA, SCHEMA)
    module, bodies = fields["module"].one_of(tuple(REGION_OF)), {}
    for one in fields["functions"].items(0, MOST_FUNCTIONS):
        told = one.holding({"address", "size", "mode"})
        address = told["address"].address()
        size = told["size"].integer(1, REGION_OF[module].size)
        if address in bodies:
            raise one.refuse("a function is listed twice")
        bodies[address] = Body(size, told["mode"].one_of((ARM, THUMB)))
    places = sorted(bodies)
    if any(one + bodies[one].size > other for one, other in zip(places, places[1:])):
        raise node.refuse("two functions overlap")
    return Facts(module, fields["image"].holding({"sha256"})["sha256"].sha256(), bodies)


def bodies(directory: Path, original: Cartridge, module: str) -> dict[int, Body]:
    path = directory / module / "facts.json"
    facts = open_document(path, LARGEST_FACTS, _facts)
    if (facts.module, facts.image) != (module, hashlib.sha256(original.images[module]).hexdigest()):
        raise Refused(f"{path}: the map is not that of {module} in this rom")
    return facts.bodies
