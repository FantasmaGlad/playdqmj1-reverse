from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from bench.errors import Refused


def read_bytes(path: Path, most: int) -> bytes:
    try:
        with path.open("rb") as stream:
            content = stream.read(most + 1)
    except OSError as error:
        raise Refused(path, 0, f"cannot be read: {error.strerror}") from error
    if len(content) > most:
        raise Refused(path, 0, f"larger than {most} bytes")
    return content


def read_text(path: Path, most: int) -> str:
    try:
        return read_bytes(path, most).decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refused(path, 0, f"not UTF-8 at byte {error.start}") from error


def read_json(path: Path, most: int) -> Any:
    try:
        return json.loads(read_text(path, most))
    except json.JSONDecodeError as error:
        raise Refused(path, error.lineno, f"not JSON: {error.msg}") from error


def write_whole(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{os.getpid()}.new")
    partial.write_bytes(content)
    partial.replace(path)


def as_json(value: Any) -> bytes:
    return (json.dumps(value, indent=2) + "\n").encode()
