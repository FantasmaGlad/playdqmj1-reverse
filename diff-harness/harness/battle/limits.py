from harness.battle.minds import CONDITIONS, REQUIRED_CONDITIONS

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
    "full at once, since the game waits for it to fill between two strikes. The fighters of side "
    "0 strike in the order the game drew, which the core is given.",
    "The conditions of the artificial players that the core does not know weigh nothing on either "
    f"side: all but {len(REQUIRED_CONDITIONS)} of the {CONDITIONS}, or fewer with a newer core. "
    f"Losing one of the {len(REQUIRED_CONDITIONS)} is a divergence.",
    "No fighter of side 0 acts twice in a scouting attempt.",
    "The skills that steal, 110 and 111, are not played by any fighter of a solo battle in the "
    "benches formulas and battles.",
    "The skill of the turn before (combatant +0x1A2) is written by the bench after each turn.",
    "Every fighter has an empty name and the species 0.",
    "The memory the bench does not load holds zero, as when a console starts: a network battle "
    "has no limit of turns and no banned skill (0x0208DEE4). The hardware divider (0x04000280) "
    "answers zero, and only the length of a vector of the scene reads it (0x0203EAC8).",
)
NOT_COMPARED = (
    "The draws that the animations of a solo battle make between two draws of the rules. No "
    "animation runs, so a console draws other numbers after the first one.",
    "The failures other than a dodge and a blind miss. The game announces one text for a whole "
    "action, chosen by its skill (0x021B57F8), where the core gives a cause to each fighter.",
    "The stock of side 1 outside of the solo mode. A console only takes items from the bag of its "
    "own player (0x021BC930). Item 0 stands for an empty place, so its count is not read.",
    "The winner when both sides fall together in the modes 0x40 and 0x41, where each console "
    "settles the battle for itself (0x021ABBA4, 0x021AC4FC).",
    "The two highest bounds of the wit. The levels 2, 3 and 4 allow the same conditions among "
    "those the core knows, so no score tells them apart.",
    "The choice of a foe in solo, which follows a script. Only the score of a skill is compared.",
)
COUNTED = (
    "lowest_wit_only counts the turns that conform only when every fighter picks its targets "
    "with the lowest wit. Each is a divergence of the known gap, frozen with the values of the "
    "game at its own wit and those of the core.",
    "no_target counts the turns where a fighter of a higher wit finds no foe or ally worth "
    "aiming at: the game then aims at slot 255 (0x021E25D4), outside of the fighters. They are "
    "compared with the lowest wit, which always finds a target, and are part of the known gap.",
    "choice_lowest_wit_only and choice_no_target count, in the same way, the choices of an "
    "artificial player whose target conforms only with the lowest wit.",
    "endless counts the battles left at a turn the game never ends in the bench: a released "
    "revival (244) whose target is veiled (69), or a side that falls in a turn with an item. "
    "Whether a console loops too is not settled.",
)
