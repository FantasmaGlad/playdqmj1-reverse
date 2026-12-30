use crate::evidence::{BENCH, Fact, TABLE, at, judge, note};

const GAME: &str = "Lies between arm9 0x02000000 and arm9 0x02000040, both of the game. It reaches no register and no data of the kit.";
const SHARED: &str = "Lies between arm9 0x02000000 and arm9 0x02000040, both of the game. It reaches no register, and shares no data with a function that is not of the game, but the table at 0x02000080, which arm9 0x02000048 of the game reads too.";
const KIT: &str = "Lies between arm9 0x02000000 and arm9 0x02000040, both of the kit. It reaches nothing of the game.";
const NEITHER: &str = "Lies between arm9 0x02000000 and arm9 0x02000040, neither of the game. It reaches nothing of the game.";
const FREE: &str = "It names nothing.";
const UNSETTLED: &str = "Not the game. It names nothing. Whether it is the kit or a library linked with it is not established.";

#[track_caller]
fn expect(
    name: &str,
    (origin, evidence): (&str, &str),
    inside: Option<(&str, &str)>,
    expected: &str,
) {
    let around = if origin == "game" { BENCH } else { FREE };
    let known = |index, origin, evidence| {
        let address = at(index);
        (address, note(address, "function", origin, evidence))
    };
    let mut notes = vec![known(1, origin, evidence)];
    notes.extend([0, 8, 9].map(|index| known(index, origin, around)));
    notes.extend(inside.map(|(origin, evidence)| known(4, origin, evidence)));
    let read = [Fact::Uses(9, TABLE)];
    let found = judge(name, &read, &mut notes).map_err(|err| err.to_string());
    let found = found.unwrap_or_else(|reason| reason);
    assert!(
        found.contains(expected),
        "{name}: {expected} is not in {found}"
    );
}

#[test]
fn only_the_game_lies_between_two_functions_of_the_game() {
    let stranger = "note note_2000008: a function between them is not of the game";
    for (index, evidence) in [GAME, SHARED].into_iter().enumerate() {
        let judge = |name: &str, inside, expected| {
            let name = format!("inside-game-{index}-{name}");
            expect(&name, ("game", evidence), inside, expected);
        };
        judge("game", Some(("game", BENCH)), "accepted");
        judge("unnoted", None, "accepted");
        judge("sdk", Some(("sdk", FREE)), stranger);
        judge("library", Some(("library", FREE)), stranger);
        judge("unsettled", Some(("unknown", UNSETTLED)), stranger);
        judge("unknown", Some(("unknown", FREE)), stranger);
    }
}

#[test]
fn no_function_of_the_game_lies_between_two_of_the_kit() {
    let stranger = "note note_2000008: a function between them is of the game";
    for (index, evidence) in [KIT, NEITHER].into_iter().enumerate() {
        let judge = |name: &str, inside, expected| {
            let name = format!("inside-kit-{index}-{name}");
            expect(&name, ("sdk", evidence), inside, expected);
        };
        judge("sdk", Some(("sdk", FREE)), "accepted");
        judge("library", Some(("library", FREE)), "accepted");
        judge("unknown", Some(("unknown", FREE)), "accepted");
        judge("unnoted", None, "accepted");
        judge("game", Some(("game", BENCH)), stranger);
    }
}
