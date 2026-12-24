from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from batching.errors import Refused
from batching.files import digest_of, read_bytes, rows_of
from batching.gamemap import MODULES, GameMap, Place, shown
from batching.headers import Declaration, declarations_of
from batching.launch import output_of

ROM = Path("rom/eur")
BUILD = "build"
KEPT_HIDDEN = frozenset((".clang-format", ".gitignore"))
LEFT_AT_ROOT = frozenset((BUILD, "code", "proof", "site"))
MOST_FILES = 50_000
LARGEST_FILE = 32 << 20
STAMP = 1_000_000_000
SYMBOL = re.compile(r"(?P<name>[A-Za-z_]\w*) (?P<address>0x[0-9a-f]{8})")
RUNTIME = "__aeabi_"
DEFINED = re.compile(r"(?P<object>.+\.o):[0-9a-f]+ (?P<kind>[A-Za-z]) (?P<name>\S+)")


@dataclass(frozen=True)
class Written:
    name: str
    place: Place
    source: Path

    @property
    def subsystem(self) -> str:
        return self.source.parts[0]


class Tree:
    def __init__(self, root: Path, game: GameMap) -> None:
        if not (root / ROM).is_dir():
            raise Refused(root, 0, f"not a tree of the game, {ROM} is missing")
        self.root, self.game = root, game
        self.places: dict[str, Place] = {}
        self.names: dict[Place, str] = {}
        for module in MODULES:
            self._read(root / ROM / f"{module}.sym", module)

    @cached_property
    def declarations(self) -> dict[str, Declaration]:
        return declarations_of(self.root)

    def name(self, place: Place) -> str | None:
        return self.names.get(place)

    def is_function(self, place: Place) -> bool:
        return self.game.function(place) is not None

    def files(self) -> Iterator[Path]:
        count = 0
        for folder, names, files in os.walk(self.root):
            at_root = Path(folder) == self.root
            names[:] = sorted(
                name for name in names if name != "__pycache__" and name[0] != "." and not (at_root and name in LEFT_AT_ROOT)
            )
            for name in sorted(files):
                path = Path(folder, name)
                if path.is_symlink() or not path.is_file():
                    raise Refused(path, 0, "not a plain file")
                if name[0] != "." or name in KEPT_HIDDEN:
                    count += 1
                    yield path.relative_to(self.root)
            if count > MOST_FILES:
                raise Refused(self.root, 0, f"more than {MOST_FILES} files")

    def fingerprints(self) -> dict[str, str]:
        return {str(name): digest_of(read_bytes(self.root / name, LARGEST_FILE)) for name in self.files()}

    def copy(self, target: Path, without: frozenset[str] = frozenset()) -> None:
        folders = {target}
        for name in self.files():
            if str(name) in without:
                continue
            place = target / name
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.root / name, place)
            place.chmod((self.root / name).stat().st_mode & 0o777)
            os.utime(place, (STAMP, STAMP))
            folders |= {parent for parent in place.parents if parent.is_relative_to(target)}
        for folder in folders:
            os.utime(folder, (STAMP, STAMP))

    def written(self) -> dict[Place, Written]:
        output_of(["make", "--silent", "--no-print-directory", "all"], self.root)
        objects = sorted((self.root / BUILD).rglob("*.o"))
        sources = {path.relative_to(self.root).with_suffix(".o"): path for path in self.root.rglob("*.c")}
        objects = [path for path in objects if path.relative_to(self.root / BUILD) in sources]
        if not objects:
            return {}
        names = [str(path.relative_to(self.root)) for path in objects]
        found: dict[Place, Written] = {}
        modules: dict[str, str] = {}
        for row in output_of(["arm-none-eabi-nm", "-A", "-g", "--defined-only", *names], self.root).splitlines():
            self._add(row, found, modules)
        return found

    def _add(self, row: str, found: dict[Place, Written], modules: dict[str, str]) -> None:
        read = DEFINED.fullmatch(row)
        if read is None:
            raise Refused(self.root, 0, f"nm printed {row!r}")
        place = self.places.get(read["name"])
        if read["kind"] != "T" or place is None or not self.is_function(place):
            return
        source = Path(read["object"]).relative_to(BUILD).with_suffix(".c")
        if modules.setdefault(read["object"], place[0]) != place[0]:
            raise Refused(source, 0, f"holds functions of {modules[read['object']]} and of {place[0]}")
        if place in found:
            raise Refused(source, 0, f"{read['name']} is also written in {found[place].source}")
        found[place] = Written(read["name"], place, source)

    def _read(self, path: Path, module: str) -> None:
        before = (-1, "")
        for line, row in rows_of(path):
            read = SYMBOL.fullmatch(row)
            if read is None:
                raise Refused(path, line, "write <name> 0x<eight lowercase digits>")
            name, place = read["name"], (module, int(read["address"], 16))
            if (place[1], name) <= before:
                raise Refused(path, line, f"{name} is not in the order of the addresses")
            if name in self.places:
                raise Refused(path, line, f"{name} is already at {shown(self.places[name])}")
            if place in self.names and not name.startswith(RUNTIME):
                raise Refused(path, line, f"{shown(place)} is already named {self.names[place]}")
            self.places[name] = place
            self.names.setdefault(place, name)
            before = (place[1], name)
