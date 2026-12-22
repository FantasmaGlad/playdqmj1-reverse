from __future__ import annotations

from harness.arm.addresses import Battle, Data, Routine
from harness.arm.machine import Machine
from harness.battle.model import Mode

SETTLING = 6
WINNERS = {1: "0", 2: "1", 8: "draw"}
EACH_FOR_ITSELF = Mode.WIFI_A, Mode.WIFI_B


def is_over(machine: Machine) -> bool:
    return machine.r16(Data.BATTLE + Battle.ACTIVITY) == SETTLING


def winner(machine: Machine) -> str:
    result = machine.run_until_written(
        Routine.SETTLE_BATTLE, Data.BATTLE + Battle.RESULT, Data.BATTLE
    )
    return WINNERS.get(result >> 4) or f"unknown result {result:#04x}"
