IMPOSED = (
    "The orders are given by the bench, as a player would, so no fighter follows a tactic. One "
    "that does chooses again when it acts (0x021B379C) and may act twice (0x021B23A0).",
    "The player side is side 0, and neither side surprises the other.",
    "The choices of a turn run through the loop of the synced mode (0x02184EC0) in every mode. "
    "The solo loop (0x021850B0) also draws for surprise rounds, which are not played.",
    "The exchange of a synced turn (0x02184D6C), which draws twice, is not played.",
    "A group weapon aims at the first standing foe.",
    "The item of side 1 is ranked as in mode 0x01, the only mode where the game lets it act.",
    "A scouting attempt starts at its first strike, without its announcement, and its gauge is "
    "full at once, since the game waits for it to fill between two strikes.",
)
COUNTED = (
    "lowest_wit_only counts the turns that conform only when every fighter picks its targets "
    "with the lowest wit.",
    "no_target counts the turns where a fighter of a higher wit finds no foe or ally worth "
    "aiming at: the game then aims at slot 255 (0x021E25D4), outside of the fighters. They are "
    "compared with the lowest wit, which always finds a target.",
    "endless counts the battles left at a turn the game never ends in the bench: a released "
    "revival (244) whose target is veiled (69), or a side that falls in a turn with an item. "
    "Whether a console loops too is not settled.",
)
