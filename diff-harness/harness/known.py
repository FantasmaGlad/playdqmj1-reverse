from harness.battle.campaign import ENDLESS
from harness.battle.match import CHOICE_LOWEST_WIT, CHOICE_NO_TARGET, LOWEST_WIT, NO_TARGET
from harness.gaps import Flaw, Gap, Known, freeze

STRIKE = Flaw(
    "strike",
    "The core does not play the whole strike of a scouting attempt (0x021A81AC): the game draws "
    "more often and counts the weapon.",
)
LAST_FALL = Flaw(
    "last_fall",
    "When both sides fall together in solo, the game gives the defeat to the player (0x021AC5DC) "
    "and the core a draw.",
)
DULL_TARGETS = Flaw(
    LOWEST_WIT,
    "The core picks every target with the lowest wit, where the game reads the column of the wit "
    "of the fighter in its three target tables (0x021E25D4).",
)
LOST_TARGET = Flaw(
    NO_TARGET,
    "A fighter of a higher wit finds no foe or ally worth aiming at and the game aims at slot 255 "
    "(0x021E25D4), outside of the fighters. The core aims at a fighter.",
)
DULL_CHOICES = Flaw(
    CHOICE_LOWEST_WIT,
    "The same column when an artificial player aims the skill it chose: at a higher wit the game "
    "aims at another fighter or draws another count of numbers.",
)
ENDLESS_TURN = Flaw(
    ENDLESS,
    "The game never ends a turn in the bench, so the turn is not compared: a released revival "
    "(244) whose target is veiled (69), or a side that falls in a turn with an item. Whether a "
    "console loops too is not settled.",
)
LOST_CHOICE = Flaw(CHOICE_NO_TARGET, "The same slot 255 when an artificial player aims its skill.")

FORMULAS = Gap((DULL_TARGETS,), {
    "skill lowest_wit_only": Known(153, "b8ec06d65b1e9aa9"),
})
SCOUTING = Gap((STRIKE,), {
    "armed chance": Known(261, "241937851712ee6d"),
    "armed solo": Known(285, "cda32fb8caf98006"),
    "armed succeeded": Known(8, "2c3072d69e4462f1"),
    "critical chance": Known(109, "4f5b08a9de8d3ced"),
    "critical solo": Known(118, "f604e0798cc2fed7"),
    "critical succeeded": Known(2, "ba066222ba7021f0"),
    "dodged chance": Known(110, "4b406bba16027567"),
    "dodged solo": Known(89, "ad85729382094048"),
    "dodged succeeded": Known(1, "337bd38126b5f596"),
    "group_weapon solo": Known(120, "82b09e510eff6e56"),
    "group_weapon succeeded": Known(2, "2e01f920446ea74c"),
    "metal_body chance": Known(120, "4e04096e22b00a8b"),
    "metal_body solo": Known(118, "adcb4f94d0b8a550"),
    "metal_body succeeded": Known(1, "2f57b985d1738982"),
    "ordinary chance": Known(108, "2756717aad37ce42"),
    "ordinary solo": Known(118, "67a1901a8416e080"),
    "ordinary succeeded": Known(2, "05a2d47f0b1be485"),
    "party chance": Known(117, "ca94f706314662ec"),
    "party solo": Known(120, "e37040ad287e7d12"),
    "party succeeded": Known(12, "4394d40e6441cd6b"),
    "random chance": Known(420, "9d14bf261c4ee97c"),
    "random solo": Known(926, "6b6abc3f89c6221d"),
    "random succeeded": Known(52, "ab10187984f8f177"),
    "random synced": Known(1287, "adfd415565e4a3b3"),
    "wounded chance": Known(108, "8dbeb01c2249564b"),
    "wounded solo": Known(118, "b4161ad057a7812b"),
    "wounded succeeded": Known(2, "f52635b03a281442"),
})
RULE_BOOK = Gap((DULL_TARGETS, LAST_FALL), {
    "last_fall winner": freeze(
        "last_fall:2 turn: winner: expected 1, got draw",
        "last_fall:16 turn: winner: expected 1, got draw",
    ),
    "side_effects lowest_wit_only": Known(2, "be260224ca17060b"),
    "stances lowest_wit_only": Known(44, "7af6114687c3066e"),
    "whole_turn lowest_wit_only": Known(160, "ebd89efc494ddf48"),
})
SCENES = Gap((DULL_TARGETS,), {
    "lowest_wit_only": Known(6, "0eeaa41db3fcf627"),
})
BATTLES = Gap((DULL_TARGETS, LOST_TARGET, DULL_CHOICES, LOST_CHOICE, ENDLESS_TURN), {
    "choice_lowest_wit_only": Known(5849, "2d7ce02ac5eda455"),
    "choice_no_target": Known(3, "8e34c1c59c0ba55d"),
    "endless": Known(3, "51bc2788b15e47bb"),
    "lowest_wit_only": Known(1709, "326a3d2617e67019"),
    "no_target": Known(29, "0c850688bfd04c33"),
})
