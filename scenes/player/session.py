from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from player.built import Built
from player.cartridge import Cartridge, digest
from player.emulator import Emulator, key_mask
from player.errors import Refused
from player.exclusion import Exclusion
from player.instant import POINT, REST, load_instants
from player.memory import DTCM, MAIN, REGIONS, Memory, region_at, word
from player.scene import Named, Scene, Step

MOST_START_FILES = 256
LARGEST_START = 64 << 20
SAVE, STATE = "save", "state"
SAVE_SIZES = (512, 8 << 20)
WINDOW = 8
EPILOGUE = Step((), None, WINDOW, False)


@dataclass(frozen=True)
class Checkpoint:
    index: int
    frame: int
    modules: tuple[str, ...]
    picture: bytes
    memory: Memory
    kind: str
    waited: int | None
    stack: int
    interrupts: int
    rested: bool = True

    def live_stack(self, one: Exclusion) -> int:
        if one.parameter is None:
            return self.interrupts
        region = region_at(one.parameter, 4)
        kept = word(self.memory[region.name], one.parameter - region.base)
        running = one.span.address <= self.stack < one.span.address + one.span.size
        return min(kept, self.stack) if running else kept


def find_start(scene: Scene, directories: Sequence[Path]) -> Path | None:
    wanted = scene.start.sha256
    if wanted is None:
        return None
    seen = 0
    for directory in directories:
        try:
            files = sorted(one for one in directory.iterdir() if one.is_file())
        except OSError as error:
            raise Refused(f"{directory}: cannot be listed: {error}") from error
        for path in files:
            if path.stat().st_size > LARGEST_START:
                continue
            seen += 1
            if seen > MOST_START_FILES:
                raise Refused(f"more than {MOST_START_FILES} files to look for a start in")
            if digest(path) == wanted:
                return path.resolve()
    raise Refused(f"{scene.name}: no file of the start directories has the sha256 {wanted}")


def snapshot(emulator: Emulator, held: str = "") -> Memory:
    memory = {name: emulator.read(held + name, 0, region.size) for name, region in REGIONS.items()}
    length = emulator.save_length()
    if not SAVE_SIZES[0] <= length <= SAVE_SIZES[1]:
        raise Refused(f"{emulator.name}: a save of {length} bytes")
    return memory | {SAVE: emulator.read(held + SAVE, 0, length)}


def _graft_rom(emulator: Emulator, original: Cartridge, built: Built) -> None:
    for one in built.writes:
        overlay = original.overlays.get(one.span.module)
        if overlay:
            emulator.patch(overlay.offset + one.span.address - overlay.address, one.data)


def _graft_memory(emulator: Emulator, original: Cartridge, built: Built) -> None:
    before = {MAIN.name: emulator.read(MAIN.name, 0, MAIN.size)}
    loaded = original.loaded(before)
    for module in built.laid_anew():
        if module in loaded:
            reason = "keeps pointers to the places its code had, start before it is loaded"
            raise Refused(f"{module} is laid out anew and the state, taken inside it, {reason}")
    for one in built.writes:
        if one.span.module in loaded:
            emulator.write(one.span.region.name, one.span.start, one.data)


def prepare(
    emulator: Emulator, original: Cartridge, scene: Scene, start: Path | None,
    built: Built | None = None,
) -> None:
    graft = built is not None and scene.start.kind == STATE
    whole = built is not None and not graft
    emulator.give_file("open", built.cartridge.path if whole else original.path)
    if graft:
        _graft_rom(emulator, original, built)
    if scene.start.kind == SAVE:
        emulator.give_file("save", start)
    emulator.ask("boot")
    if scene.start.kind == STATE:
        emulator.give_file("load-state", start)
    if graft:
        _graft_memory(emulator, original, built)
    emulator.start_counting()


def counters(built: Built) -> list[int]:
    return [one.counter for one in built.functions if one.counter is not None]


def read_word(emulator: Emulator, address: int) -> int:
    region = region_at(address, 4)
    return word(emulator.read(region.name, address - region.base, 4), 0)


def _advance(emulators: Sequence[Emulator], frames: int) -> None:
    for emulator in emulators:
        emulator.send_step(frames)
    for emulator in emulators:
        emulator.receive_step(frames)


def _hold_keys(emulators: Sequence[Emulator], step: Step) -> None:
    for emulator in emulators:
        emulator.ask(f"keys {key_mask(step.press):x}")
        emulator.ask(f"touch {step.touch[0]} {step.touch[1]}" if step.touch else "release")


class Watch:
    def __init__(self, scene: Scene, emulators: Sequence[Emulator], index: int, order: str) -> None:
        self.scene, self.emulators, self.index = scene, emulators, index
        self.frame, self.left = emulators[0].frame, WINDOW
        self.pictures = [emulator.picture() for emulator in emulators]
        self.held = [emulator.held(self.frame, order) for emulator in emulators]

    def over(self) -> bool:
        return not self.left or all(REST in held for held in self.held)

    def look(self) -> None:
        self.left -= 1
        self.held = [emulator.held(self.frame) for emulator in self.emulators]

    def _checkpoint(self, which: int, kind: str, cartridge: Cartridge) -> Checkpoint:
        held, picture = self.held[which].get(kind), self.pictures[which]
        if held is None:
            return Checkpoint(self.index, self.frame, (), picture, {}, kind, None, 0, 0)
        memory = snapshot(self.emulators[which], f"{kind}-")
        return Checkpoint(
            self.index, self.frame, cartridge.loaded(memory), picture, memory, kind,
            held.frame - self.frame, held.stack, held.interrupts, REST in self.held[which],
        )

    def close(self, cartridges: Sequence[Cartridge]) -> tuple[Checkpoint, ...]:
        kind = next((kind for kind in (REST, POINT) if kind in self.held[0]), None)
        where = f"checkpoint {self.index}, frame {self.frame}"
        if kind is None:
            seen = WINDOW - self.left
            reason = f"the game never rests within {seen} pictures after {where}"
            raise Refused(f"{self.scene.name}: {reason}, record it elsewhere")
        found = tuple(self._checkpoint(k, kind, one) for k, one in enumerate(cartridges))
        expected = self.scene.expected
        if expected and fingerprint(self.scene, found[0]) != expected[self.index]:
            told = f"the original does not show what is expected at {where}"
            raise Refused(f"{self.scene.name}: {told}")
        return found


def walk(
    scene: Scene, emulators: Sequence[Emulator], cartridges: Sequence[Cartridge],
    steps: Sequence[Step],
) -> Iterator[tuple[Checkpoint, ...]]:
    order, watch, index = load_instants().order(), None, 0
    for step in steps:
        _hold_keys(emulators, step)
        left = step.frames
        while watch and left and not watch.over():
            _advance(emulators, 1)
            left -= 1
            watch.look()
        if watch and (watch.over() or step.record):
            yield watch.close(cartridges)
            watch = None
        if left:
            _advance(emulators, left)
        if step.record:
            watch, index = Watch(scene, emulators, index, order), index + 1
        yield ()
    if watch and watch.over():
        yield watch.close(cartridges)


def live_objects(scene: Scene, modules: Collection[str]) -> list[Named]:
    return [one for one in scene.objects if one.span.module == DTCM or one.span.module in modules]


def fingerprint(scene: Scene, one: Checkpoint) -> str:
    shown = hashlib.sha256(one.picture)
    for each in live_objects(scene, one.modules):
        shown.update(each.name.encode() + b"\0" + each.span.cut(one.memory))
    return shown.hexdigest()
