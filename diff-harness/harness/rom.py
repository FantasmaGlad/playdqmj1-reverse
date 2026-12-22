from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from harness.errors import Unavailable

KNOWN_ROMS = {"9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7": "EUR"}


@dataclass(frozen=True)
class RomFile:
    path: Path
    region: str
    sha256: str


def identify(path: Path) -> RomFile:
    try:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise Unavailable(f"cannot read the rom: {error}") from error
    region = KNOWN_ROMS.get(digest)
    if region is None:
        raise Unavailable(f"{path}: unknown rom, sha256={digest}")
    return RomFile(path.resolve(), region, digest)
