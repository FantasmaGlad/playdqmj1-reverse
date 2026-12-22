from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from harness.battle.image import TABLE_POINTERS as BATTLE_TABLES
from harness.battle.image import BattleImage
from harness.battle.match import Match
from harness.battle.minds import INTEL_TABLE, without_other_conditions
from harness.battle.scenes import SceneBook, parse, playable_tables
from harness.core.build import CoreBuild
from harness.core.driver import Driver
from harness.primitives import Primitives
from harness.roster.cases import Roster
from harness.roster.monsters import TABLE_POINTERS as ROSTER_TABLES
from harness.roster.monsters import RosterImage

PROGRAMS = ("arm9", "overlay0", "overlay1")


@dataclass(frozen=True)
class Materials:
    driver: Path
    rom: Path
    sections: Mapping[str, bytes]
    recorded_battles: str
    scenes: str

    @classmethod
    def gather(cls, build: CoreBuild, rom: Path) -> Materials:
        source = Driver.for_rom(build.driver, rom)
        names = dict.fromkeys((*PROGRAMS, *BATTLE_TABLES, *ROSTER_TABLES))
        sections = {name: source.section(name) for name in names}
        source.close()
        return cls(build.driver, rom, sections, build.recorded_battles, build.scenes)


class Workshop:
    def __init__(self, materials: Materials):
        self.materials = materials
        self._drivers: list[Driver] = []

    def __enter__(self) -> Workshop:
        return self

    def __exit__(self, *_exception) -> None:
        for driver in self._drivers:
            driver.close()

    def _driver(self) -> Driver:
        self._drivers.append(Driver.for_rom(self.materials.driver, self.materials.rom))
        return self._drivers[-1]

    def _tables(self, names: Mapping[str, object]) -> dict[str, bytes]:
        return {name: self.materials.sections[name] for name in names}

    def _match(self, choose: Callable[[Driver, dict[str, bytes]], dict[str, bytes]]) -> Match:
        sections, driver = self.materials.sections, self._driver()
        tables = self._tables(BATTLE_TABLES)
        image = BattleImage(sections["arm9"], sections["overlay1"], tables)
        return Match.prepare(image, driver, choose(driver, tables))

    @cached_property
    def match(self) -> Match:
        return self._match(lambda _driver, _tables: {})

    @cached_property
    def answerable_match(self) -> Match:
        return self._match(lambda driver, tables: {
            INTEL_TABLE: without_other_conditions(tables[INTEL_TABLE], driver.ask("conditions"))
        })

    @cached_property
    def scenes(self) -> SceneBook:
        return parse(self.materials.scenes)

    @cached_property
    def scene_match(self) -> Match:
        return self._match(lambda _driver, tables: playable_tables(self.scenes, tables))

    @cached_property
    def roster(self) -> Roster:
        sections = self.materials.sections
        image = RosterImage(
            sections["arm9"], sections["overlay0"], sections["overlay1"],
            self._tables(ROSTER_TABLES),
        )
        return Roster(image, self._driver())

    @cached_property
    def primitives(self) -> Primitives:
        return Primitives(self.materials.sections["arm9"], self._driver())
