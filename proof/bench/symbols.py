from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from bench.errors import Refused
from bench.files import read_text
from bench.gamemap import HELPERS, MODULES, GameMap, Place

FOLDER = Path("rom/eur")
LARGEST_LIST = 16 << 20
RUNTIME = "__aeabi_"
LINE = re.compile(r"(?P<name>[A-Za-z_]\w*) (?P<address>0x[0-9a-f]{8})")


@dataclass(frozen=True)
class Symbol:
    name: str
    module: str
    address: int
    is_function: bool

    @property
    def place(self) -> Place:
        return self.module, self.address


def rows_of(path: Path) -> Iterator[tuple[int, str]]:
    text = read_text(path, LARGEST_LIST)
    if text and not text.endswith("\n"):
        raise Refused(path, text.count("\n") + 1, "no line break at the end of the file")
    yield from enumerate(text.splitlines(), 1)


class Symbols:
    def __init__(self, root: Path, game: GameMap) -> None:
        self.by_name: dict[str, Symbol] = {}
        self.names: dict[Place, str] = {}
        for module in MODULES:
            self._read(root / FOLDER / f"{module}.sym", module, game)
        for name, address in HELPERS.items():
            if name not in self.by_name and address in game.module("arm9").functions:
                self.by_name[name] = Symbol(name, "arm9", address, True)
                self.names.setdefault(("arm9", address), name)

    def functions(self) -> Iterator[Symbol]:
        return (symbol for symbol in self.by_name.values() if symbol.is_function)

    def data(self) -> Iterator[Symbol]:
        return (symbol for symbol in self.by_name.values() if not symbol.is_function)

    def _read(self, path: Path, module: str, game: GameMap) -> None:
        before = (-1, "")
        known = game.module(module)
        for line, row in rows_of(path):
            found = LINE.fullmatch(row)
            if found is None:
                raise Refused(path, line, "write <name> 0x<eight lowercase digits>")
            name, address = found["name"], int(found["address"], 16)
            if not known.extent.start <= address < known.extent.end:
                raise Refused(path, line, f"{found['address']} is outside {module}")
            if (address, name) <= before:
                raise Refused(path, line, f"{name} is not in the order of the addresses")
            if address == before[0] and not name.startswith(RUNTIME):
                raise Refused(path, line, f"{name} and {before[1]} share one address")
            if name in self.by_name:
                raise Refused(path, line, f"{name} is already in {self.by_name[name].module}.sym")
            symbol = Symbol(name, module, address, address in known.functions)
            self.by_name[name] = symbol
            self.names.setdefault(symbol.place, name)
            before = (address, name)
