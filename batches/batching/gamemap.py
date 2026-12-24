from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from batching.errors import Refused
from batching.files import digest_of, read_bytes, read_json

MODULES = ("arm9", "arm9-itcm", "overlay0", "overlay1", "overlay2")
LARGEST_MAP = 64 << 20
LARGEST_FUNCTION = 1 << 20
ADDRESS = re.compile(r"0x[0-9a-f]{8}")
GAME, UNKNOWN = "game", "unknown"

type Place = tuple[str, int]


@dataclass(frozen=True)
class Function:
    module: str
    address: int
    size: int
    is_thumb: bool
    signature: str
    calls: tuple[tuple[str | None, int], ...]
    data: tuple[tuple[str | None, int, bool], ...]
    origin: str
    identity: str
    summary: str

    @property
    def place(self) -> Place:
        return self.module, self.address

    @property
    def end(self) -> int:
        return self.address + self.size


@dataclass(frozen=True)
class Image:
    start: int
    size: int
    sha256: str


def shown(place: Place) -> str:
    return f"{place[0]} {place[1]:#010x}"


def address_of(text: Any) -> int:
    if not isinstance(text, str) or not ADDRESS.fullmatch(text):
        raise ValueError(f"{text!r} is not an address")
    return int(text, 16)


def _cells(row: dict[str, Any]) -> Iterator[tuple[str | None, int, bool]]:
    for kind, is_write in (("reads", False), ("writes", True)):
        for cell in row[kind]:
            yield cell["module"], address_of(cell["address"]), is_write


def _function(module: str, row: dict[str, Any], note: dict[str, Any]) -> Function:
    size = row["size"]
    if not isinstance(size, int) or not 0 < size <= LARGEST_FUNCTION:
        raise ValueError(f"{size!r} is not the size of a function")
    return Function(
        module,
        address_of(row["address"]),
        size,
        row["mode"] == "thumb",
        row["signature"],
        tuple((call["module"], address_of(call["address"])) for call in row["calls"]),
        tuple(_cells(row)),
        note.get("origin", {}).get("value", UNKNOWN),
        note.get("id", f"{module.replace('-', '_')}_{row['address'][2:]}"),
        note.get("summary", ""),
    )


class GameMap:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._functions: dict[str, dict[int, Function]] = {}
        self._rows: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}

    def functions(self, module: str) -> dict[int, Function]:
        if module not in self._functions:
            self._functions[module] = self._read(module)
        return self._functions[module]

    def function(self, place: Place) -> Function | None:
        return self.functions(place[0]).get(place[1]) if place[0] in MODULES else None

    def every(self) -> Iterator[Function]:
        for module in MODULES:
            yield from self.functions(module).values()

    def flow(self, place: Place) -> dict[str, Any]:
        return self._row("flow", place)

    def accesses(self, place: Place) -> list[dict[str, Any]]:
        return self._row("accesses", place)["accesses"]

    @cached_property
    def images(self) -> dict[str, Image]:
        found = {}
        for module in MODULES:
            path = self._path(module, "facts")
            try:
                image = self._json(path)["image"]
                found[module] = Image(address_of(image["address"]), int(image["size"]), str(image["sha256"]))
            except (KeyError, TypeError, ValueError) as error:
                raise Refused(path, 0, f"no image of the module: {error}") from error
        return found

    @cached_property
    def digests(self) -> dict[str, str]:
        return {
            f"{module}/{name}.json": digest_of(read_bytes(self._path(module, name), LARGEST_MAP))
            for module in MODULES
            for name in ("facts", "notes")
        }

    def _path(self, module: str, name: str) -> Path:
        return self.folder / module / f"{name}.json"

    @staticmethod
    def _json(path: Path) -> dict[str, Any]:
        value = read_json(path, LARGEST_MAP)
        if not isinstance(value, dict) or value.get("schema") != 1:
            raise Refused(path, 0, "not a file of the map in its first schema")
        return value

    def _read(self, module: str) -> dict[int, Function]:
        path, found = self._path(module, "facts"), {}
        last = 0
        try:
            notes = {row["address"]: row for row in self._json(self._path(module, "notes"))["entries"]}
            for row in self._json(path)["functions"]:
                function = _function(module, row, notes.get(row["address"], {}))
                if function.address < last:
                    raise Refused(path, 0, f"{row['address']} overlaps the function before it")
                found[function.address], last = function, function.end
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise Refused(path, 0, f"not the functions of a module: {error!r}") from error
        return found

    def _row(self, name: str, place: Place) -> dict[str, Any]:
        module, path = place[0], self._path(place[0], name)
        if (name, module) not in self._rows:
            try:
                self._rows[name, module] = {address_of(row["address"]): row for row in self._json(path)["functions"]}
            except (KeyError, TypeError, ValueError) as error:
                raise Refused(path, 0, f"not the {name} of a module: {error!r}") from error
        if place[1] not in self._rows[name, module]:
            raise Refused(path, 0, f"{place[1]:#010x} is missing, write the map again")
        return self._rows[name, module][place[1]]
