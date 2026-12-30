use crate::evidence::{BENCH, Fact, TABLE, at, judge, note};
use crate::support::TestResult;

const OF_THE_KIT: &str = "The table at 0x02000080, which arm9 0x02000018 of the kit reads, holds its address at 0x02000084.";
const FREE: &str = "It names nothing.";
const READ: Fact = Fact::Uses(3, TABLE);

fn own(origin: &str, evidence: &str) -> (u32, String) {
    (at(1), note(at(1), "function", origin, evidence))
}

fn reader(origin: &str, evidence: &str) -> (u32, String) {
    (at(3), note(at(3), "function", origin, evidence))
}

#[track_caller]
fn expect(name: &str, facts: &[Fact], notes: [(u32, String); 2], expected: &str) {
    let found = judge(name, facts, &mut Vec::from(notes)).map_err(|err| err.to_string());
    let found = found.unwrap_or_else(|reason| reason);
    assert!(
        found.contains(expected),
        "{name}: {expected} is not in {found}"
    );
}

#[test]
fn a_table_of_the_kit_is_read_by_the_kit() {
    let kit = || own("sdk", OF_THE_KIT);
    expect(
        "kit-table",
        &[READ],
        [kit(), reader("sdk", FREE)],
        "accepted",
    );
    expect(
        "kit-table-unread",
        &[],
        [kit(), reader("sdk", FREE)],
        "note note_2000008: the function it cites does not use it",
    );
    let unsettled = format!(
        "Not the game. {FREE} Whether it is the kit or a library linked with it is not established."
    );
    for (name, origin, evidence) in [
        ("kit-table-game", "game", BENCH),
        ("kit-table-library", "library", FREE),
        ("kit-table-unknown", "unknown", FREE),
        ("kit-table-unsettled", "unknown", unsettled.as_str()),
    ] {
        expect(
            name,
            &[READ],
            [kit(), reader(origin, evidence)],
            "note note_2000008: the function it cites is not of the kit",
        );
    }
}

#[test]
fn a_table_of_the_kit_holds_the_word() {
    for (name, word) in [
        ("kit-table-before", "0x02000078"),
        ("kit-table-odd", "0x02000082"),
        ("kit-table-next", "0x02000090"),
        ("kit-table-end", "0x020000a0"),
    ] {
        let evidence = OF_THE_KIT.replace("0x02000084", word);
        expect(
            name,
            &[READ],
            [own("sdk", &evidence), reader("sdk", FREE)],
            "note note_2000008: the table holds no such word",
        );
    }
}

#[test]
fn a_sentence_on_a_table_is_never_free() {
    let unfinished = OF_THE_KIT.trim_end_matches('.');
    let unsettled = format!(
        "Not the game. {unfinished} Whether it is the kit or a library linked with it is not established."
    );
    for (name, origin, evidence) in [
        ("kit-table-unfinished", "sdk", unfinished),
        ("kit-table-unfinished-library", "library", unfinished),
        ("kit-table-unfinished-unsettled", "unknown", &unsettled),
    ] {
        expect(
            name,
            &[READ],
            [own(origin, evidence), reader("sdk", FREE)],
            "note note_2000008: its evidence on a table is not a sentence that the check knows",
        );
    }
}

#[test]
fn a_table_of_the_kit_proves_the_kit_alone() {
    let unsettled = format!(
        "Not the game. {OF_THE_KIT} Whether it is the kit or a library linked with it is not established."
    );
    for (name, origin, evidence) in [
        ("kit-table-as-game", "game", OF_THE_KIT),
        ("kit-table-as-library", "library", OF_THE_KIT),
        ("kit-table-as-unknown", "unknown", OF_THE_KIT),
        ("kit-table-as-unsettled", "unknown", unsettled.as_str()),
    ] {
        expect(
            name,
            &[READ],
            [own(origin, evidence), reader("sdk", FREE)],
            "note note_2000008: its evidence proves the kit",
        );
    }
}

#[test]
fn two_tables_of_the_kit_never_prove_each_other() -> TestResult {
    let back = OF_THE_KIT.replace("0x02000018", "0x02000008");
    let facts = [READ, Fact::Uses(1, TABLE)];
    let mut ring = [own("sdk", OF_THE_KIT), reader("sdk", &back)];
    let found = judge("kit-table-ring", &facts, &mut ring)?;
    for index in [1, 3] {
        let expected = format!(
            "note on {:#010x}: its evidence comes back to itself",
            at(index)
        );
        assert!(found.contains(&expected), "{expected} is not in {found}");
    }
    Ok(())
}
