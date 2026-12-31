from __future__ import annotations

import functools
import gc
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace

from bench.bounds import Domain
from bench.case import Access, Call, Case, Cell, Outcome, Verdict
from bench.decode import CALLS, Code, strangers_in
from bench.difference import difference_of, difference_so_far
from bench.early import Early
from bench.errors import Refused
from bench.flags import flags_of, signed
from bench.follow import Follow
from bench.gamemap import OVERLAYS, Function
from bench.layout import REGISTERS, Layout, lay_out, rank_of, unknown
from bench.machine import ENDLESS, FRAME, LAST_PAGE, MOST_CALLS, MOST_INSTRUCTIONS, TOO_MANY_CALLS, Processor, Setting
from bench.ours import ON_STACK, Goal, Ours
from bench.program import LARGEST_PROGRAM, OURS, Placed, Unit
from bench.states import State
from bench.watch import Coverage, Watch, goals_of, saved_slots
from bench.workbench import Bench

UNALIGNED = "unaligned"
LOST = "the original loses a saved register or the stack"
ALIGNMENT = "stack slot"
UNSETTLED = "bounds that do not settle"
MOST_REPAIRS = 4
LONG_CASES, LONG_CASE = 4, 1024
MARK = 16
PATIENCE = 8


def _by_byte(late: dict[tuple[int, int], Counter[int]]) -> dict[int, Counter[int]]:
    found: dict[int, Counter[int]] = {}
    for (address, size), turns in late.items():
        for at in range(address, address + size):
            found[at] = found[at] + turns if at in found else turns
    return found


def _is_within(arguments: tuple, word: int, low: int, high: int) -> bool:
    value = arguments[word]
    return not isinstance(value, int) or low <= value <= high or low <= signed(value) <= high


def likely_words(function: Function) -> int:
    ranks = [-1]
    for argument, reason in function.flow.uncertain:
        if reason != ALIGNMENT:
            ranks.append(rank_of(argument))
    return max(function.flow.words, 1 + max(ranks))


class Subject:
    def __init__(
        self, bench: Bench, name: str, state: State, through: bool, unit: Unit | None = None, cuts: tuple[str, ...] = (),
        is_played: bool = True,
    ) -> None:
        self.bench, self.name, self.state, self.through, self.cuts = bench, name, state, through, cuts
        self.unit = unit or bench.program.unit(name)
        place = bench.symbols.by_name[name].place
        self.function = self._mapped(place)
        self.code = Code(self.function, bench.images.part(place[0], place[1], self.function.size))
        self.flags = flags_of(self.code)
        self.infeasible = frozenset(bench.bounds.infeasible.get(name, ()))
        self.undeclared: set[str] = set()
        self.places: dict[int, dict[int, int]] = {}
        self.false_domains: set[int] = set()
        self.is_unsettled = False
        self.most_calls = max(MOST_CALLS, 2 * sum(found.raw.id in CALLS for found in self.code.instructions.values()))
        self.long_cases_left, self.is_bottomless = LONG_CASES, False
        self.goals = goals_of(self.code, self.flags, self.infeasible)
        prototypes = self.unit.types.prototypes
        if name not in prototypes:
            raise self.unit.fail(f"{name} has no prototype")
        self.layout = bench.bounds.layout(name, prototypes[name])
        self.placed: Placed = bench.program.place(name, self.unit)
        self.mine = Ours(self.placed)
        self.lines = bench.bounds.ours.get(name, frozenset())
        self.excused = self.mine.excused((place, outcome) for mark, place, outcome in sorted(self.lines) if mark == self.mark)
        self.left_out = frozenset().union(*self.excused.values())
        self.wanted = self.mine.walk(self.left_out).goals
        self.sought = frozenset(goal for goal in self.wanted if goal[2] != ON_STACK)
        self.loose = self.mine.loose
        names = [each[2] for each in self.placed.labels]
        self.written = frozenset().union(*(each.values(names) for each in self.placed.units))
        self.modules = tuple(module for module in state.modules)
        self.domains = [each for each in bench.bounds.domains if each.function in ("*", name)]
        self.aimed = [each for each in self.domains if each.is_pointer]
        self.touched: set[str] = set()
        self.coverage, self.confirmed = Coverage(), Coverage()
        self.counted = self.coverage
        self.watch: Watch | None = None
        self.follow: Follow | None = None
        self.early: Early | None = None
        self.early_reads: dict[str, tuple[int, Case]] = {}
        self.pair: tuple[Processor, ...] = ()
        self.spent = 0
        if is_played:
            self.renew()

    @property
    def mark(self) -> str:
        return self.placed.digest[:MARK]

    def missing(self, coverage: Coverage) -> frozenset[Goal]:
        return self.sought - coverage.seen

    def strangers(self) -> set[int]:
        content = self.placed.content
        return set().union(*(strangers_in(content[low - OURS : high - OURS], low, is_thumb) for low, high, is_thumb in self.placed.code))

    def _mapped(self, place: tuple[str, int]) -> Function:
        function = self.bench.game.function(place)
        if function is None:
            raise Refused(self.name, 0, "not a function of the map")
        return function

    def renew(self) -> None:
        known = frozenset(address for module in self.modules for address in self.bench.game.module(module).functions)
        self.setting = setting = Setting(self.state, self.placed.content, known, self.layout_of, self.through)
        modules = (self.bench.game.module(module) for module in self.modules)
        setting.runnable = tuple(module.code for module in modules if module.functions)
        setting.has_buffers = bool(self.bench.bounds.buffers)
        setting.cuts = frozenset(self.bench.symbols.by_name[name].address for name in self.cuts)
        function, closest = self.function, self.watch.closest if self.watch is not None else {}
        nearest = self.follow.closest if self.follow is not None else {}
        division = self.bench.game.division()
        theirs = ((function.address, function.end), *(() if self.through else division))
        ours = () if self.through else (*self.placed.functions, *division)
        self.retire()
        self.pair = self.original, self.ours = Processor(setting, theirs), Processor(setting, ours)
        self.original.saved_slots = saved_slots(self.code)
        self.watch = Watch(self.original, self.code, self.flags)
        self.watch.coverage, self.watch.closest, self.watch.places = self.coverage, closest, self.places
        if self.function.flow.unusual and not self.through:
            self.early = Early(self.original, self.code, self.function.flow.unusual)
        if not self.through:
            self.follow = Follow(self.ours, self.mine, self.missing(self.counted), self.left_out - self.counted.seen)
            self.follow.closest = nearest

    @property
    def nulls(self) -> set[int]:
        return self.watch.nulls if self.follow is None else self.watch.nulls | self.follow.nulls

    def lighten(self) -> None:
        if self.follow is not None and self.follow.missing & self.counted.seen:
            self.renew()

    def keep(self) -> bool:
        now = self._now()
        is_new = not now <= self.coverage.seen
        self.coverage.seen |= now
        return self.watch.keep() or is_new

    def _now(self) -> set[tuple]:
        if self.follow is None:
            return set()
        read = [(address, size) for address, size in self.ours.reads if any(each.low < address + size and address < each.high for each in self.loose)]
        return self.follow.now | {("ours byte", at) for address, size in read for at in range(address, address + size)}

    def confirm(self) -> None:
        self.watch.confirm(self.confirmed)
        self.confirmed.seen |= self._now()

    @functools.cached_property
    def _layouts(self) -> dict[int, Layout]:
        return {}

    def layout_of(self, address: int) -> Layout:
        if address not in self._layouts:
            self._layouts[address] = self._layout_of(address)
        return self._layouts[address]

    def _layout_of(self, address: int) -> Layout:
        name = self.placed.targets.get(address)
        if name in self.unit.types.prototypes:
            return self.bench.bounds.layout(name, self.unit.types.prototypes[name])
        function = self.callee(address)
        return unknown(REGISTERS if function is None else likely_words(function))

    def callee(self, address: int) -> Function | None:
        order = sorted(self.modules, key=lambda module: (module != self.function.module, module in OVERLAYS))
        return next((found for module in order if (found := self.bench.game.function((module, address))) is not None), None)

    @functools.cached_property
    def _fixed(self) -> dict[int, tuple[Domain, ...]]:
        return {}

    def _aims(self) -> list[tuple[Domain, int]]:
        return [(domain, self.original.given(domain.base, 4)) for domain in self.aimed]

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

    def _repaired(self, case: Case) -> Case | None:
        given, aims = self.original.given, self._aims()
        held = [each for each in self.original.reads if any(self._holding(at, aims) for at in range(each[0], sum(each)))]
        cells = {*case.memory, *((address, given(address, size), size) for address, size in held)}
        wrong = {}
        for cell in sorted(cells):
            fixed = self.admitted(cell, aims)
            if fixed[1] != cell[1] & (1 << 8 * cell[2]) - 1:
                wrong[cell] = fixed
        if any(self._holding(event.address, aims) for event in self.original.events if isinstance(event, Access) and event.kind == "read"):
            self.is_unsettled = True
            return case
        if not wrong:
            return None
        chosen = {at for address, _, size in case.memory for at in range(address, address + size)}
        read = {address for address, _, _ in wrong if address not in chosen}
        if chosen.isdisjoint(domain.base for domain in self.aimed):
            starts = [(start, start + len(content)) for start, content in self.state.parts]
            self.false_domains |= {address for address in read if any(low <= address < high for low, high in starts)}
        self.is_unsettled = any(not self._is_cell(address) for address in read)
        kept = tuple(cell for cell in case.memory if cell not in wrong)
        return replace(case, memory=(*kept, *wrong.values()))

    def settled(self, case: Case) -> tuple[Case, Outcome]:
        original = self.play(case)
        for _ in range(MOST_REPAIRS if self.domains else 0):
            repaired = self._repaired(case)
            if repaired is None:
                return case, original
            if self.is_unsettled:
                break
            case, original = repaired, self.play(repaired)
        if self.domains:
            original.fault = original.fault or UNSETTLED
        return case, original

    def retire(self) -> None:
        self.watch = self.follow = self.early = None
        for processor in self.pair:
            self.spent += processor.work
            processor.close()
        self.original = self.ours = None
        self.pair = ()
        gc.collect()

    @property
    def work(self) -> int:
        return self.spent + sum(processor.work for processor in self.pair)

    def refresh(self) -> None:
        if self.original.is_worn or self.ours.is_worn:
            self.renew()

    def play(self, case: Case) -> Outcome:
        self.refresh()
        self.watch.begin(case)
        if self.early is not None:
            self.early.begin()
        self.original.blocks.clear()
        declared = FRAME if self.through else 4 * max(0, len(self.layout.words) - REGISTERS)
        return self.original.run(self.function.address, self.function.is_thumb, case, declared)

    def play_ours(self, case: Case) -> Outcome:
        if self.follow is not None:
            self.follow.begin(case)
        ours = self.ours.run(self.placed.start, self.placed.is_thumb, case)
        if ours.fault != ENDLESS or self.setting.most_instructions > MOST_INSTRUCTIONS:
            return ours
        self.setting.most_instructions = PATIENCE * MOST_INSTRUCTIONS
        try:
            return self.play_ours(case)
        finally:
            self.setting.most_instructions = MOST_INSTRUCTIONS

    def cells_of_ours(self, cells: list[tuple[int, int]]) -> list[tuple[int, int]]:
        known = set(cells)
        return [each for each in {**self.ours.reads, **self.ours.writes} if each not in known and self._is_cell(each[0])]

    def compare(self, case: Case) -> Verdict:
        self.setting.most_calls = LONG_CASE if case.is_long else self.most_calls
        case, original = self.settled(case)
        if original.fault == TOO_MANY_CALLS and self.long_cases_left and not case.is_long:
            self.long_cases_left -= 1
            self.setting.most_calls = LONG_CASE
            case, original = self.settled(replace(case, is_long=True))
            self.is_bottomless = self.is_bottomless or original.fault == TOO_MANY_CALLS
        self._note_early(case, original)
        cells = self.cells()
        is_long = original.fault == TOO_MANY_CALLS
        if original.fault and not is_long:
            return Verdict(case, original, None, None, original.fault, cells)
        if not original.is_saved and not is_long:
            return Verdict(case, original, None, None, LOST, cells)
        ours = self.play_ours(case)
        cells += self.cells_of_ours(cells)
        if original.is_wild and ours.fault == UNALIGNED:
            return Verdict(case, original, None, None, "pointer to nothing", cells)
        if is_long:
            difference = difference_so_far(original, ours)
            return Verdict(case, original, ours, difference, None if difference else TOO_MANY_CALLS, cells)
        return Verdict(case, original, ours, difference_of(original, ours, self.layout), None, cells)

    def _note_early(self, case: Case, original: Outcome) -> None:
        if self.early is None or original.fault == UNSETTLED:
            return
        for register, address in self.early.found.items():
            known = self.early_reads.get(register)
            if known is None or len(case.memory) < len(known[1].memory):
                self.early_reads[register] = address, case

    def broken_bounds(self, original: Outcome) -> set[str]:
        found = set()
        if original.is_escaped:
            found.add("an address of the stack goes to memory: what it aims at is not compared")
        if self.is_bottomless:
            found.add(f"cases make more than {LONG_CASE} calls and are not compared to the end: bound what they count")
        if self.false_domains:
            found.add(f"a line of domains.txt is false in the memory of the state at {min(self.false_domains):#010x}")
        limits = self.bench.bounds.results.get(self.name)
        if limits is not None and not original.fault and not any(limits[0] <= value <= limits[1] for value in (original.result, signed(original.result))):
            found.add(f"result {self.name} {limits[0]} {limits[1]} is false: the original gives another value")
        for event in original.events:
            if isinstance(event, Call):
                found |= {told for word, low, high, told in self._limits_of(event.callee) if not _is_within(event.arguments, word, low, high)}
        return found

    def _limits_of(self, callee: int) -> list[tuple[int, int, int, str]]:
        if callee not in self._called:
            self._called[callee] = self._named_limits(self.placed.targets.get(callee, ""))
        return self._called[callee]

    def _named_limits(self, name: str) -> list[tuple[int, int, int, str]]:
        unit, limits = self.bench.program.units.get(name), self.bench.bounds.parameters
        if unit is None or not limits:
            return []
        prototype = unit.types.prototypes[name]
        ranks = [rank for rank in lay_out(prototype).ranks if rank >= 0]
        shift = len(set(ranks)) - len(prototype.names)
        return [
            (word, *limits[named], f"parameter {named} {limits[named][0]} {limits[named][1]} is false: {name} receives another value")
            for word, rank in enumerate(ranks)
            if rank >= shift and (named := prototype.names[rank - shift]) in limits
        ]

    @functools.cached_property
    def _called(self) -> dict[int, list[tuple[int, int, int, str]]]:
        return {}

    def cells(self) -> list[tuple[int, int]]:
        found = [*self.original.reads, *(each for each in self.original.writes if each not in self.original.reads)]
        return [each for each in found if self._is_cell(each[0])]

    def _is_cell(self, address: int) -> bool:
        is_ours = OURS <= address < OURS + LARGEST_PROGRAM
        return address < LAST_PAGE and not is_ours and not self.is_code(address)

    def read_after_calls(self) -> Iterator[tuple[tuple[int, int], int, bool]]:
        theirs, ours = _by_byte(self.original.late), _by_byte(self.ours.late)
        nothing: Counter[int] = Counter()
        for address, size in {**self.original.late, **self.ours.late}:
            if not self._is_cell(address):
                continue
            pairs = [(theirs.get(at, nothing), ours.get(at, nothing)) for at in range(address, address + size)]
            last = max(max(turns, default=0) for pair in pairs for turns in pair)
            apart = max((turn for first, second in pairs if first != second for turn in first.keys() | second.keys() if first[turn] != second[turn]), default=0)
            for call in range(last):
                yield (address, size), call, call < apart

    @functools.cached_property
    def _code_cells(self) -> dict[int, bool]:
        return {}

    def is_code(self, address: int) -> bool:
        if address not in self._code_cells:
            modules = (self.bench.game.module(module) for module in self.modules)
            self._code_cells[address] = any(module.owner(address) is not None for module in modules)
        return self._code_cells[address]
