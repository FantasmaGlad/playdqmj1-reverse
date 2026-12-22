from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from harness.arm.addresses import Pointer

TABLE_POINTERS = {
    "DamageTbl.bin": (Pointer.DAMAGE, 0),
    "TokugiDataTbl.bin": (Pointer.TOKUGI, 0),
    "DamageItemTbl.bin": (Pointer.DAMAGE_ITEMS, 0),
    "ItemTbl.bin": (Pointer.BATTLE_ITEMS, 8),
    "AI_ActionTBL.bin": (Pointer.AI_ACTION, 0),
    "AI_CorrectTbl.bin": (Pointer.AI_CORRECT, 0),
    "AI_IntelTBL.bin": (Pointer.AI_INTEL, 0),
    "AI_PatternTbl.bin": (Pointer.AI_PATTERN, 0),
    "AI_TargetSelectAllyTbl.bin": (Pointer.AI_TARGET_ALLY, 0),
    "AI_TargetSelectEnemyTbl.bin": (Pointer.AI_TARGET_ENEMY, 0),
    "AI_TargetSelectItemTbl.bin": (Pointer.AI_TARGET_ITEM, 0),
}


@dataclass(frozen=True)
class BattleImage:
    arm9: bytes
    overlay: bytes
    tables: Mapping[str, bytes]
