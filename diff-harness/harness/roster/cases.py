from __future__ import annotations

from collections.abc import Iterator
from random import Random

from harness.core.driver import Driver
from harness.report import Difference, Divergence, Outcome
from harness.roster.court import (
    ACCEPTED,
    TeamCase,
    range_differences,
    try_cases,
)
from harness.roster.floor import Floor
from harness.roster.forgery import Forger, Range
from harness.roster.lineage import Breeder
from harness.roster.monsters import (
    RATE_ROLLS,
    Arena,
    Field,
    Member,
    RosterImage,
)
from harness.roster.tables import RosterTables

EXTRA_GIFTS = 4
STORY_GIFTS = range(48, 67)
SCOUTINGS = 4
COMPANIONS = 100


def _seed(number: int) -> tuple[int, int]:
    return number, (number * 0x9E3779B1 + 7) & 0xFFFFFFFF


class Roster:
    def __init__(self, image: RosterImage, driver: Driver):
        self._image, self.driver = image, driver
        self.tables = RosterTables.read(driver, image.tables)
        self.renew()

    def renew(self) -> None:
        self.field = Field(self._image)
        self.arena = Arena(self._image)
        self.ranges: dict[str, tuple[Difference, ...]] = {}

    def gifts(self, part: int, parts: int) -> Iterator[TeamCase]:
        for sheet in self.tables.owned_sheets()[part::parts]:
            for roll in range(RATE_ROLLS):
                member = self.field.rolled_gift(sheet.id, roll)
                yield TeamCase(f"gift-{sheet.id}-{roll}", ACCEPTED, member)
            for extra in range(1, EXTRA_GIFTS + 1):
                member = self.field.gift(sheet.id, _seed(extra * 7_919 + sheet.id))
                yield TeamCase(f"gift-{sheet.id}-{RATE_ROLLS + extra - 1}", ACCEPTED, member)
        for number in STORY_GIFTS[part::parts]:
            yield TeamCase(f"story-{number}", ACCEPTED, self.field.story_gift(number))

    def scouted(self, part: int, parts: int) -> Iterator[TeamCase]:
        for sheet in self.tables.owned_sheets()[part::parts]:
            if not self.arena.can_be_scouted(sheet.id):
                continue
            for number in range(1, SCOUTINGS + 1):
                member = self.arena.scouted(sheet.id, _seed(number * 104_729 + sheet.id))
                yield TeamCase(f"scouted-{sheet.id}-{number}", ACCEPTED, member)

    def leftovers(self, part: int, parts: int) -> Iterator[TeamCase]:
        donors = [group for group in self.tables.skill_sets if group.traits]
        pairs = [(first, second) for first in donors for second in donors if first != second]
        breeder = Breeder(self.tables, self.field, self.arena, Random())
        for first, second in pairs[part::parts]:
            random = Random(f"leftover {first.id} {second.id}")
            species = random.choice(self.tables.playable())
            points = random.randint(0, second.max_points)
            record = self.field.second_choice(
                species, (first.id, first.max_points), (second.id, points)
            )
            weapons = breeder.weapons(self.field.member(record))
            member = self.field.armed(record, random.choice(weapons), 1)
            yield TeamCase(f"leftover-{first.id}-{second.id}", ACCEPTED, member)

    def bred(self, part: int, parts: int) -> Iterator[TeamCase]:
        random = Random()
        breeder = Breeder(self.tables, self.field, self.arena, random)
        floor = Floor(self.tables, self.field, self.arena)
        forger = Forger(self.tables, self.field, floor, breeder, random)
        for species in self.tables.playable()[part::parts]:
            random.seed(f"species {species.id}")
            latest: dict[bool, Member] = {}
            for number, member in enumerate(breeder.lineages(species)):
                latest[member.synthesis > 0] = member
                yield TeamCase(f"lineage-{species.id}-{number}", ACCEPTED, member)
            for member in latest.values():
                yield from self._forged(forger, member)

    def _forged(self, forger: Forger, member: Member) -> Iterator[TeamCase]:
        name = f"{'bred' if member.synthesis else 'recruit'}-{member.species}"
        bounds = forger.range_of(member)
        self._check_range(name, member, bounds)
        for number, (verdict, forged) in enumerate(forger.forgeries(member, bounds)):
            yield TeamCase(f"forged-{name}-{number}", verdict, forged)

    def _check_range(self, name: str, member: Member, bounds: Range) -> None:
        self.ranges[f"range-{name}"] = range_differences(self.driver, member, *bounds)


SOURCES = {"bred": 12, "gifts": 8, "scouted": 2, "leftovers": 4}
DUE = {
    "accepted": 26_441, "refused": 12_337, "gift_sheets": 818, "ranges": 408, "species": 352,
    "groups": 194,
}
TABLES = "tables"


def play_tables(roster: Roster, only: str | None) -> Outcome:
    tables, outcome = roster.tables, Outcome()
    for kind, name, rows in (
        ("species", "species", tables.species_rows), ("group", "groups", tables.point_rows),
    ):
        read = [f"{kind}-{id}" for id in range(len(rows))]
        outcome.counts[name] += len(read) if only is None else read.count(only)
    misread = tables.misread(roster.driver.ask)
    outcome.divergences += [one for one in misread if only in (None, one.case)]
    return outcome


def play_roster(roster: Roster, source: str, part: int, only: str | None, narrate) -> Outcome:
    parts = SOURCES[source]
    roster.renew()
    cases = list(getattr(roster, source)(part, parts))
    companions = [case.member for case in cases if case.verdict == ACCEPTED][:COMPANIONS]
    chosen = [case for case in cases if only in (None, case.id)]
    for case in chosen if only else ():
        narrate(case.line())
    outcome = try_cases(roster.driver, chosen, companions)
    if source == "gifts":
        outcome.counts["gift_sheets"] += len(roster.tables.owned_sheets()[part::parts])
    ranges = {case: found for case, found in roster.ranges.items() if only in (None, case)}
    outcome.counts["ranges"] += len(ranges)
    outcome.divergences += [
        Divergence(case, "range", found) for case, found in ranges.items() if found
    ]
    outcome.notes[f"{source} {part}"] = [case.line() for case in cases]
    return outcome
