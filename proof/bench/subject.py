from __future__ import annotations

import functools
import gc
from collections.abc import Iterator

from bench.above import ABOVE
from bench.bounds import most_in
from bench.case import ENDLESS, Case, Outcome, Verdict
from bench.comparison import PATIENCE, UNSETTLED, Comparison
from bench.decode import CALLS, Code, strangers_in
from bench.errors import Refused
from bench.flags import flags_of
from bench.final import TURNED, Final
from bench.flowing import Known
from bench.follow import Follow
from bench.gamemap import OVERLAYS, Function
from bench.given import tables_in
from bench.layout import REGISTERS, Layout, unknown
from bench.height import Climb, is_lent, owed_in
from bench.late import read_after_calls
from bench.levels import above_the_original, by_feeder, fine_of, turns_of
from bench.loops import Lasts, graph_of
from bench.machine import FRAME, ROOM, Processor
from bench.memory import LAST_PAGE
from bench.moved import Moved
from bench.ours import BYTES, ON_STACK, Goal, Ours
from bench.partly import Glimpses
from bench.pointed import Pointed, likely_words
from bench.program import LARGEST_PROGRAM, OURS, Placed, Unit
from bench.repairs import Repairs
from bench.rows import Rows, Tables, left_in
from bench.setting import MOST_CALLS, MOST_INSTRUCTIONS, Setting
from bench.spans import ANY, Span, span_within
from bench.states import State
from bench.unset import Unset, Watched
from bench.values import Values
from bench.watch import Closest, Coverage, Gauge, Seen, Watch, goals_of, saved_slots
from bench.workbench import Bench

MOST_REPAIRS = 4
LONG_CASES = 4
MARK = 16
ENDLESS_CASES, ALIKE, FEW_INSTRUCTIONS, EVERY = 8, 3, 2_000, 1_000

type Reached = tuple[set[tuple], set[tuple[int, int]], tuple[set[tuple], ...]]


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
        self.pointed = Pointed(bench.game, bench.images, self.code)
        self.flags = flags_of(self.code)
        self.wides = Values(self.code.instructions, self.code.words(), frozenset(), 0, (), self.code.starts()).wides
        self.infeasible = frozenset(bench.bounds.infeasible.get(name, ()))
        self.modules, self.undeclared = tuple(state.modules), set[str]()
        self.places: dict[int, dict[int, int]] = {}
        self.most_calls = max(MOST_CALLS, 2 * sum(found.raw.id in CALLS for found in self.code.instructions.values()))
        self.allowed, self.long_cases_left, self.is_bottomless = self.most_calls, LONG_CASES, False
        prototypes = self.unit.types.prototypes
        if name not in prototypes:
            raise self.unit.fail(f"{name} has no prototype")
        self.layout = bench.bounds.layout(name, prototypes[name])
        self.placed: Placed = bench.program.place(name, self.unit)
        self.given = () if through else tuple(tables_in(state, (self.layout_of(address).given for address in sorted(self.placed.targets))))
        known = Known(tuple(span_within(kind) for kind in self.layout.words[:REGISTERS]), self.result_of, self.limit_of)
        turns = turns_of(self.code)
        self.fine = fine_of(self.code, self.flags, self.infeasible, turns)
        self.above = above_the_original(self.code, self.flags, turns, known)
        self.goals = goals_of(self.code, self.flags, self.infeasible, self.fine, self.above)
        self.mine = Ours(self.placed, known)
        graph = graph_of(self.code.instructions)
        feeds = by_feeder(self.flags.feeds)
        self.lasts = Lasts(self.code.instructions, graph, sorted(self.code.starts()), feeds)
        self.tables = Tables(self.code.instructions, graph, self.flags.feeds.keys())
        self.drawn: set[int] = set()
        self.pending: dict[Seen, int | None] = {}
        self.idle: tuple[set[int], set[int]] = set(), set()
        self.lines = bench.bounds.ours.get(name, frozenset())
        self.excused = self.mine.excused((place, outcome) for mark, place, outcome in sorted(self.lines) if mark == self.mark)
        self.left_out = frozenset().union(*self.excused.values())
        self.wanted = self.mine.walk(self.left_out).goals
        self.sought = frozenset(goal for goal in self.wanted if goal[2] != ON_STACK)
        self.loose = self.mine.loose
        names = [each[2] for each in self.placed.labels]
        self.written = frozenset().union(*(each.values(names) for each in self.placed.units))
        self.wides = self.wides.union(*(each.wides(names) for each in self.placed.units))
        self.repairs = Repairs(self)
        self._prepare_to_play()
        if is_played:
            self.renew()

    def _prepare_to_play(self) -> None:
        self.coverage, self.confirmed = Coverage(), Coverage()
        self.glimpsed, self.glimpsed_for_good = Glimpses(), Glimpses()
        self.endless_left, self.alike_left, self.stopped, self.is_patient = ENDLESS_CASES, ALIKE, 0, False
        self.counted = self.coverage
        self.watch: Watch | None = None
        self.follow: Follow | None = None
        self.early: Watched | None = None
        self.unset = Unset(self)
        self.climbs: tuple[Climb, ...] = ()
        self.finals: tuple[Final, ...] = ()
        self.rows: tuple[Rows, ...] = ()
        self.lending: set[bool] = set()
        self.early_reads: dict[str, tuple[int, Case]] = {}
        self.pair: tuple[Processor, ...] = ()
        self.spent, self.shift, self.is_arming, self.moved = 0, 0, False, Moved()

    @property
    def mark(self) -> str:
        return self.placed.digest[:MARK]

    def missing(self, coverage: Coverage) -> frozenset[Goal]:
        sought = filter(self.mine.is_folded, self.sought) if self.through else (each for each in self.sought if not each[2].startswith(ABOVE))
        return frozenset(sought) - coverage.seen

    def owed(self, seen: set[Seen]) -> frozenset[Seen]:
        left = owed_in(seen)
        for is_ours, lasts in ((False, self.lasts), (True, self.mine.lasts)):
            names = lasts.owed((each[2], each[3]) for each in seen if each[0] == TURNED and each[1] == is_ours) | left_in(seen, is_ours)
            left |= {("ours", at, name, 0) if is_ours else ("above", at, name) for at, name in names}
        left = left - seen - self.left_out
        return frozenset(each for each in left if each[0] == "ours" or each[1:] not in self.infeasible)

    def limit_of(self, address: int, size: int) -> Span | None:
        fixed = [each for each in self.bench.bounds.domains if not each.is_pointer and each.function in ("*", self.name)]
        most = most_in(fixed, address, size)
        return None if most is None else Span(0, most)

    def result_of(self, address: int) -> Span:
        return ANY if address >= OURS else span_within(self.layout_of(address).result)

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
        setting.most_calls = self.allowed
        setting.has_buffers = bool(self.bench.bounds.buffers)
        setting.cuts = frozenset(self.bench.symbols.by_name[name].address for name in self.cuts)
        setting.is_constant = self.bench.game.is_constant(self.function.module)
        setting.formatted = frozenset(address for address in self.placed.targets if self.layout_of(address).is_variadic)
        missing, is_followed = self.missing(self.counted), self.follow is not None
        function, closest = self.function, self.watch.closest if self.watch is not None else {}
        nearest = self.follow.closest if self.follow is not None else {}
        farthest = [each.closest for each in self.climbs] or [{}, {}]
        latest = [each.closest for each in self.finals] or [{}, {}]
        pure = self.bench.game.pure()
        theirs = ((function.address, function.end), *(() if self.through else pure))
        ours = (*self.placed.functions, *(() if self.through else pure))
        self.retire()
        self.is_arming = False
        self.pair = self.original, self.ours = Processor(setting, theirs), Processor(setting, ours)
        self.original.saved_slots, self.original.named = saved_slots(self.code), len(self.layout.words)
        self.original.pointed = self.pointed.words
        self.original.halts_on, self.ours.halts_on = frozenset((False,)), frozenset((False, True))
        self.ours.shift = self.shift
        self.watch = Watch(self.original, self.code, self.flags, self.fine)
        self.watch.coverage, self.watch.closest, self.watch.places = self.coverage, closest, self.places
        self.original.met = self.repairs.touched
        self.early = self.unset.watched()
        if not self.through or missing or is_followed:
            self.follow = Follow(self.ours, self.mine, missing, self.left_out - self.counted.seen)
            self.follow.closest = nearest
        self._climb(farthest)
        if not self.through:
            self._finish(latest)

    def _climb(self, closest: list[dict[int, Closest]]) -> None:
        sides = (self.original, self.code.instructions, self.above), (self.ours, self.mine.instructions, self.mine.above)
        self.climbs = tuple(Climb(*side, bool(rank), bool(rank) in self.lending) for rank, side in enumerate(sides))
        for climb, kept in zip(self.climbs, closest, strict=True):
            climb.closest = kept

    def _finish(self, closest: list[dict[int, Closest]]) -> None:
        self.finals = tuple(
            Final(side, each, lasts, bool(rank), self.counted.seen)
            for rank, (side, each, lasts) in enumerate(((self.original, self.code.instructions, self.lasts), (self.ours, self.mine.instructions, self.mine.lasts)))
        )
        for final, kept in zip(self.finals, closest, strict=True):
            final.closest = kept
        constant = self.setting.is_constant, self.mine.is_constant
        tables = self.tables, self.mine.tables
        self.rows = tuple(Rows(side, each, bool(rank), constant[rank], self.drawn, self.idle[rank], self.pending) for rank, (side, each) in enumerate(zip(self.pair, tables, strict=True)))

    def _beside(self, rank: int) -> tuple[Gauge, ...]:
        return (self.climbs[rank], *(each[rank] for each in (self.finals, self.rows) if each))

    def _now_beside(self, rank: int) -> set[tuple]:
        return set().union(*(each.now for each in self._beside(rank)))

    def _settle(self) -> None:
        reads = self.original.reads, self.ours.reads
        for climb, mine, others in zip(self.climbs, reads, reversed(reads), strict=True):
            if climb.is_waiting and is_lent(mine, others):
                self.lending.add(climb.is_ours)
                self.is_arming = True
            climb.settle(others)
        self.watch.now |= self._now_beside(0)
        if self.follow is not None:
            self.follow.now |= self._now_beside(1)

    @property
    def nulls(self) -> set[int]:
        return self.watch.nulls if self.follow is None else self.watch.nulls | self.follow.nulls

    def lighten(self) -> None:
        fallow = [rows.others - rows.kept - idle for rows, idle in zip(self.rows, self.idle, strict=False)]
        for idle, more in zip(self.idle, fallow, strict=False):
            idle |= more
        is_less = any(fallow) or any(each.has_less(self.counted.seen) for each in self.finals)
        if is_less or self.follow is not None and self.follow.missing & self.counted.seen:
            self.renew()

    def keep(self) -> bool:
        now = self._now()
        is_new = not now <= self.coverage.seen
        self.coverage.seen |= now
        return self.watch.keep() or is_new

    def _now(self) -> set[tuple]:
        read = [(address, size) for address, size in self.ours.reads if any(each.low < address + size and address < each.high for each in self.loose)]
        now = {(BYTES, at) for address, size in read for at in range(address, address + size)} | self._now_beside(1)
        return now if self.follow is None else now | self.follow.now | self.follow.deeper.now()

    def confirm(self) -> None:
        self.watch.confirm(self.confirmed)
        self.confirmed.seen |= self._now()

    def _is_shifted(self) -> bool:
        theirs, mine = self.original.first_entry, self.ours.first_entry
        if theirs is None or mine is None or theirs[0] != mine[0] or mine[1] - theirs[1] == self.shift or abs(mine[1] - theirs[1]) > ROOM // 2:
            return False
        self.shift = self.ours.shift = mine[1] - theirs[1]
        return True

    def reached(self) -> Reached:
        return self.watch.now, set(self.original.blocks), tuple(each.now for each in self._of_ours())

    def _of_ours(self) -> tuple[Gauge, ...]:
        return (*self._beside(1), *(() if self.follow is None else (self.follow,)))

    def reached_with_ours(self, before: Reached) -> Reached:
        return *before[:2], self.reached()[2]

    def put_back(self, reached: Reached) -> None:
        self.watch.now, blocks, mine = reached
        self.original.blocks.clear()
        self.original.blocks |= blocks
        for each, now in zip(self._of_ours(), mine, strict=True):
            each.now = now

    def glimpse(self, verdict: Verdict, glimpses: Glimpses) -> bool:
        now, kind = self.watch.now, verdict.original.fault
        if kind == ENDLESS or verdict.ours.is_cut or self.original.is_excused:
            now = now | self._now()
        is_new = not now <= self.coverage.seen | glimpses.seen
        glimpses.add(kind, now, self.original.blocks)
        return is_new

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
        if function is not None and self.pointed.is_idle(function, self.layout.result.form != "void"):
            return unknown(0)
        return unknown(REGISTERS if function is None else likely_words(function))

    def callee(self, address: int) -> Function | None:
        order = sorted(self.modules, key=lambda module: (module != self.function.module, module in OVERLAYS))
        return next((found for module in order if (found := self.bench.game.function((module, address))) is not None), None)

    def settled(self, case: Case) -> tuple[Case, Outcome]:
        original = self.play(case)
        for _ in range(MOST_REPAIRS if self.repairs.domains else 0):
            repaired = self.repairs.repaired(case)
            if repaired is None:
                return case, original
            if self.repairs.is_unsettled:
                break
            case, original = repaired, self.play(repaired)
        if self.repairs.domains:
            original.fault, original.is_cut = original.fault or UNSETTLED, False
        return case, original

    def retire(self) -> None:
        self.watch = self.follow = self.early = None
        self.climbs = ()
        self.finals = self.rows = ()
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
        if self.original.is_worn or self.ours.is_worn or self.is_arming:
            self.renew()

    def play(self, case: Case, times: int = 0) -> Outcome:
        self.refresh()
        self.watch.begin(case)
        for each in self._beside(0):
            each.begin(case)
        if self.early is not None:
            self.early.begin()
        self.original.blocks.clear()
        declared = FRAME if self.through else 4 * max(0, len(self.layout.words) - REGISTERS)
        is_compared = times > 0 or min(self.endless_left, self.alike_left) > 0
        is_whole = is_compared or self.is_patient
        self.setting.most_instructions = max(times, 1) * MOST_INSTRUCTIONS if is_whole else FEW_INSTRUCTIONS
        try:
            outcome = self.original.run(self.function.address, self.function.is_thumb, case, declared)
        finally:
            self.setting.most_instructions = MOST_INSTRUCTIONS
        outcome.is_cut = outcome.is_cut or outcome.fault == ENDLESS and is_compared
        return outcome

    def play_ours(self, case: Case, times: int = PATIENCE) -> Outcome:
        if self.follow is not None:
            self.follow.begin(case)
        for each in self._beside(1):
            each.begin(case)
        ours = self.ours.run(self.placed.start, self.placed.is_thumb, case)
        if self._is_shifted():
            ours = self.ours.run(self.placed.start, self.placed.is_thumb, case)
        if ours.fault != ENDLESS or times == 1:
            self._settle()
            return ours
        self.setting.most_instructions = times * MOST_INSTRUCTIONS
        try:
            return self.play_ours(case, 1)
        finally:
            self.setting.most_instructions = MOST_INSTRUCTIONS

    def cells_of_ours(self, cells: list[tuple[int, int]]) -> list[tuple[int, int]]:
        known = set(cells)
        return [each for each in {**self.ours.reads, **self.ours.writes} if each not in known and self.is_cell(each[0])]

    def allow(self, calls: int) -> None:
        self.allowed = self.setting.most_calls = calls

    def compare(self, case: Case) -> Verdict:
        return Comparison(self).of(case)

    def cells(self) -> list[tuple[int, int]]:
        found = [*self.original.reads, *(each for each in self.original.writes if each not in self.original.reads)]
        return [each for each in found if self.is_cell(each[0])]

    def is_cell(self, address: int) -> bool:
        is_ours = OURS <= address < OURS + LARGEST_PROGRAM
        return address < LAST_PAGE and not is_ours and not self.is_code(address) and not self.pointed.holds(address)

    def read_after_calls(self) -> Iterator[tuple[tuple[int, int], int, bool]]:
        return read_after_calls(self.original.late, self.ours.late, self.is_cell)

    @functools.cached_property
    def _code_cells(self) -> dict[int, bool]:
        return {}

    def is_code(self, address: int) -> bool:
        if address not in self._code_cells:
            modules = (self.bench.game.module(module) for module in self.modules)
            self._code_cells[address] = any(module.owner(address) is not None for module in modules)
        return self._code_cells[address]
