from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from player.errors import Refused

SHA256 = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ADDRESS = re.compile(r"0x[0-9a-f]{8}")


def _once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError(f"key repeated: {next(name for name in names if names.count(name) > 1)}")
    return dict(pairs)


@dataclass(frozen=True)
class Node:
    value: object
    where: str

    def refuse(self, reason: str) -> Refused:
        return Refused(f"{self.where}: {reason}")

    def holding(self, required: set[str]) -> dict[str, Node]:
        if not isinstance(self.value, dict):
            raise self.refuse("expected an object")
        for name in sorted(required - self.value.keys()):
            raise self.refuse(f"{name} is missing")
        return {name: Node(value, f"{self.where}.{name}") for name, value in self.value.items()}

    def table(self, required: set[str], optional: set[str] = frozenset()) -> dict[str, Node]:
        fields = self.holding(required)
        for name in sorted(fields.keys() - required - optional):
            raise self.refuse(f"{name} is unknown")
        return fields

    def items(self, least: int, most: int) -> list[Node]:
        if not isinstance(self.value, list) or not least <= len(self.value) <= most:
            raise self.refuse(f"expected a list of {least} to {most} items")
        return [Node(value, f"{self.where}[{k}]") for k, value in enumerate(self.value)]

    def integer(self, least: int, most: int) -> int:
        if type(self.value) is not int or not least <= self.value <= most:
            raise self.refuse(f"expected an integer from {least} to {most}")
        return self.value

    def boolean(self) -> bool:
        if type(self.value) is not bool:
            raise self.refuse("expected true or false")
        return self.value

    def text(self, most: int = 400) -> str:
        if not isinstance(self.value, str) or not self.value.strip() or len(self.value) > most:
            raise self.refuse(f"expected a text of 1 to {most} characters")
        return self.value

    def matching(self, pattern: re.Pattern[str], what: str) -> str:
        if not isinstance(self.value, str) or not pattern.fullmatch(self.value):
            raise self.refuse(f"expected {what}")
        return self.value

    def sha256(self) -> str:
        return self.matching(SHA256, "a sha256 in lower case")

    def name(self) -> str:
        return self.matching(NAME, "a name in lower case, digits and hyphens")

    def address(self) -> int:
        return int(self.matching(ADDRESS, "an address, 0x and eight lower case digits"), 16)

    def one_of(self, names: tuple[str, ...]) -> str:
        if self.value not in names:
            raise self.refuse(f"expected one of {', '.join(names)}")
        return self.value


def distinct(node: Node, names: list[object]) -> None:
    if len(set(names)) != len(names):
        raise node.refuse("an entry is repeated")


def open_document(path: Path, largest: int, read: Callable[[Node], object]) -> object:
    try:
        with path.open("rb") as stream:
            raw = stream.read(largest + 1)
    except OSError as error:
        raise Refused(f"{path}: cannot be read: {error}") from error
    if len(raw) > largest:
        raise Refused(f"{path}: more than {largest} bytes")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_once)
    except json.JSONDecodeError as error:
        raise Refused(f"{path}:{error.lineno}: {error.msg}") from error
    except RecursionError as error:
        raise Refused(f"{path}: nested too deep") from error
    except ValueError as error:
        raise Refused(f"{path}: {error}") from error
    return read(Node(value, str(path)))
