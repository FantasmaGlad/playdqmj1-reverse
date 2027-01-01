from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from bench.dwarf import (
    BYTE_SIZE,
    COUNT,
    DECLARATION,
    ENCODING,
    NAME,
    TYPE,
    UPPER_BOUND,
    Dwarf,
    Entry,
)

ARRAY, ENUMERATION, PARAMETER, POINTER, STRUCTURE = 0x01, 0x04, 0x05, 0x0F, 0x13
SUBROUTINE, TYPEDEF, UNION, SUBRANGE, BASE = 0x15, 0x16, 0x17, 0x21, 0x24
CONSTANT, VARIABLE, VOLATILE, RESTRICT, FUNCTION = 0x26, 0x34, 0x35, 0x37, 0x2E
UNSPECIFIED = 0x18
QUALIFIERS = frozenset((TYPEDEF, CONSTANT, VOLATILE, RESTRICT))
SIGNED_ENCODINGS, BOOLEAN = frozenset((5, 6)), 2
FLOATING = frozenset((3, 4))
WORD, WIDE = 4, 8


@dataclass(frozen=True)
class Kind:
    form: str
    size: int = 0
    low: int = 0
    high: int = 0
    is_constant: bool = False
    is_measured: bool = False

    def within(self, low: int, high: int) -> Kind:
        return replace(self, low=low, high=high)


VOID = Kind("void")
WORD_KIND = Kind("word", WORD, 0, (1 << 32) - 1)


@dataclass(frozen=True)
class Prototype:
    result: Kind
    parameters: tuple[Kind, ...]
    names: tuple[str, ...]
    is_variadic: bool = False


WIDE_KIND = Kind("wide", WIDE)
RUNTIME = {
    "__aeabi_idiv": Prototype(WORD_KIND, (WORD_KIND, WORD_KIND), ("", "")),
    "__aeabi_uidiv": Prototype(WORD_KIND, (WORD_KIND, WORD_KIND), ("", "")),
    "__aeabi_idivmod": Prototype(WIDE_KIND, (WORD_KIND, WORD_KIND), ("", "")),
    "__aeabi_uidivmod": Prototype(WIDE_KIND, (WORD_KIND, WORD_KIND), ("", "")),
    "__aeabi_lmul": Prototype(WIDE_KIND, (WIDE_KIND, WIDE_KIND), ("", "")),
    "__aeabi_llsl": Prototype(WIDE_KIND, (WIDE_KIND, WORD_KIND), ("", "")),
    "__aeabi_llsr": Prototype(WIDE_KIND, (WIDE_KIND, WORD_KIND), ("", "")),
    "__aeabi_lasr": Prototype(WIDE_KIND, (WIDE_KIND, WORD_KIND), ("", "")),
}
OPERATIONS = ("add", "sub", "rsub", "mul", "div")
COMPARISONS = ("cmpeq", "cmplt", "cmple", "cmpge", "cmpgt", "cmpun")
INTEGERS = {"i": WORD_KIND, "ui": WORD_KIND, "l": WIDE_KIND, "ul": WIDE_KIND}


def _floating(letter: str, kind: Kind) -> dict[str, Prototype]:
    found = {name: Prototype(kind, (kind, kind), ("", "")) for name in OPERATIONS}
    found |= {name: Prototype(WORD_KIND, (kind, kind), ("", "")) for name in COMPARISONS}
    named = {f"__aeabi_{letter}{name}": prototype for name, prototype in found.items()}
    for name, integer in INTEGERS.items():
        named[f"__aeabi_{letter}2{name}z"] = Prototype(integer, (kind,), ("",))
        named[f"__aeabi_{name}2{letter}"] = Prototype(kind, (integer,), ("",))
    return named


RUNTIME |= _floating("d", WIDE_KIND) | _floating("f", WORD_KIND)
RUNTIME |= {"__aeabi_d2f": Prototype(WORD_KIND, (WIDE_KIND,), ("",)), "__aeabi_f2d": Prototype(WIDE_KIND, (WORD_KIND,), ("",))}


@dataclass(frozen=True)
class Variable:
    size: int
    step: int


class Types:
    def __init__(self, dwarf: Dwarf) -> None:
        self.dwarf = dwarf
        self.prototypes: dict[str, Prototype] = {}
        for name, entry in dwarf.named(FUNCTION):
            if name not in self.prototypes or DECLARATION not in entry.values:
                self.prototypes[name] = self._prototype(name, entry)
        self.prototypes |= {name: RUNTIME[name] for name in self.prototypes if name in RUNTIME}
        self.variables = {name: self._variable(entry) for name, entry in dwarf.named(VARIABLE)}

    def _target(self, entry: Entry) -> Entry | None:
        return self.dwarf.entries.get(entry.values.get(TYPE, -1))

    def _bare(self, entry: Entry | None) -> tuple[Entry | None, bool]:
        is_constant = False
        while entry is not None and entry.tag in QUALIFIERS:
            is_constant = is_constant or entry.tag == CONSTANT
            entry = self._target(entry)
        return entry, is_constant

    def _prototype(self, name: str, entry: Entry) -> Prototype:
        is_variadic = any(child.tag == UNSPECIFIED for child in entry.children)
        found = [child for child in entry.children if child.tag == PARAMETER]
        kinds = tuple(self.kind(self._target(child)) for child in found)
        if is_variadic and (not kinds or kinds[-1].form != "pointer"):
            raise self.dwarf.fail(f"{name} takes a variable number of arguments, and the last one it names is no format")
        return Prototype(self.kind(self._target(entry)), kinds, tuple(child.values.get(NAME, "") for child in found), is_variadic)

    def _variable(self, entry: Entry) -> Variable:
        bare, _ = self._bare(self._target(entry))
        if bare is None:
            return Variable(0, 0)
        step = self.size(self._target(bare)) if bare.tag == ARRAY else 0
        return Variable(self.size(bare), step)

    def size(self, entry: Entry | None) -> int:
        bare, _ = self._bare(entry)
        if bare is None:
            return 0
        if bare.tag != ARRAY:
            return bare.values.get(BYTE_SIZE, 0)
        total = self.size(self._target(bare))
        for child in bare.children:
            if child.tag == SUBRANGE:
                total *= child.values.get(COUNT, child.values.get(UPPER_BOUND, -1) + 1)
        return total

    def kind(self, entry: Entry | None) -> Kind:
        bare, _ = self._bare(entry)
        if bare is None:
            return VOID
        if bare.tag == POINTER:
            aim, is_constant = self._bare(self._target(bare))
            is_code = aim is not None and aim.tag == SUBROUTINE
            return Kind("pointer", self.size(aim), is_constant=is_constant or is_code)
        if bare.tag in (STRUCTURE, UNION):
            return Kind("structure", self.size(bare))
        if bare.tag not in (BASE, ENUMERATION):
            raise self.dwarf.fail(f"a type of tag {bare.tag:#x} is not known here")
        return self._number(bare)

    def _number(self, bare: Entry) -> Kind:
        size, encoding = bare.values.get(BYTE_SIZE, 0), bare.values.get(ENCODING)
        if encoding is None and bare.tag == ENUMERATION:
            under = self._target(bare)
            encoding = under.values.get(ENCODING, 0) if under is not None else 0
        if encoding in FLOATING:
            raise self.dwarf.fail("a floating type is not known here")
        if size == WIDE:
            return Kind("wide", WIDE)
        if encoding == BOOLEAN:
            return Kind("integer", size, 0, 1)
        if encoding in SIGNED_ENCODINGS:
            return Kind("integer", size, -(1 << 8 * size - 1), (1 << 8 * size - 1) - 1)
        return Kind("integer", size, 0, (1 << 8 * size) - 1)


def shown(kind: Kind) -> list[Any]:
    return [kind.form, kind.size, kind.low, kind.high, kind.is_constant, kind.is_measured]
