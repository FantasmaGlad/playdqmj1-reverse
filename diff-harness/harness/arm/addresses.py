from enum import IntEnum
from typing import NamedTuple


class Memory(IntEnum):
    FAST = 0x01FF8000
    MAIN = 0x02000000
    REGISTERS = 0x04000000
    OVERLAY = 0x02184B40
    TABLES = 0x02300000
    SCRATCH = 0x023C0000
    PROGRAMS = 0x023E8000
    STACK = 0x023E0000
    STOP = 0x023FF000


MEMORY_SIZES = {Memory.FAST: 0x8000, Memory.MAIN: 0x400000, Memory.REGISTERS: 0x2000}


class Routine(IntEnum):
    ANSI_SEED = 0x0201D260
    ANSI_DRAW = 0x0201D22C
    GAME_SEED = 0x0203E634
    GAME_DRAW = 0x0203E650
    BATTLE_DRAW = 0x02035830
    SAVE_CHECKSUM = 0x0205B6CC
    SAVE_VALIDATE = 0x0205BB04

    TURN_STEP = 0x021AF6CC
    OPEN_BATTLE = 0x021BFCC8
    OPEN_BATTLE_END = 0x021BFD84
    OPEN_SCRIPTS = 0x021E1454
    PLAN_STEP = 0x02184CD4
    LINEUP_BUILD = 0x02185234
    LINEUP_BUILD_FOE_ITEM = 0x0218542C
    LINEUP_BUILD_END = 0x0218553C
    WIT_OF_WISDOM = 0x021C28D4
    INSTINCT_OF_WISDOM = 0x021C2918
    PICK_TARGET = 0x021E25D4
    PICK_TARGET_END = 0x021E2720
    ENVENOM_TIER_READ = 0x021F6368
    ACTION_FORMULA = 0x02188B9C
    APPLY_SKILL = 0x021961F4
    APPLY_ITEM = 0x0219622C
    APPLY_REFLECTION = 0x021A3F58
    CHOOSE_SKILL = 0x022045D0
    SCORE_SKILL = 0x02204B44
    SCOUT_SETTLED = 0x021BED80
    SCOUT_SHARE = 0x021A81AC
    SCOUT_ROLL = 0x021A863C
    ANNOUNCE = 0x02035D04
    SETTLE_BATTLE = 0x021AB478

    MONSTER_BIRTH = 0x0203B168
    MONSTER_REFRESH = 0x0203DA88
    MONSTER_GIFT = 0x0203D124
    MONSTER_GIFT_RATE = 0x0203C468
    MONSTER_STORY_GIFT = 0x0203D100
    WEAPON_SUITS = 0x020484EC
    LEVEL_UP = 0x021AD8E0
    LOAD_ENEMY = 0x021E0D08
    SCOUTED_MONSTER = 0x021AE364
    SCOUTED_MONSTER_RATE = 0x021AE94C
    SYNTHESIS_CHILD = 0x0218CB60
    SYNTHESIS_GROUPS = 0x0218D0A8
    CONFIRM_GROUPS = 0x0218D3D8
    CANCEL_GROUPS = 0x02188050


class Pointer(IntEnum):
    DAMAGE_ITEMS = 0x0221BA50
    DAMAGE = 0x0221BA54
    TOKUGI = 0x0216B7C0
    BATTLE_ITEMS = 0x0208BC90
    AI_INTEL = 0x0221EA48
    AI_ACTION = 0x0221EA4C
    AI_PATTERN = 0x0221EA50
    AI_CORRECT = 0x0221EA54
    AI_TARGET_ITEM = 0x0221EA3C
    AI_TARGET_ALLY = 0x0221EA40
    AI_TARGET_ENEMY = 0x0221EA44
    SPECIES = 0x0216B764
    SKILL_SETS = 0x0216BD50
    ENEMIES = 0x0208BCA0
    BATTLE_ENEMIES = 0x0221EA30
    GROWTH = 0x0217D720
    EXPERIENCE = 0x0217D724
    SKILL_POINTS = 0x0217D728


class Data(IntEnum):
    SOLO_GENERATOR = 0x0209A764
    SYNCED_GENERATOR = 0x02089430
    BATTLE = 0x0221E400
    COMBATANTS = 0x0221D438
    RESULTS = 0x0221D2BC
    BASE_STATS = 0x0221D3DC
    AI_CONDITIONS = 0x0221A8F0
    PLAYER = 0x02099E04
    BAG = 0x02099E18
    MONSTERS = 0x0208F850
    SCOUTED = 0x0208EA14
    CHILD = 0x021E2D74
    OFFERED_COUNT = 0x021E2D6A
    OFFERED_GROUPS = 0x021E2CEA


COMBATANT_SIZE = 0x1F8
MONSTER_SIZE = 0x194
BATTLE_SIZE = 0x190
RESULT_SIZE = 8
BASE_STATS_SIZE = 12
BAG_SIZE = 16


class Battle(IntEnum):
    MODE = 0x00
    SECOND_SIDE = 0x03
    FIRST_COUNT = 0x04
    SECOND_COUNT = 0x05
    ACTOR = 0x08
    SKILL = 0x0A
    LINEUP_CURSOR = 0x30
    LINEUP_COUNT = 0x31
    LINEUP = 0x32
    RESULT = 0x3C
    ITEM = 0x3D
    ITEM_TARGET = 0x3E
    ITEM_PLACE = 0x3F
    SIDE_FLAGS = 0x41
    SIDE_GUARDS = 0x43
    INTERCEPTORS = 0x46
    CANDIDATES = 0x6A
    CANDIDATE_SCORE = 0x8E
    TURN_PHASE = 0xE8
    SCOUTED_SLOT = 0xE9
    LEVELS_GAINED = 0xF8
    STATS_GAINED = 0xFA
    POINTS_GAINED = 0x106
    SCOUT_STATE = 0x108
    SCOUT_TARGET = 0x10A
    SCOUT_CHANCE = 0x11C
    SCOUT_GAUGE = 0x120
    SCOUT_SUCCESS = 0x128
    SPEED = 0x130
    SCOUT_MOOD = 0x138
    MACHINE_STATES = 0x158
    MACHINE_STATE = 0x17A
    PLAN_STATE = 0x17C
    ACTIVITY = 0x184


class Combatant(IntEnum):
    NAME = 0x00
    FAMILY = 0x23
    RESISTANCES = 0x63
    STANDING = 0x82
    LEVEL = 0x85
    HP = 0x96
    MAX_HP = 0x98
    MP = 0x9A
    ATTACK = 0x9E
    DEFENSE = 0xA0
    AGILITY = 0xA2
    WISDOM = 0xA4
    TACTIC = 0xB4
    TRAITS = 0xBF
    WEAPON = 0xDC
    SKILLS = 0x10A
    READINESS = 0x19E
    CHOSEN_SKILL = 0x19F
    CHOSEN_TARGET = 0x1A0
    LAST_SKILL = 0x1A2
    WIT = 0x1A3
    SECOND_ACTION = 0x1A1
    UNSCATHED = 0x1CF
    INSTINCT = 0x1A4
    CANDIDATES = 0x1AE
    SCOUT_RATE = 0x1D8
    INITIAL_HP = 0x1DA
    LEARNED_SKILL = 0x1DC
    TENSION = 0x1F4


class Monster(IntEnum):
    SPECIES = 0x0C
    SYNTHESIS = 0x14
    RESISTANCES = 0x50
    LEVEL = 0x72
    LEVEL_LIMIT = 0x73
    BASE_STATS = 0x74
    MAX_HP = 0x82
    MAX_MP = 0x86
    ATTACK = 0x88
    DEFENSE = 0x8A
    AGILITY = 0x8C
    WISDOM = 0x8E
    EXPERIENCE = 0x90
    GROWTH_WINDOW = 0x98
    TRAITS = 0x9B
    WEAPON = 0x9F
    SKILL_GROUPS = 0xA0
    SKILL_POINTS = 0xA3
    FREE_POINTS = 0xAA
    SKILLS = 0xAC
    FIRST_PARENT = 0x104
    SECOND_PARENT = 0x11C


class Player(IntEnum):
    MONSTER_COUNT = 0x12D


class Bits(NamedTuple):
    offset: int
    shift: int
    width: int
    turns_offset: int = 0
    turns_shift: int = 0
    turns_width: int = 0


EFFECTS = {
    "Poison": Bits(0x1DD, 5, 2),
    "Sleep": Bits(0x1DD, 7, 1, 0x1DE, 0, 4),
    "Paralysis": Bits(0x1DE, 4, 1, 0x1DF, 0, 4),
    "Confusion": Bits(0x1DF, 4, 1, 0x1E0, 0, 4),
    "Blindness": Bits(0x1E0, 4, 2, 0x1E1, 0, 4),
    "SpellSeal": Bits(0x1E1, 4, 1, 0x1E2, 0, 4),
    "DanceSeal": Bits(0x1ED, 4, 1, 0x1EE, 0, 4),
    "BreathSeal": Bits(0x1EE, 4, 1, 0x1EF, 0, 4),
    "WeakenedResistance": Bits(0x1E8, 4, 2, 0x1E9, 0, 4),
    "Stun": Bits(0x1EC, 4, 2),
    "Pinned": Bits(0x1EB, 7, 1, 0x1EC, 0, 4),
    "Guard": Bits(0x1DD, 1, 1),
    "SpellMirror": Bits(0x1E9, 4, 1, 0x1EA, 0, 4),
    "Shroud": Bits(0x1EA, 4, 1, 0x1EB, 0, 4),
    "BreathBarrier": Bits(0x1E6, 4, 2, 0x1E7, 0, 4),
    "FortifiedResistance": Bits(0x1E7, 4, 1, 0x1E8, 0, 4),
    "PhysicalCounter": Bits(0x1EB, 5, 1),
    "Bulwark": Bits(0x1EB, 6, 1),
    "Dodge": Bits(0x1EC, 6, 1, 0x1ED, 0, 4),
    "DeepBreath": Bits(0x1F1, 4, 1, 0x1F2, 0, 4),
    "ActionWard": Bits(0x1DD, 3, 1),
    "CriticalWard": Bits(0x1F0, 4, 1, 0x1F1, 0, 4),
    "Regeneration": Bits(0x1EF, 4, 1, 0x1F0, 0, 4),
    "Exposed": Bits(0x1F2, 6, 1),
    "PreparedRevival": Bits(0x1F2, 7, 1, 0x1F3, 0, 1),
    "PreparedHealing": Bits(0x1F3, 2, 1, 0x1F3, 3, 1),
    "Memorizing": Bits(0x1F2, 4, 1),
}
PREPARED_HEALING_SHARE = Bits(0x1F3, 4, 2)
STAGES = {
    "Attack": Bits(0x1E2, 4, 4, 0x1E3, 0, 4),
    "Defense": Bits(0x1E3, 4, 4, 0x1E4, 0, 4),
    "Agility": Bits(0x1E4, 4, 4, 0x1E5, 0, 4),
    "Wisdom": Bits(0x1E5, 4, 4, 0x1E6, 0, 4),
}
HEADWIND = Bits(Battle.SIDE_FLAGS, 5, 1)
SEALED = Bits(Battle.SIDE_FLAGS, 3, 1)
INTERCEPTION = Bits(Battle.SIDE_GUARDS, 6, 1)

LOST_ACTIONS = {
    0x021BD164: "Paralysis", 0x021BD198: "Paralysis",
    0x021BD270: "Sleep", 0x021BD2A0: "Sleep",
    0x021BD3B0: "Confusion",
    0x021BD480: "Pinned", 0x021BD4B0: "Pinned",
    0x021BD5A4: "Stun", 0x021BD5C4: "Stun",
    0x021BD8DC: "SpellSeal", 0x021BD920: "SideSeal",
    0x021BD99C: "BreathSeal", 0x021BDA18: "DanceSeal",
    0x021BDA94: "NotEnoughMp",
}
MISSED_TARGETS = {
    0x021B4764: "Blindness", 0x021B47E4: "Blindness", 0x021B49D0: "Evaded",
}
CRITICAL_HITS = frozenset((0x021B4AB0, 0x021B4BB4))


def routine_name(address: int) -> str:
    try:
        return f"{Routine(address).name.lower()} ({address:#010x})"
    except ValueError:
        return f"{address:#010x}"
