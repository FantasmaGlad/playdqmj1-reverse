from harness.battle.minds import CONDITIONS, REQUIRED_CONDITIONS, UNREACHED_CONDITIONS

IMPOSED = (
    "The player side is side 0, and neither side surprises the other.",
    "The choices of a turn run through the loop of the synced mode (0x02184EC0) in every mode. "
    "The solo loop (0x021850B0) also draws for surprise rounds, which are not played.",
    "The exchange of a synced turn (0x02184D6C), which draws twice, is not played.",
    "The second search of the target of skill 113 at the wits 3 and 4 compares a word of its stack "
    "that nothing sets (0x021F6368). The bench writes there the resistance of the foe, which its "
    "twin for skill 112 compares.",
    "An aim that finds nobody goes to slot 255 (0x021E25D4), outside of the fighters. The bench "
    "sends it to the first standing fighter of the side the skill aims at, as the core does, and "
    "counts it as no_target.",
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
    f"The score that {len(UNREACHED_CONDITIONS)} conditions of the artificial players change. The "
    "rule skill_scores never reaches them, since a skill that uses them is refused before. The "
    "bench battles compares their answers.",
    "The draws that the animations of a solo battle make between two draws of the rules. No "
    "animation runs, so a console draws other numbers after the first one.",
    "The failures other than a dodge and a blind miss. The game announces one text for a whole "
    "action, chosen by its skill (0x021B57F8), where the core gives a cause to each fighter.",
    "The stock of side 1 outside of the solo mode. A console only takes items from the bag of its "
    "own player (0x021BC930). Item 0 stands for an empty place, so its count is not read.",
    "The winner when both sides fall together in the modes 0x40 and 0x41, where each console "
    "settles the battle for itself (0x021ABBA4, 0x021AC4FC).",
)
COUNTED = (
    "endless counts the battles left at a turn the game never ends in the bench. They are part of "
    "the known gap.",
)
