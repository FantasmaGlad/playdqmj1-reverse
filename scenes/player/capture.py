from __future__ import annotations

import json
import os
import shutil
import tempfile
from itertools import accumulate
from pathlib import Path

from player.cartridge import Cartridge
from player.document import NAME
from player.emulator import Emulator
from player.errors import Refused
from player.memory import REGIONS, Memory
from player.scene import Scene, Step
from player.session import EPILOGUE, snapshot, walk

SCHEMA = 1


def described(scene: Scene, cartridge: Cartridge, memory: Memory, after: int) -> str:
    modules = cartridge.loaded(memory)
    start = {"kind": scene.start.kind, "sha256": scene.start.sha256}
    origin = {"scene": scene.name, "start": start, "frames": after}
    state = {"schema": SCHEMA, "rom": cartridge.sha256, "modules": list(modules), "origin": origin}
    return json.dumps(state, indent=2) + "\n"


def _files(scene: Scene, cartridge: Cartridge, memory: Memory, after: int) -> dict[str, bytes]:
    files = {f"{name}.bin": memory[name] for name in REGIONS}
    return files | {"state.json": described(scene, cartridge, memory, after).encode()}


def _already(target: Path, files: dict[str, bytes]) -> bool:
    if not target.exists():
        return False
    held = {one.name: one for one in target.iterdir()} if target.is_dir() else {}
    same = held.keys() == files.keys()
    if not same or any(held[name].read_bytes() != data for name, data in files.items()):
        raise Refused(f"{target}: holds another state, remove it first")
    return True


def _store(target: Path, files: dict[str, bytes]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    try:
        for name, data in files.items():
            (draft / name).write_bytes(data)
        draft.chmod(0o755)
        os.rename(draft, target)
    except BaseException:
        shutil.rmtree(draft)
        raise


def _until(scene: Scene, after: int) -> list[Step]:
    ends = list(accumulate((step.frames for step in scene.steps), initial=0))
    if after not in ends:
        raise Refused(f"{scene.name}: no step ends after {after} frames")
    return list(scene.steps[:ends.index(after)])


def capture(
    scene: Scene, emulator: Emulator, cartridge: Cartridge, target: tuple[Path, str], after: int
) -> tuple[str, ...]:
    into, name = target
    if not NAME.fullmatch(name):
        raise Refused(f"{name}: a state has a name in lower case, digits and hyphens")
    steps = _until(scene, after)
    played = walk(scene, [emulator], [cartridge], (*steps, EPILOGUE))
    for _ in steps:
        while next(played):
            pass
    memory = snapshot(emulator)
    for _ in played:
        pass
    target, files = into / name, _files(scene, cartridge, memory, after)
    try:
        if not _already(target, files):
            _store(target, files)
    except OSError as error:
        raise Refused(f"{target}: cannot be written: {error}") from error
    return cartridge.loaded(memory)
