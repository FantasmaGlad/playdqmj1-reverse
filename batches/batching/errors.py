from __future__ import annotations

from pathlib import Path


class Refused(Exception):
    def __init__(self, place: Path | str, line: int, cause: str) -> None:
        super().__init__(f"{place}:{line}: {cause}" if line else f"{place}: {cause}")


class Rejected(Refused):
    pass


class Misused(Exception):
    pass
