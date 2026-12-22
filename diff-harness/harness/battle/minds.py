from __future__ import annotations

from collections import Counter

from harness.arm import programs
from harness.arm.addresses import Data
from harness.battle.match import Match

INTEL_TABLE = "AI_IntelTBL.bin"
INTEL_LEVELS = 5
CONDITIONS = 320
REQUIRED_CONDITIONS = frozenset((
    0, 4, 5, 6, 8, 9, 11, 12, 13, 14, 21, 23, 28, 29, 39, 56, 57, 61, 63, 101, 103, 104, 106,
    117, 118, 119, 120, 121, 122, 131, 132, 133, 135, 136, 161, 162, 166, 171, 172, 175, 176, 177,
    179, 184, 226, 234, 239, 240, 242, 246, 247, 250, 277, 278, 279, 282, 283, 304,
))


def judged_conditions(flags: str) -> list[int]:
    known = {id for id, flag in enumerate(flags) if flag == "1"}
    return sorted(known | REQUIRED_CONDITIONS)


def without_other_conditions(intel: bytes, flags: str) -> bytes:
    table = bytearray(len(intel))
    for id in judged_conditions(flags):
        row = slice(INTEL_LEVELS * id, INTEL_LEVELS * (id + 1))
        table[row] = intel[row]
    return bytes(table)


class ConditionMeter:
    def __init__(self, match: Match):
        self._machine = match.stage.machine
        self._conditions = judged_conditions(match.driver.ask("conditions"))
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
