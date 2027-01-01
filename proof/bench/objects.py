from __future__ import annotations

import functools
import random
import zlib
from collections.abc import Callable, Mapping, Sequence

from bench.layout import Layout
from bench.types import Kind

UNMEASURED, CROSSED, FOLLOWED = "unmeasured", "crossed", "followed"
POINTERS = (0x02300000, 0x02300100, 0x02310000, 0x02320004)


@functools.lru_cache(4096)
def _salt(devices: tuple[int, ...]) -> int:
    return zlib.crc32(repr(devices).encode())


def mixed(devices: tuple[int, ...], address: int) -> int:
    return (address ^ _salt(devices)) * 0x9E3779B1 >> 16


def given_by(kind: Kind, value: int) -> int:
    if kind.form == "integer" and not kind.low <= value <= kind.high:
        return kind.low + (value - kind.low) % (kind.high - kind.low + 1)
    if kind.form == "pointer":
        return POINTERS[0] + (value & 0xFF) * 0x100 if value & 0x300 else 0 if value & 1 else POINTERS[2]
    return value


def answered_by(layout: Layout, value: int, read: Callable[[int, int], int]) -> int:
    given = layout.given
    return given_by(layout.result, value) if given is None else given.answer(value, given.start(read))


def content_for(fills: Sequence[bytes], rank: int, word: int, size: int) -> bytes:
    block = fills[(rank + word) % len(fills)]
    if size <= len(block) and word < len(fills):
        return block[:size]
    whole = b"".join(fills)
    rng = random.Random(f"{rank} {word} {zlib.crc32(whole)}")
    words = [whole[at : at + 4] for at in range(0, len(whole), 4)]
    rest = b"".join(rng.choice(words) if rng.random() < 0.5 else rng.randbytes(4) for _ in range(size // 4 + 1))
    return (block[: len(block) if word < len(fills) else 0] + rest)[:size]


def end_of(kind: Kind, after: bytes, past: int, top: int, saved_slots: frozenset[int], writers: Mapping[int, int]) -> str | None:
    if kind.is_measured and after and after[0]:
        writer = writers.get(past)
        if writer is not None and writer == writers.get(past - 1):
            return CROSSED
    is_open = not any((at - top) & -4 in saved_slots for at in range(past, top))
    if not any(mark and (at < top or is_open) and (at - top) & -4 not in saved_slots for at, mark in enumerate(after, past)):
        return None
    return FOLLOWED if kind.is_measured else UNMEASURED
