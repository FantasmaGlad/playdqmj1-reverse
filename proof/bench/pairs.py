from __future__ import annotations

from collections.abc import Callable

from capstone import arm

from bench.gamemap import PURE
from bench.held import Fixed, Value

PAIRS = ((arm.ARM_REG_R0, arm.ARM_REG_R1), (arm.ARM_REG_R2, arm.ARM_REG_R3))


def wides_given(raw: arm.CsInsn, of: Callable[[int], Value]) -> set[int]:
    if raw.operands[0].type != arm.ARM_OP_IMM or ("arm9", raw.operands[0].imm & ~1) not in PURE:
        return set()
    pairs = ((of(low), of(high)) for low, high in PAIRS)
    return {
        high.value << 32 | low.value for low, high in pairs
        if isinstance(low, Fixed) and isinstance(high, Fixed) and not low.is_place and not high.is_place
    }
