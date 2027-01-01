from __future__ import annotations

from typing import TYPE_CHECKING

from unicorn import UC_HOOK_CODE, Uc
from unicorn import arm_const as names

if TYPE_CHECKING:
    from bench.machine import Processor

FIRST_KEPT, AFTER_KEPT = 4 * 4, 4 * 12


class Contexts:
    def __init__(self, processor: Processor) -> None:
        self.uc, self.kept = processor.uc, range(0)
        self.savers = {at for at in processor.setting.state.savers if any(low <= at < high for low, high in processor.setting.runnable)}
        for address in self.savers:
            processor.hook(UC_HOOK_CODE, self._on_save, address, address)

    def _on_save(self, uc: Uc, _address: int, _size: int, _data: object) -> None:
        base = uc.reg_read(names.UC_ARM_REG_R1)
        self.kept = range(base + FIRST_KEPT, base + AFTER_KEPT)

    def holds(self, address: int) -> bool:
        return address in self.kept and self.uc.reg_read(names.UC_ARM_REG_PC) in self.savers
