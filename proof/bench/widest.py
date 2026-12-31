from __future__ import annotations

from collections.abc import Collection, Iterator
from pathlib import Path

from bench.parsed import File
from bench.source import Edit
from bench.widths import QUALIFIERS, SPELLED, WRITTEN, Typed, types_in

GROUPS = frozenset(("struct", "union"))
QUIET = ("-w", "-D_Static_assert(...)=", "-Dstatic_assert(...)=")
UNPAIRED = ("-fpermissive", "-Wno-incompatible-pointer-types")
FREELY = (*QUIET, *UNPAIRED, "-fno-short-enums", "-fno-tree-switch-conversion")

type Span = tuple[int, int]


def edited(text: str, edits: Collection[Edit]) -> str:
    last = len(text)
    for start, end, given in sorted(set(edits), reverse=True):
        if end <= last:
            text, last = text[:start] + given + text[end:], start
    return text


def bits_of_fields(file: File) -> Iterator[Span]:
    for rank, token in enumerate(file.tokens[:-2]):
        first = rank + 1 + (file.tokens[rank + 1].kind == "name")
        if token.text not in GROUPS or file.tokens[first].text != "{":
            continue
        for at in range(first, file.closing(first) - 1):
            if file.tokens[at].text == ":" and file.tokens[at + 1].kind == "number":
                yield at, at + 2


class Widest:
    def __init__(self, files: list[File], bodies: dict[str, list[Span]], masks: dict[str, list[Edit]]) -> None:
        self.files, self.bodies, self.masks = files, bodies, masks

    def texts(self, keeps_what_is_aimed_at: bool) -> dict[Path, str]:
        found = {}
        for file in self.files:
            edits = [*self.masks.get(file.path, ()), *(file.edit(*span, "") for span in bits_of_fields(file)), *self._types(file, keeps_what_is_aimed_at)]
            if edits:
                found[Path(file.path)] = edited(file.text, edits)
        return found

    def _types(self, file: File, keeps_what_is_aimed_at: bool) -> Iterator[Edit]:
        for rank, token in enumerate(file.tokens):
            if token.text == "_Bool":
                yield file.edit(rank, rank + 1, "int")
        for found in types_in(file.tokens, 0, len(file.tokens)):
            is_aimed_at = keeps_what_is_aimed_at and self._is_aimed_at(file, found)
            if not found.width.is_narrow or file.tokens[found.first].text == "enum":
                continue
            if is_aimed_at:
                yield file.edit(found.first, found.last, WRITTEN[found.width.bits, found.width.is_signed])
            elif file.tokens[found.first].text in SPELLED and [each.text for each in file.tokens[found.first : found.last]] != ["char"]:
                yield file.edit(found.first, found.last, found.width.widened().text)

    def _is_aimed_at(self, file: File, found: Typed) -> bool:
        after = next(each.text for each in file.tokens[found.last :] if each.text not in QUALIFIERS)
        return after == "*" and any(first <= found.first < last for first, last in self.bodies.get(file.path, ()))

    @property
    def aims(self) -> bool:
        return any(found.width.is_narrow and self._is_aimed_at(file, found) for file in self.files for found in types_in(file.tokens, 0, len(file.tokens)))
