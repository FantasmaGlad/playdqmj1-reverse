from __future__ import annotations

from collections.abc import Callable
from random import Random

from harness.arm.addresses import Battle, Data, Memory, Routine
from harness.arm.machine import ArmFault, Machine
from harness.battle.model import Mode
from harness.core.driver import Driver, DriverFault
from harness.report import Difference, Divergence, Outcome, compare, fault

SEEDS = 16
DRAWS = 256
SLOTS = 24
PAYLOAD_SIZE = 0xA5D4
PAYLOAD_START = 0x70


class Primitives:
    def __init__(self, arm9: bytes, driver: Driver):
        self.machine = Machine()
        self.machine.write(Memory.MAIN, arm9)
        self.driver = driver

    def _seed(self, address: int, seed: tuple[int, int]) -> None:
        self.machine.write_words(address, seed)

    def game(self, seed: tuple[int, int]) -> int:
        counter, value = seed
        self.machine.call(Routine.GAME_SEED, value, counter)
        return Routine.GAME_DRAW

    def solo(self, seed: tuple[int, int]) -> int:
        self.machine.w8(Data.BATTLE + Battle.MODE, Mode.SOLO)
        self._seed(Data.SOLO_GENERATOR, seed)
        return Routine.BATTLE_DRAW

    def synced(self, seed: tuple[int, int]) -> int:
        self.machine.w8(Data.BATTLE + Battle.MODE, Mode.WIFI_SYNCED)
        self._seed(Data.SYNCED_GENERATOR, seed)
        return Routine.BATTLE_DRAW

    def ansi(self, seed: tuple[int, int]) -> int:
        self.machine.call(Routine.ANSI_SEED, seed[1])
        return Routine.ANSI_DRAW

    def draws(self, kind: str, number: int) -> tuple[Difference, ...]:
        random = Random(f"{kind} {number}")
        seed = random.getrandbits(32), random.getrandbits(32)
        start: Callable[[tuple[int, int]], int] = getattr(self, kind)
        routine = start(seed)
        expected = {f"draw {index}": self.machine.call(routine) for index in range(DRAWS)}
        reply = self.driver.ask(f"draws {kind} {seed[0]} {seed[1]} {DRAWS}").split()
        actual = {f"draw {index}": int(value) for index, value in enumerate(reply)}
        return compare(expected, actual)

    def _arm_verdict(self, slot: bytes) -> dict[str, str]:
        self.machine.write(Memory.SCRATCH, slot)
        checksum = self.machine.call(Routine.SAVE_CHECKSUM, Memory.SCRATCH)
        accepted = self.machine.call(Routine.SAVE_VALIDATE, Memory.SCRATCH)
        return {"checksum": str(checksum), "accepted": str(accepted)}

    def save(self, _kind: str, number: int) -> tuple[Difference, ...]:
        random = Random(f"save {number}")
        size = PAYLOAD_SIZE if number % 2 else random.randint(1, PAYLOAD_SIZE)
        payload = random.randbytes(size)
        written = bytearray.fromhex(
            self.driver.ask(f"save {random.getrandbits(18)} {payload.hex()}")
        )
        whole = self._arm_verdict(bytes(written))
        differences = compare(
            whole | {"accepted": "1"}, self.driver.fields(f"slot {written.hex()}")
        ) + compare({"accepted": "1"}, {"accepted": whole["accepted"]})
        written[PAYLOAD_START + random.randrange(PAYLOAD_SIZE)] ^= 1 << random.randrange(8)
        broken = self._arm_verdict(bytes(written))
        return (
            *differences,
            *compare(broken, self.driver.fields(f"slot {written.hex()}")),
            *compare({"accepted": "0"}, {"accepted": broken["accepted"]}),
        )


GENERATORS = ("game", "solo", "synced", "ansi")
KINDS = dict.fromkeys(GENERATORS, SEEDS) | {"save": SLOTS}
DUE_DRAWS = len(GENERATORS) * SEEDS * DRAWS


def play_primitives(own: Primitives, kind: str, numbers: range) -> Outcome:
    outcome = Outcome()
    play = own.save if kind == "save" else own.draws
    for number in numbers:
        case = f"{kind}:{number}"
        try:
            differences = play(kind, number)
        except (ArmFault, DriverFault) as error:
            outcome.divergences.append(fault(case, "run", error))
            continue
        outcome.counts["save_slots" if kind == "save" else "draws"] += (
            1 if kind == "save" else DRAWS
        )
        if differences:
            outcome.divergences.append(Divergence(case, "run", differences))
    return outcome
