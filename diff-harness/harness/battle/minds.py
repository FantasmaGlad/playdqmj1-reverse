from __future__ import annotations

import struct
from collections import Counter

from harness.arm import programs
from harness.arm.addresses import Data
from harness.battle.match import Match

INTEL_TABLE = "AI_IntelTBL.bin"
INTEL_LEVELS = 5
ACTION_TABLE, PATTERN_TABLE = "AI_ActionTBL.bin", "AI_PatternTbl.bin"
PATTERN_SIZE, LAST_RULE = 240, 0xFFFF
CONDITIONS = 320
REQUIRED_CONDITIONS = frozenset((
    0, *range(4, 7), 8, 9, *range(11, 27), *range(28, 35), *range(36, 41), 43, 46, 49, 53,
    *range(56, 64), *range(65, 73), *range(74, 77), 79, 80, 82, 83, *range(85, 93), 94, 95,
    *range(97, 100), 101, *range(103, 108), 109, 110, 112, 114, *range(116, 123), 126,
    *range(128, 139), *range(141, 146), *range(147, 163), *range(164, 169), *range(170, 174),
    *range(175, 178), 179, *range(181, 187), *range(188, 198), *range(199, 218),
    *range(220, 223), 225, 226, *range(234, 252), *range(256, 267), *range(268, 275),
    *range(276, 280), *range(281, 298), 304,
))


UNREACHED_CONDITIONS = frozenset((
    24, 46, 53, 59, 60, 65, 66, 67, 68, 69, 70, 71, 72, 74, 75, 76, 99, 107, 200, 201, 214, 215,
    216, 217, 222, 225, 243, 265, 266, 268, 272, 273, 284, 290, 291,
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


def reached_conditions(match: Match) -> frozenset[int]:
    classes = {match.tables[ACTION_TABLE][id] for id in match.catalog.active_skills}
    patterns = match.tables[PATTERN_TABLE]
    found = set()
    for number in classes:
        block = patterns[number * PATTERN_SIZE : (number + 1) * PATTERN_SIZE]
        for (id,) in struct.iter_unpack("<H4x", block):
            if id == LAST_RULE:
                break
            found.add(id)
    return frozenset(found - UNREACHED_CONDITIONS)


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
