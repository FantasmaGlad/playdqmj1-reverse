from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from bench.bounds import Domain
from bench.case import Access, Case, Cell

if TYPE_CHECKING:
    from bench.subject import Subject

type Aims = list[tuple[Domain, int]]


class Repairs:
    def __init__(self, subject: Subject) -> None:
        self.subject = subject
        self.domains = [each for each in subject.bench.bounds.domains if each.function in ("*", subject.name)]
        self.aimed = [each for each in self.domains if each.is_pointer]
        self.touched: set[str] = set()
        self.false_domains: set[int] = set()
        self.is_unsettled = False
        self._fixed: dict[int, tuple[tuple[Domain, int], ...]] = {}

    def _aims(self) -> Aims:
        return [(domain, self.subject.original.given(domain.base, 4)) for domain in self.aimed]

    def _holding(self, at: int, aims: Aims) -> Aims:
        if at not in self._fixed:
            self._fixed[at] = tuple((each, each.base) for each in self.domains if not each.is_pointer and each.holds(at, each.base))
        return [*self._fixed[at], *((domain, base) for domain, base in aims if domain.holds(at, base))]

    def _field_around(self, address: int, size: int, aims: Aims) -> tuple[int, int]:
        whole = [(domain.start(address, base), domain.length) for domain, base in self._holding(address, aims) if domain.is_whole and domain.length > size]
        return max(whole, key=lambda field: field[1], default=(address, size))

    def admitted(self, cell: Cell, aims: Aims | None = None) -> Cell:
        address, value, size = cell
        value &= (1 << 8 * size) - 1
        if not self.domains:
            return address, value, size
        aims = self._aims() if aims is None else aims
        start, length = self._field_around(address, size, aims)
        if length > size:
            shift, held = 8 * (address - start), self.subject.original.given(start, length)
            address, value, size = start, held & ~((1 << 8 * size) - 1 << shift) | value << shift, length
        for rank in range(size):
            for domain, base in self._holding(address + rank, aims):
                if domain.function == "*":
                    self.touched.add(domain.row)
                value = domain.fitted((address, value, size), rank, base)
        return address, value, size

    def _wrong(self, cells: set[Cell], aims: Aims) -> dict[Cell, Cell]:
        wrong = {}
        for address, value, size in sorted(cells):
            start, length = self._field_around(address, size, aims)
            cell = (address, value, size) if length <= size else (start, self.subject.original.given(start, length), length)
            fixed = self.admitted(cell, aims)
            if fixed[1] != cell[1] & (1 << 8 * cell[2]) - 1:
                wrong[cell] = fixed
        return wrong

    def repaired(self, case: Case) -> Case | None:
        original, aims = self.subject.original, self._aims()
        held = [each for each in original.reads if any(self._holding(at, aims) for at in range(each[0], sum(each)))]
        cells = {*case.memory, *((address, original.given(address, size), size) for address, size in held)}
        wrong = self._wrong(cells, aims)
        if any(self._holding(event.address, aims) for event in original.events if isinstance(event, Access) and event.kind == "read"):
            self.is_unsettled = True
            return case
        if not wrong:
            return None
        chosen = {at for address, _, size in case.memory for at in range(address, address + size)}
        read = {address for address, _, size in wrong if chosen.isdisjoint(range(address, address + size))}
        if chosen.isdisjoint(domain.base for domain in self.aimed):
            starts = [(start, start + len(content)) for start, content in self.subject.state.parts]
            self.false_domains |= {address for address in read if any(low <= address < high for low, high in starts)}
        self.is_unsettled = any(not self.subject.is_cell(address) for address in read)
        kept = tuple(cell for cell in case.memory if cell not in wrong)
        return replace(case, memory=(*kept, *wrong.values()))
