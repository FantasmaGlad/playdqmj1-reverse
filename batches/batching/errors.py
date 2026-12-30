from __future__ import annotations

from pathlib import Path


class Refused(Exception):
    def __init__(self, place: Path | str, line: int, cause: str) -> None:
        super().__init__(f"{place}:{line}: {cause}" if line else f"{place}: {cause}")


class Rejected(Refused):
    pass


class Late(Refused):
    def __init__(self, place: Path | str, cause: str = "the time is over") -> None:
        super().__init__(place, 0, f"{cause}, give the same command again to go on")


class Misused(Exception):
    pass
