from harness.battle.rules import (
    ailments,
    aims,
    blows,
    minds,
    powers,
    reactions,
    recovery,
    stages,
    turns,
)

DUE_TURNS = 84_284
RULES = {
    rule.name: rule
    for group in (ailments, stages, blows, powers, recovery, reactions, turns, minds, aims)
    for rule in group.RULES
}
