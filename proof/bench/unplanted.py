from __future__ import annotations

import re
from collections.abc import Collection, Iterable

from bench.parsed import File
from bench.source import KEYWORDS

DEFINED = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)", re.MULTILINE)
READING = frozenset(("return", ".", "->", "[", "]", ";"))
ONLY_READS = "and its body only reads a place"


def _enumerated(file: File) -> set[str]:
    found: set[str] = set()
    for rank, token in enumerate(file.tokens):
        first = next((at for at in (rank + 1, rank + 2) if file.tokens[at : at + 1] and file.tokens[at].text == "{"), None)
        if token.text == "enum" and first is not None:
            inside = range(first + 1, file.closing(first))
            found |= {file.tokens[at].text for at in inside if file.tokens[at - 1].text in ("{", ",")}
    return found


def constants_in(files: Iterable[File]) -> set[str]:
    return set().union(*(_enumerated(file) | set(DEFINED.findall(file.text)) for file in files))


def overlooked_in(files: Collection[File], functions: Collection[str]) -> str | None:
    constants = constants_in(files)
    for file in files:
        for name in functions & file.bodies.keys():
            first, last = file.bodies[name]
            for rank in range(first, last):
                token = file.tokens[rank]
                is_begun = rank == first or file.tokens[rank - 1].text == ";"
                is_name = token.kind == "name" and token.text not in KEYWORDS and token.text not in constants
                if is_begun and token.text != "return" or not is_name and token.text not in READING:
                    return f"{token.text} in {file.path}:{file.text.count('\n', 0, token.start) + 1}"
    return None
