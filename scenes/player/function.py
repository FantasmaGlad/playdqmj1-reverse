from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Function:
    module: str
    address: int
    name: str
    placed: int
    entry: int
    counter: int | None
    written: bool

    @property
    def keeps_its_entry(self) -> bool:
        return self.entry & ~1 == self.address
