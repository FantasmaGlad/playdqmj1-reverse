from harness.battle.campaign import ENDLESS
from harness.gaps import Flaw, Gap, Known

STRIKE = Flaw(
    "strike",
    "The core does not play the whole strike of a scouting attempt (0x021A81AC): the game draws "
    "more often and counts the weapon.",
)
ENDLESS_TURN = Flaw(
    ENDLESS,
    "The game never ends a turn in the bench, so the turn is not compared: a released revival "
    "(244) whose target is veiled (69), or a side that falls in a turn with an item. Whether a "
    "console loops too is not settled.",
)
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
BATTLES = Gap((ENDLESS_TURN,), {
    "endless": Known(3, "39a425e9f7e0282f"),
})
