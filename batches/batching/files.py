from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from batching.errors import Refused

LARGEST_LIST = 16 << 20
LARGEST_SOURCE = 4 << 20


def read_bytes(path: Path, most: int) -> bytes:
    try:
        with path.open("rb") as stream:
            content = stream.read(most + 1)
    except OSError as error:
        raise Refused(path, 0, f"cannot be read: {error.strerror}") from error
    if len(content) > most:
        raise Refused(path, 0, f"larger than {most} bytes")
    return content


def read_text(path: Path, most: int = LARGEST_SOURCE) -> str:
    content = read_bytes(path, most)
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refused(path, content[: error.start].count(b"\n") + 1, "not UTF-8") from error


def read_json(path: Path, most: int) -> Any:
    try:
        return json.loads(read_text(path, most))
    except json.JSONDecodeError as error:
        raise Refused(path, error.lineno, f"not JSON: {error.msg}") from error
    except RecursionError as error:
        raise Refused(path, 0, "not JSON: nested too deeply") from error


def rows_of(path: Path) -> Iterator[tuple[int, str]]:
    text = read_text(path, LARGEST_LIST)
    if text and not text.endswith("\n"):
        raise Refused(path, text.count("\n") + 1, "no line break at the end of the file")
    yield from enumerate(text.split("\n")[:-1], 1)


def write_whole(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{os.getpid()}.new")
    partial.write_text(content, encoding="utf-8")
    partial.replace(path)


def as_json(value: Any) -> str:
    return json.dumps(value, indent=2) + "\n"


def digest_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
