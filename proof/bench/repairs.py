from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from bench.bounds import Domain
from bench.case import Access, Case, Cell

if TYPE_CHECKING:
    from bench.subject import Subject


class Repairs:
    def __init__(self, subject: Subject) -> None:
        self.subject = subject
        self.domains = [each for each in subject.bench.bounds.domains if each.function in ("*", subject.name)]
        self.aimed = [each for each in self.domains if each.is_pointer]
        self.touched: set[str] = set()
        self.false_domains: set[int] = set()
        self.is_unsettled = False
        self._fixed: dict[int, tuple[Domain, ...]] = {}

    def _aims(self) -> list[tuple[Domain, int]]:
        return [(domain, self.subject.original.given(domain.base, 4)) for domain in self.aimed]

    def _holding(self, at: int, aims: list[tuple[Domain, int]]) -> list[Domain]:
        if at not in self._fixed:
            self._fixed[at] = tuple(each for each in self.domains if not each.is_pointer and each.holds(at, each.base))
        return [*self._fixed[at], *(domain for domain, base in aims if domain.holds(at, base))]

    def admitted(self, cell: Cell, aims: list[tuple[Domain, int]] | None = None) -> Cell:
        address, value, size = cell
        value &= (1 << 8 * size) - 1
        if not self.domains:
            return address, value, size
        aims = self._aims() if aims is None else aims
        for rank in range(size):
            for domain in self._holding(address + rank, aims):
                if domain.function == "*":
                    self.touched.add(domain.row)
                byte = domain.clip(value >> 8 * rank & 255)
                value = value & ~(255 << 8 * rank) | byte << 8 * rank
        return address, value, size

    def repaired(self, case: Case) -> Case | None:
        original, aims = self.subject.original, self._aims()
        held = [each for each in original.reads if any(self._holding(at, aims) for at in range(each[0], sum(each)))]
        cells = {*case.memory, *((address, original.given(address, size), size) for address, size in held)}
        wrong = {}
        for cell in sorted(cells):
            fixed = self.admitted(cell, aims)
            if fixed[1] != cell[1] & (1 << 8 * cell[2]) - 1:
                wrong[cell] = fixed
        if any(self._holding(event.address, aims) for event in original.events if isinstance(event, Access) and event.kind == "read"):
            self.is_unsettled = True
            return case
        if not wrong:
            return None
        chosen = {at for address, _, size in case.memory for at in range(address, address + size)}
        read = {address for address, _, _ in wrong if address not in chosen}
        if chosen.isdisjoint(domain.base for domain in self.aimed):
            starts = [(start, start + len(content)) for start, content in self.subject.state.parts]
            self.false_domains |= {address for address in read if any(low <= address < high for low, high in starts)}
        self.is_unsettled = any(not self.subject.is_cell(address) for address in read)
        kept = tuple(cell for cell in case.memory if cell not in wrong)
        return replace(case, memory=(*kept, *wrong.values()))
