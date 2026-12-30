use dqmj1_map::check::check;
use dqmj1_map::facts::Facts;
use dqmj1_map::image::Module;

use crate::check::{Sample, function, place, span};
use crate::support::{Scratch, TestResult};

const BASE: u32 = 0x0200_0000;
const FUNCTIONS: u32 = 16;
pub const TABLE: u32 = BASE + FUNCTIONS * 8;
const VARIABLE: u32 = TABLE + 16;
const UNIQUE: &str = "00000000000000000000000000000000000000000000000000000000000000ff";
pub const BENCH: &str = "The test bench compares it with the rules of the game: sample.";

#[derive(Clone, Copy)]
pub enum Fact {
    Calls(u32, u32),
    Uses(u32, u32),
    Writes(u32, u32),
    Points(u32, u32),
    Grows(u32),
    IsUnique(u32),
}

pub const fn at(index: u32) -> u32 {
    BASE + index * 8
}

pub fn note(address: u32, kind: &str, origin: &str, evidence: &str) -> String {
    let bench = if evidence == BENCH {
        ", \"bench\": \"sample\""
    } else {
        ""
    };
    format!(
        "{{\"address\": \"{address:#010x}\", \"id\": \"note_{address:x}\", \"kind\": \"{kind}\", \
         \"origin\": {{\"value\": \"{origin}\", \"evidence\": \"{evidence}\"}}, \
         \"summary\": \"A sample.\"{bench}}}"
    )
}

fn apply(facts: &mut Facts, fact: Fact) {
    let (Fact::Calls(index, _)
    | Fact::Uses(index, _)
    | Fact::Writes(index, _)
    | Fact::Points(index, _)
    | Fact::Grows(index)
    | Fact::IsUnique(index)) = fact;
    for function in &mut facts.functions {
        if function.span.address != at(index) {
            continue;
        }
        match fact {
            Fact::Calls(_, to) => function.calls.push(place(Module::Arm9, at(to))),
            Fact::Uses(_, address) => function.reads.push(place(Module::Arm9, address)),
            Fact::Writes(_, address) => function.writes.push(place(Module::Arm9, address)),
            Fact::Points(_, to) => function.reads.push(place(Module::Arm9, at(to))),
            Fact::Grows(_) => function.span.size = 16,
            Fact::IsUnique(_) => UNIQUE.clone_into(&mut function.signature),
        }
    }
    if matches!(fact, Fact::Grows(_)) {
        let next = at(index + 1);
        facts
            .functions
            .retain(|function| function.span.address != next);
    }
}

pub fn judge(name: &str, facts: &[Fact], notes: &mut [(u32, String)]) -> TestResult<String> {
    let mut sample = Sample::new();
    let arm9 = sample.first();
    arm9.image.size = FUNCTIONS * 8 + 32;
    arm9.functions = (0..FUNCTIONS).map(|index| function(at(index), 8)).collect();
    arm9.data = vec![span(TABLE, 16), span(VARIABLE, 16)];
    arm9.unattributed.clear();
    for fact in facts {
        apply(arm9, *fact);
    }
    notes.sort_unstable();
    let entries: Vec<&str> = notes.iter().map(|(_, note)| note.as_str()).collect();
    sample.annotate(Module::Arm9, &entries);
    let scratch = Scratch::new(name)?;
    sample.write(&scratch)?;
    Ok(match check(scratch.path()) {
        Ok(_) => "accepted".to_owned(),
        Err(reason) => reason.to_string(),
    })
}

struct Subject<'a> {
    address: u32,
    kind: &'a str,
    origin: &'a str,
    evidence: &'a str,
}

#[track_caller]
fn expect(name: &str, subject: &Subject<'_>, facts: &[Fact], outsiders: &[u32], expected: &str) {
    let Subject {
        address,
        kind,
        origin,
        evidence,
    } = subject;
    let mut notes = vec![(*address, note(*address, kind, origin, evidence))];
    for index in [0, 3, 8, 9, 13, 14] {
        let known = if outsiders.contains(&index) {
            note(at(index), "function", "sdk", "It names nothing.")
        } else {
            note(at(index), "function", "game", BENCH)
        };
        notes.push((at(index), known));
    }
    let found = judge(name, facts, &mut notes).map_err(|err| err.to_string());
    let found = found.unwrap_or_else(|reason| reason);
    assert!(
        found.contains(expected),
        "{name}: {expected} is not in {found}"
    );
}

const fn game(evidence: &str) -> Subject<'_> {
    Subject {
        address: at(1),
        kind: "function",
        origin: "game",
        evidence,
    }
}

const fn sdk(evidence: &str) -> Subject<'_> {
    Subject {
        address: at(1),
        kind: "function",
        origin: "sdk",
        evidence,
    }
}

#[test]
fn a_call_proves_the_game_when_the_map_holds_it() {
    let subject = game("Calls arm9 0x02000018, a function of the game.");
    let call = Fact::Calls(1, 3);
    expect("calls", &subject, &[call], &[], "accepted");
    expect("no-call", &subject, &[], &[], "the map has no such call");
    expect(
        "calls-the-kit",
        &subject,
        &[call],
        &[3],
        "note note_2000008: the function it cites is not of the game",
    );
    let inside = game("Calls arm9 0x0200001a, a function of the game.");
    expect(
        "inside",
        &inside,
        &[call],
        &[],
        "it cites 0x0200001a: inside a function",
    );
    let nowhere = game("Calls 0x09000000, a function of the game.");
    expect(
        "nowhere",
        &nowhere,
        &[call],
        &[],
        "it cites 0x09000000: no module holds it",
    );
    let shared = game("Calls 0x02100000, a function of the game.");
    expect("shared", &shared, &[], &[], "several modules hold it");
}

#[test]
fn a_variable_proves_the_game_when_only_the_game_reaches_it() {
    let subject =
        game("Uses the variable at 0x02000090, as arm9 0x02000018 does, a function of the game.");
    let (own, witness) = (Fact::Uses(1, VARIABLE), Fact::Uses(3, VARIABLE));
    let stranger = "a function that is not of the game reaches the data";
    expect("variable", &subject, &[own, witness], &[], "accepted");
    expect(
        "variable-unused",
        &subject,
        &[witness],
        &[],
        "note note_2000008: it does not use the data",
    );
    expect(
        "variable-alone",
        &subject,
        &[own],
        &[],
        "the function it cites does not use it",
    );
    expect(
        "variable-of-the-kit",
        &subject,
        &[own, witness],
        &[3],
        "note note_2000008: the function it cites is not of the game",
    );
    let unnoted = Fact::Uses(5, VARIABLE);
    expect(
        "variable-unnoted",
        &subject,
        &[own, witness, unnoted],
        &[],
        stranger,
    );
    let writer = Fact::Writes(5, VARIABLE);
    expect(
        "variable-writer",
        &subject,
        &[own, witness, writer],
        &[],
        stranger,
    );
    let written = [Fact::Writes(1, VARIABLE), Fact::Writes(3, VARIABLE)];
    expect("variable-written", &subject, &written, &[], "accepted");
    let data = game(
        "Uses the data at 0x02000090, among those of the game, which no function of the kit reaches.",
    );
    expect("data", &data, &[own], &[], "accepted");
    expect("data-unused", &data, &[], &[], "it does not use the data");
    expect("data-unnoted", &data, &[own, unnoted], &[], stranger);
}

#[test]
fn an_address_is_cited_whole_and_after_its_module() {
    let long = sdk("It reads 0x020000180.");
    let reason = "it cites 0x020000180, which is no address";
    expect("long", &long, &[], &[], reason);
    let odd = sdk("It reads 0x0200000g.");
    expect("odd", &odd, &[], &[], "0x0200000g, which is no address");
    let short = sdk("It reads 0x10c bytes.");
    expect("short", &short, &[], &[], "accepted");
    let glued = sdk("It follows myoverlay0 0x02100000.");
    expect("glued", &glued, &[], &[], "several modules hold it");
    let named = sdk("It follows overlay0 0x02100000.");
    expect("named", &named, &[], &[], "accepted");
}

#[test]
fn a_table_or_a_pointer_of_the_game_proves_the_game() {
    let table = game(
        "The table at 0x02000080, which arm9 0x02000018 of the game reads, holds its address at 0x02000084.",
    );
    let read = Fact::Uses(3, TABLE);
    expect("table", &table, &[read], &[], "accepted");
    expect(
        "table-unread",
        &table,
        &[],
        &[],
        "the function it cites does not use it",
    );
    for (name, word) in [
        ("table-code", "0x02000078"),
        ("table-odd", "0x02000082"),
        ("table-next", "0x02000090"),
        ("table-end", "0x020000a0"),
    ] {
        let evidence = table.evidence.replace("0x02000084", word);
        let subject = game(&evidence);
        expect(name, &subject, &[read], &[], "the table holds no such word");
    }
    let pointer = game("arm9 0x02000018, a function of the game, takes its address.");
    expect("pointer", &pointer, &[Fact::Points(3, 1)], &[], "accepted");
    expect("no-pointer", &pointer, &[], &[], "does not use it");
    let file = game("Names a file of the cartridge, whose name is at 0x02000080.");
    expect("file", &file, &[Fact::Uses(1, TABLE)], &[], "accepted");
    expect("no-file", &file, &[], &[], "it does not use the data");
}

#[test]
fn a_neighbour_of_the_game_shares_nothing_with_the_kit() {
    let near = "Lies between arm9 0x02000000 and arm9 0x02000040, both of the game. It reaches no register and no data of the kit.";
    let subject = game(near);
    let stranger = "a function that is not of the game reaches the data";
    let apart = "it does not lie between them, seven functions apart at most";
    expect("near", &subject, &[], &[], "accepted");
    expect(
        "near-the-kit",
        &subject,
        &[],
        &[8],
        "the functions it cites are not both of the game",
    );
    let far = near.replace("0x02000040", "0x02000048");
    expect("far", &game(&far), &[], &[], apart);
    let beside = near.replace("arm9 0x02000000", "arm9 0x02000018");
    expect("beside", &game(&beside), &[], &[], apart);
    let own = Fact::Uses(1, TABLE);
    expect("near-own", &subject, &[own], &[], "accepted");
    let unnoted = Fact::Uses(5, TABLE);
    expect("near-unnoted", &subject, &[own, unnoted], &[], stranger);
    let grown = [Fact::Grows(1), Fact::Uses(1, TABLE)];
    let twin = "the image holds the same body elsewhere";
    expect("near-twin", &subject, &grown, &[], twin);
    let unique = [Fact::Grows(1), Fact::IsUnique(1)];
    expect("near-unique", &subject, &unique, &[], "accepted");
    let shared = game(
        "Lies between arm9 0x02000000 and arm9 0x02000040, both of the game. It reaches no register, and shares no data with a function that is not of the game, but the table at 0x02000080, which arm9 0x02000018 of the game reads too.",
    );
    let read = Fact::Uses(3, TABLE);
    expect(
        "shared-table",
        &shared,
        &[own, unnoted, read],
        &[],
        "accepted",
    );
    expect(
        "shared-alone",
        &shared,
        &[own, unnoted],
        &[],
        "the function it cites does not use it",
    );
    let more = [
        own,
        unnoted,
        read,
        Fact::Uses(1, VARIABLE),
        Fact::Uses(5, VARIABLE),
    ];
    expect("shared-more", &shared, &more, &[], stranger);
}

#[test]
fn a_function_of_the_kit_reaches_nothing_of_the_game() {
    let called = sdk("arm9 0x02000018 calls it, and no function of the kit calls the game.");
    expect("called", &called, &[Fact::Calls(3, 1)], &[3], "accepted");
    expect("uncalled", &called, &[], &[3], "the map has no such call");
    let witness = "the function it cites may be of the game";
    expect(
        "called-by-game",
        &called,
        &[Fact::Calls(3, 1)],
        &[],
        witness,
    );
    let mut notes = [
        (at(1), note(at(1), "function", "sdk", called.evidence)),
        (
            at(3),
            note(at(3), "function", "unknown", "It names nothing."),
        ),
    ];
    let unknown = judge("called-by-unknown", &[Fact::Calls(3, 1)], &mut notes);
    let unknown = unknown.unwrap_or_else(|err| err.to_string());
    assert!(unknown.contains(witness), "{unknown}");
    let variable = sdk(
        "Uses the variable at 0x02000090, as arm9 0x02000018 of the kit does. No function of the game reaches it.",
    );
    let both = [Fact::Uses(1, VARIABLE), Fact::Uses(3, VARIABLE)];
    expect("kit-variable", &variable, &both, &[3], "accepted");
    expect("kit-variable-game", &variable, &both, &[], witness);
    expect(
        "kit-variable-alone",
        &variable,
        &both[1..],
        &[3],
        "the two functions do not use the data",
    );
    let shared = [both[0], both[1], Fact::Uses(8, VARIABLE)];
    expect(
        "kit-variable-shared",
        &variable,
        &shared,
        &[3],
        "a function of the game reaches the data",
    );
    let near = sdk(
        "Lies between arm9 0x02000000 and arm9 0x02000068, both of the kit. It reaches nothing of the game.",
    );
    let around = [0, 3, 8, 9, 13];
    expect("kit-near", &near, &[], &around, "accepted");
    expect("kit-near-game", &near, &[], &[0], witness);
    let far = near.evidence.replace("0x02000068", "0x02000070");
    expect(
        "kit-far",
        &sdk(&far),
        &[],
        &[0, 14],
        "it does not lie between them, twelve functions apart at most",
    );
    let shared = [Fact::Uses(1, TABLE), Fact::Uses(14, TABLE)];
    let reaches = "it reaches data of the game";
    expect("kit-near-shared", &near, &shared, &around, reaches);
    let register = sdk(
        "Reaches the register 0x04000208. It calls no function of the game and reaches none of its data.",
    );
    expect("register", &register, &[], &[], "accepted");
    expect("register-shared", &register, &shared, &[], reaches);
    let text = sdk("Names the kit or the library, text at 0x02000080.");
    expect("text", &text, &[Fact::Uses(1, TABLE)], &[], "accepted");
    expect("no-text", &text, &[], &[], "it does not use the data");
}

#[test]
fn an_origin_and_its_evidence_agree() {
    let bare = "no known evidence proves the game";
    expect("bare", &game("It looks like the game."), &[], &[], bare);
    expect("free", &sdk("It looks like the kit."), &[], &[], "accepted");
    expect(
        "game-of-the-kit",
        &sdk(BENCH),
        &[],
        &[],
        "its evidence proves the game",
    );
    let register = "Reaches the register 0x04000208. It calls no function of the game and reaches none of its data.";
    expect(
        "kit-of-the-game",
        &game(register),
        &[],
        &[],
        "its evidence does not prove the game",
    );
    let unsettled = format!(
        "Not the game. {register} Whether it is the kit or a library linked with it is not established."
    );
    expect(
        "unsettled-sdk",
        &sdk(&unsettled),
        &[],
        &[],
        "its evidence leaves the origin unknown",
    );
    let unsettled = Subject {
        origin: "unknown",
        ..sdk(&unsettled)
    };
    expect("unsettled", &unsettled, &[], &[], "accepted");
    let other = game("The test bench compares it with the rules of the game: another.");
    expect(
        "bench",
        &other,
        &[],
        &[],
        "its evidence and its bench differ",
    );
}

#[test]
fn two_notes_never_prove_each_other() -> TestResult {
    let cites = |own: u32, other: u32, origin: &str| {
        let evidence = if origin == "game" {
            format!(
                "Uses the variable at 0x02000090, as arm9 {:#010x} does, a function of the game.",
                at(other)
            )
        } else {
            format!(
                "Uses the variable at 0x02000090, as arm9 {:#010x} of the kit does. No function of the game reaches it.",
                at(other)
            )
        };
        (at(own), note(at(own), "function", origin, &evidence))
    };
    let facts = [1, 2, 3].map(|index| Fact::Uses(index, VARIABLE));
    for origin in ["game", "sdk"] {
        let mut ring = [
            cites(1, 2, origin),
            cites(2, 3, origin),
            cites(3, 1, origin),
        ];
        let found = judge(&format!("ring-{origin}"), &facts, &mut ring)?;
        for index in 1..4 {
            let expected = format!(
                "note on {:#010x}: its evidence comes back to itself",
                at(index)
            );
            assert!(found.contains(&expected), "{expected} is not in {found}");
        }
        let (_, known) = &mut ring[2];
        *known = if origin == "game" {
            note(at(3), "function", origin, BENCH)
        } else {
            note(at(3), "function", origin, "It names nothing.")
        };
        let found = judge(&format!("chain-{origin}"), &facts, &mut ring)?;
        assert_eq!(found, "accepted");
    }
    Ok(())
}

#[test]
fn a_variable_of_the_game_is_reached_by_the_game_alone() {
    let subject = |evidence, origin| Subject {
        address: VARIABLE,
        kind: "variable",
        origin,
        evidence,
    };
    let game = subject(
        "arm9 0x02000018, a function of the game, reaches it, and no function of the kit does.",
        "game",
    );
    let read = Fact::Uses(3, VARIABLE);
    let stranger = "a function that is not of the game reaches the data";
    expect("kept", &game, &[read], &[], "accepted");
    expect("kept-unread", &game, &[], &[], "does not use it");
    let unnoted = [read, Fact::Uses(5, VARIABLE)];
    expect("kept-unnoted", &game, &unnoted, &[], stranger);
    let among = subject(
        "Lies among the data of the game, which no function of the kit reaches.",
        "game",
    );
    expect("among", &among, &[], &[], "accepted");
    expect("among-unnoted", &among, &unnoted[1..], &[], stranger);
    let kit = subject("arm9 0x02000018, not of the game, reaches it.", "sdk");
    expect("kit-reaches", &kit, &[read], &[3], "accepted");
    expect("kit-unread", &kit, &[], &[3], "does not use it");
    expect("kit-is-game", &kit, &[read], &[], "may be of the game");
}

fn entry(number: &str, named: &str, table: &str) -> String {
    note(at(1), "function", "game", BENCH)
        .replace("note_2000008", &format!("condition_{named}"))
        .replace(
            "A sample.",
            &format!("Condition {number}, and 7. The table at {table} holds it, and it runs."),
        )
}

#[test]
fn a_numbered_name_is_an_entry_of_its_table() -> TestResult {
    let second = entry("2", "2", "0x02000080")
        .replace("0x02000008", "0x02000010")
        .replace("condition_2", "other_2");
    for (name, notes, expected) in [
        ("entry", vec![entry("2", "2", "0x02000080")], "accepted"),
        (
            "entry-shifted",
            vec![entry("2", "3", "0x02000080")],
            "note condition_3: its summary gives the number 2, its name another",
        ),
        (
            "entry-outside",
            vec![entry("8", "8", "0x02000080")],
            "the table holds no entry 8",
        ),
        (
            "entry-of-the-next-table",
            vec![entry("4", "4", "0x02000080")],
            "note condition_4: the table holds no entry 4",
        ),
        (
            "entry-of-a-shifted-table",
            vec![entry("1", "1", "0x02000084")],
            "note condition_1: no table starts at 0x02000084",
        ),
        (
            "entry-huge",
            vec![entry("4000000000", "4000000000", "0x02000080")],
            "the table holds no entry 4000000000",
        ),
        (
            "entry-too-large",
            vec![entry("99999999999", "99999999999", "0x02000080")],
            "its summary gives no number in the table",
        ),
        (
            "entry-nowhere",
            vec![entry("2", "2", "0x09000000")],
            "its summary gives no number in the table",
        ),
        (
            "entry-twice",
            vec![entry("2", "2", "0x02000080"), second],
            "note other_2: another note names the same entry of the table",
        ),
    ] {
        let mut notes: Vec<(u32, String)> = (1..).map(at).zip(notes).collect();
        let found = judge(name, &[], &mut notes)?;
        assert!(found.contains(expected), "{expected} is not in {found}");
    }
    Ok(())
}
