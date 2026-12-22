from __future__ import annotations

from collections import Counter

from harness.arm import programs
from harness.arm.addresses import Data
from harness.battle.match import Match

INTEL_TABLE = "AI_IntelTBL.bin"
INTEL_LEVELS = 5


def supported_conditions(match: Match) -> list[int]:
    return [id for id, flag in enumerate(match.driver.ask("conditions")) if flag == "1"]


def without_unsupported_conditions(intel: bytes, flags: str) -> bytes:
    table = bytearray(intel)
    for id, flag in enumerate(flags):
        if flag != "1":
            table[INTEL_LEVELS * id : INTEL_LEVELS * (id + 1)] = bytes(INTEL_LEVELS)
    return bytes(table)


class ConditionMeter:
    def __init__(self, match: Match):
        self._machine = match.stage.machine
        self._conditions = supported_conditions(match)
        self._routines = {
            id: self._machine.r32(Data.AI_CONDITIONS + 4 * id) for id in self._conditions
        }
        for index, id in enumerate(self._conditions):
            counter = programs.COUNTERS_ADDRESS + 4 * index
            words = programs.counted_jump(counter, self._routines[id])
            jump = programs.JUMPS_ADDRESS + 4 * len(words) * index
            self._machine.w32(counter, 0)
            self._machine.write_words(jump, words)
            self._machine.w32(Data.AI_CONDITIONS + 4 * id, jump)

    def collect(self) -> Counter[str]:
        counts: Counter[str] = Counter()
        for index, id in enumerate(self._conditions):
            counts[f"condition {id}"] = self._machine.r32(programs.COUNTERS_ADDRESS + 4 * index)
            self._machine.w32(Data.AI_CONDITIONS + 4 * id, self._routines[id])
        return counts
