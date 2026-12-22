from harness.battle.rules import (
    ailments,
    blows,
    minds,
    powers,
    reactions,
    recovery,
    stages,
    turns,
)

DUE_TURNS = 72_891
RULES = {
    rule.name: rule
    for group in (ailments, stages, blows, powers, recovery, reactions, turns, minds)
    for rule in group.RULES
}
