use std::collections::{BTreeMap, BTreeSet};

use super::Refusals;
use super::citation::{Citation, cite};
use super::ledger::{Key, Ledger};
use super::notes::Note;
use super::proofs::{
    Proof, SHARED_ADDRESS, Side, TABLE_OF_THE_GAME, TABLE_OF_THE_KIT, prove, require,
};

const RUNTIME: &str = "Lies in the runtime library of the compiler, a closed range of the image. ";
const NOT_THE_GAME: &str = "Not the game. ";
const UNSETTLED: &str = " Whether it is the kit or a library linked with it is not established.";
const BENCH: &str = "The test bench compares it with the rules of the game: ";
const ENTRY: &str = "The table at @ holds it";
const WORD: u32 = 4;

#[derive(Debug, Default)]
pub struct Claims {
    pub words: Vec<(Key, Key)>,
    pub files: Vec<(Key, Key)>,
    pub texts: Vec<(Key, Key)>,
}

pub fn check(ledger: &Ledger<'_>, notes: &[Note], refusals: &mut Refusals) -> Claims {
    let mut claims = Claims::default();
    let mut entries = BTreeMap::new();
    let mut witnesses = BTreeMap::new();
    for note in notes {
        let own = (note.module, note.address);
        let mut refuse = |reason: &str| {
            refusals.add(note.module, format!("note {}: {reason}", note.id));
        };
        match judge(ledger, note, &mut claims) {
            Ok(places) => {
                let functions = places.into_iter();
                let functions = functions.filter(|place| ledger.function(*place).is_some());
                witnesses.insert(own, functions.collect::<Vec<Key>>());
            }
            Err(reason) => refuse(&reason),
        }
        match table_entry(ledger, note) {
            Ok(None) => {}
            Ok(Some(entry)) => {
                claims.words.push((entry, own));
                if entries.insert(entry, &note.id).is_some() {
                    refuse("another note names the same entry of the table");
                }
            }
            Err(reason) => refuse(&reason),
        }
    }
    for (module, address) in circular(witnesses) {
        let reason = format!("note on {address:#010x}: its evidence comes back to itself");
        refusals.add(module, reason);
    }
    claims
}

fn circular(mut witnesses: BTreeMap<Key, Vec<Key>>) -> BTreeSet<Key> {
    loop {
        let open: BTreeSet<Key> = witnesses.keys().copied().collect();
        witnesses.retain(|_, cited| cited.iter().any(|witness| open.contains(witness)));
        if witnesses.len() == open.len() {
            return open;
        }
    }
}

fn judge(ledger: &Ledger<'_>, note: &Note, claims: &mut Claims) -> Result<Vec<Key>, String> {
    let evidence = unframed(note)?;
    if let Some(bench) = evidence.strip_prefix(BENCH) {
        let named = note.bench.as_deref();
        let named = named.is_some_and(|name| bench == format!("{name}."));
        require(named, "its evidence and its bench differ")?;
        side(note, Side::Game)?;
        return Ok(Vec::new());
    }
    let Citation { sentence, places } = cite(evidence)?;
    let places = if sentence.starts_with("Reaches the ") {
        Vec::new()
    } else {
        let places = places.into_iter();
        let places = places.map(|place| ledger.resolve(note.module, place));
        places.collect::<Result<Vec<Key>, _>>()?
    };
    let own = (note.module, note.address);
    match (sentence.as_str(), places.as_slice()) {
        (TABLE_OF_THE_GAME | TABLE_OF_THE_KIT, [_, _, word]) => {
            claims.words.push((*word, own));
        }
        ("Names a file of the cartridge, whose name is at @.", [name]) => {
            claims.files.push((own, *name));
        }
        ("Names the kit or the library, text at @.", [text]) => claims.texts.push((own, *text)),
        _ => {}
    }
    let (found, proof) = prove(ledger, own, &sentence, &places);
    proof?;
    side(note, found)?;
    Ok(places)
}

fn unframed(note: &Note) -> Result<&str, &'static str> {
    let evidence = note.evidence.as_str();
    let unsettled = evidence
        .strip_prefix(NOT_THE_GAME)
        .and_then(|rest| rest.strip_suffix(UNSETTLED));
    require(
        unsettled.is_none() || note.origin == "unknown",
        "its evidence leaves the origin unknown",
    )?;
    let evidence = unsettled.unwrap_or(evidence);
    Ok(evidence.strip_prefix(RUNTIME).unwrap_or(evidence))
}

fn side(note: &Note, found: Side) -> Proof {
    let game = note.origin == "game";
    match found {
        Side::Game => require(game, "its evidence proves the game"),
        Side::Kit => require(note.origin == "sdk", "its evidence proves the kit"),
        Side::Outside => require(!game, "its evidence does not prove the game"),
        Side::Free => require(
            !game || note.kind != "function",
            "no known evidence proves the game",
        ),
    }
}

fn table_entry(ledger: &Ledger<'_>, note: &Note) -> Result<Option<Key>, String> {
    let cited = cite(&note.summary)?;
    let mut places = Vec::new();
    for place in &cited.places {
        let in_memory = ledger.is_in_memory(place.address);
        let found = in_memory.then(|| ledger.resolve(note.module, *place));
        places.push(found.transpose()?);
    }
    let Some((before, _)) = cited.sentence.split_once(ENTRY) else {
        return Ok(None);
    };
    let table = places.get(before.matches('@').count());
    let digits = before.split(|letter: char| !letter.is_ascii_digit());
    let number = digits
        .filter(|digits| !digits.is_empty())
        .map(str::parse::<u32>)
        .next();
    let (Some(Some(table)), Some(Ok(number))) = (table, number) else {
        return Err("its summary gives no number in the table".to_owned());
    };
    if !note.id.ends_with(&format!("_{number}")) {
        return Err(format!(
            "its summary gives the number {number}, its name another"
        ));
    }
    let entry = held_entry(ledger, *table, number)?;
    let own = (note.module, note.address);
    require(ledger.aims_at_one_function(entry.0, own), SHARED_ADDRESS)?;
    Ok(Some(entry))
}

fn held_entry(ledger: &Ledger<'_>, table: Key, number: u32) -> Result<Key, String> {
    if !ledger.starts_data(table) {
        return Err(format!("no table starts at {:#010x}", table.1));
    }
    number
        .checked_mul(WORD)
        .and_then(|offset| table.1.checked_add(offset))
        .map(|address| (table.0, address))
        .filter(|entry| ledger.holds_entry(table, *entry))
        .ok_or_else(|| format!("the table holds no entry {number}"))
}
