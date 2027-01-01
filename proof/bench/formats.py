from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from bench.errors import Unreadable
from bench.layout import REGISTERS, Layout
from bench.setting import GARBAGE
from bench.types import WORD, WORD_KIND, Kind

if TYPE_CHECKING:
    from bench.machine import Processor

CONVERSION = re.compile(rb"%(?:(?P<sign>%)|[-+ #0]*(?P<width>\*|\d*)(?P<point>\.(?P<most>\*|\d*))?(?P<length>hh|h|ll|l|L|j|z|t)?(?P<kind>.))", re.DOTALL)
TEXT = Kind("text")
WIDEST = 509
MOST_FORMAT, STEP, MOST_TEXT = 1024, 64, 64
WIDE_LENGTHS = frozenset((b"ll", b"j"))
SHORT = frozenset((None, b"l"))
FLOATING = frozenset((None, b"l", b"L"))
WHOLE = frozenset((None, b"hh", b"h", b"l", b"ll", b"j", b"z", b"t"))
ADMITTED = {
    **dict.fromkeys(b"diouxX", WHOLE), **dict.fromkeys(b"aAeEgG", FLOATING), **dict.fromkeys(b"fF", FLOATING | {b"hh"}),
    ord("p"): WHOLE | {b"L"}, ord("c"): SHORT, ord("s"): SHORT,
}
NEVER_ENDS, IN_THE_FRAME = f"a format of more than {MOST_FORMAT} bytes", "a format that the function builds on its stack"
PAST_THE_REGISTERS = "a format of the memory that asks for words of the stack"


@dataclass(frozen=True)
class Asked:
    address: int
    words: tuple[Kind, ...] = ()
    is_constant: bool = True
    refusal: str | None = None


def _asked_by_one(found: re.Match[bytes]) -> Iterator[Kind]:
    kind, length = found["kind"][0], found["length"]
    if length not in ADMITTED.get(kind, ()) or kind == ord("c") and found["point"] and not length:
        raise Unreadable(f"a format with the conversion {found[0].decode('latin-1')!r}")
    if found["width"].isdigit() and int(found["width"]) > WIDEST:
        raise Unreadable(f"a format with a width above {WIDEST}")
    yield from (WORD_KIND for given in (found["width"], found["most"]) if given == b"*")
    if kind == ord("s") and not length:
        yield TEXT
    elif kind in b"aAeEfFgG" or kind in b"diouxX" and length in WIDE_LENGTHS:
        yield from (WORD_KIND, WORD_KIND)
    else:
        yield WORD_KIND


def words_of(text: bytes) -> tuple[Kind, ...]:
    words: list[Kind] = []
    at = text.find(b"%")
    while at >= 0:
        found = CONVERSION.match(text, at)
        if found is None:
            raise Unreadable("a format that ends inside a conversion")
        words += () if found["sign"] else _asked_by_one(found)
        at = text.find(b"%", found.end())
    return tuple(words)


def _text_at(processor: Processor, address: int) -> bytes:
    text = b""
    while b"\0" not in text:
        if len(text) >= MOST_FORMAT:
            raise Unreadable(NEVER_ENDS)
        text += processor.read(address + len(text), STEP)
    return text[: text.index(b"\0")]


def asked_at(processor: Processor, layout: Layout) -> Asked:
    if not layout.is_variadic:
        return Asked(0)
    address = processor.word_at(len(layout.words) - 1)
    if processor.owns(address):
        return Asked(address, refusal=IN_THE_FRAME)
    try:
        text = _text_at(processor, address)
        words = words_of(text)
    except Unreadable as error:
        return Asked(address, refusal=str(error))
    is_constant = processor.setting.is_constant(address, len(text) + 1)
    if not is_constant and words and len(layout.words) + len(words) > REGISTERS:
        return Asked(address, is_constant=False, refusal=PAST_THE_REGISTERS)
    return Asked(address, words, is_constant)


def _is_unset(processor: Processor, word: int, value: int) -> bool:
    if word >= REGISTERS:
        return not all(processor.marks(processor.slot(word), WORD))
    if processor.sites:
        return value == GARBAGE[word - 1]
    return processor.named is not None and word >= processor.named and value == processor.case.registers[word] & 0xFFFFFFFF


def _shown_text(processor: Processor, address: int) -> tuple[int | None, ...]:
    marks = processor.marks(address, MOST_TEXT)
    content = processor.read(address, len(marks))
    end = next((rank for rank, byte in enumerate(content) if not byte or not marks[rank]), len(marks) - 1)
    return tuple(byte if mark else None for byte, mark in zip(content[: end + 1], marks, strict=False))


def add_asked(processor: Processor, asked: Asked, arguments: list, first: int, site: int) -> bool:
    processor.fault = processor.fault or asked.refusal
    if not asked.is_constant:
        processor.loose[site] = asked.address, len(asked.words)
    for word, kind in enumerate(asked.words, first):
        value = processor.word_at(word)
        if not asked.is_constant and word in processor.unpassed and processor.fault is None:
            processor.halt_unset(processor.unpassed[word])
            return False
        if processor.named is not None and processor.fault is None and _is_unset(processor, word, value):
            processor.halt_undefined()
            return False
        if processor.owns(value):
            arguments.append(("stack", _shown_text(processor, value) if kind == TEXT else (), None))
        else:
            arguments.append(value)
    return True


def planted_at(address: int, words: int) -> tuple[tuple[int, int, int], ...]:
    return tuple((at, byte, 1) for at, byte in enumerate(b"%d" * words + b"\0", address))
