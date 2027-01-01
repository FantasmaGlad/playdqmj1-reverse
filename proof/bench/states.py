from __future__ import annotations

import functools
import hashlib
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from bench.errors import Refused
from bench.files import read_bytes, read_json
from bench.gamemap import MODULES, OVERLAYS, GameMap

ROMS = {"9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7": "eur"}
MAIN, ITCM, DTCM = 0x02000000, 0x01FF8000, 0x027E0000
PARTS = {"main.bin": (MAIN, 0x400000), "itcm.bin": (ITCM, 0x8000), "dtcm.bin": (DTCM, 0x4000)}
MOST_STATES = 256
SECONDS = 280
PAGE = 0x1000
SAVES_ALL = 0xE8817FFF.to_bytes(4, "little")


@functools.cache
def lazy_page(page: int) -> bytes:
    return b"".join(hashlib.sha256(page.to_bytes(4, "little") + rank.to_bytes(4, "little")).digest() for rank in range(PAGE // 32))


class Images:
    def __init__(self, folder: Path, game: GameMap) -> None:
        self.folder, self.game = folder, game
        self._kept: dict[str, bytes] = {}

    def of(self, module: str) -> bytes:
        if module not in self._kept:
            path, extent = self.folder / f"{module}.bin", self.game.module(module).extent
            content = read_bytes(path, extent.size)
            if hashlib.sha256(content).hexdigest() != extent.sha256:
                raise Refused(path, 0, f"not the {module} that the map describes")
            self._kept[module] = content
        return self._kept[module]

    def part(self, module: str, address: int, size: int) -> bytes:
        start = address - self.game.module(module).extent.start
        return self.of(module)[start : start + size]


def extract(rom: Path, manifest: Path, folder: Path) -> Path:
    try:
        with rom.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise Refused(rom, 0, f"cannot be read: {error.strerror}") from error
    if digest not in ROMS:
        raise Refused(rom, 0, f"unknown rom, sha256={digest}")
    place = folder / "images"
    if all((place / f"{module}.bin").is_file() for module in MODULES):
        return place
    place.mkdir(parents=True, exist_ok=True)
    command = ["cargo", "run", "--quiet", "--release", "--locked", "--manifest-path", str(manifest)]
    command += ["--package", "dqmj1-map", "--", "images", str(rom.resolve()), str(place)]
    try:
        made = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused(rom, 0, f"dqmj1-map cannot be run: {error}") from error
    if made.returncode:
        raise Refused(rom, 0, f"dqmj1-map images fails: {made.stderr.strip()[-400:]}")
    return place


@dataclass(frozen=True)
class State:
    name: str
    modules: tuple[str, ...]
    parts: tuple[tuple[int, bytes], ...]
    is_overlaid: bool = False

    @functools.cached_property
    def digest(self) -> str:
        whole = hashlib.sha256()
        for address, content in self.parts:
            whole.update(f"{address:#010x} {len(content)}\n".encode() + content)
        return whole.hexdigest()

    @functools.cached_property
    def savers(self) -> frozenset[int]:
        found = set()
        for start, content in self.parts:
            at = content.find(SAVES_ALL)
            while at >= 0:
                found |= set() if at % len(SAVES_ALL) else {start + at}
                at = content.find(SAVES_ALL, at + 1)
        return frozenset(found)


def _described(folder: Path) -> tuple[str, ...]:
    path = folder / "state.json"
    given = read_json(path, 1 << 20)
    try:
        if given["schema"] != 1 or given["rom"] not in ROMS:
            raise Refused(path, 0, "a state of another form or of another rom")
        modules = tuple(given["modules"])
    except (KeyError, TypeError) as error:
        raise Refused(path, 0, f"not a state: {error!r}") from error
    if not set(modules) <= set(MODULES) or len(OVERLAYS & set(modules)) > 1:
        raise Refused(path, 0, "modules that cannot be loaded together")
    return modules


def _loaded(folder: Path, modules: tuple[str, ...]) -> State:
    parts = []
    for name, (address, size) in PARTS.items():
        content = read_bytes(folder / name, size)
        if len(content) != size:
            raise Refused(folder / name, 0, f"{size} bytes expected")
        parts.append((address, content))
    return State(folder.name, modules, tuple(parts))


def _overlaid(state: State, module: str, images: Images) -> State:
    start, image = images.game.module(module).extent.start - MAIN, images.of(module)
    memory = bytearray(state.parts[0][1])
    memory[start : start + len(image)] = image
    kept = tuple(name for name in state.modules if name not in OVERLAYS)
    return State(state.name, (*kept, module), ((MAIN, bytes(memory)), *state.parts[1:]), True)


def _names_in(root: Path) -> list[str]:
    if not root.is_dir():
        raise Refused(root, 0, "not a folder of states")
    return sorted(each.name for each in root.iterdir() if (each / "state.json").is_file())[:MOST_STATES]


def states_with(root: Path, module: str) -> Iterator[State]:
    for name in _names_in(root):
        modules = _described(root / name)
        if module in modules:
            yield _loaded(root / name, modules)


def state_for(root: Path, module: str, images: Images, wanted: str | None) -> State:
    names = _names_in(root)
    if wanted is not None:
        names = [name for name in names if name == wanted]
    described = {name: _described(root / name) for name in names}
    if not described:
        raise Refused(root, 0, "no state" if wanted is None else f"no state named {wanted}")
    loaded = [name for name, modules in described.items() if module in modules]
    if loaded:
        return _loaded(root / loaded[0], described[loaded[0]])
    if module not in OVERLAYS:
        raise Refused(root, 0, f"no state has loaded {module}")
    first = next(iter(described))
    return _overlaid(_loaded(root / first, described[first]), module, images)
