from __future__ import annotations

from pathlib import Path


class Refused(Exception):
    def __init__(self, path: Path | str, line: int, cause: str) -> None:
        super().__init__(f"{path}:{line}: {cause}" if line else f"{path}: {cause}")


class Misused(Exception):
    pass


class Unreadable(ValueError):
    pass
