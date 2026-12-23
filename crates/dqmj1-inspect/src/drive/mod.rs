mod battle;
mod catalog;
mod listing;
mod primitives;
mod roster;
mod scouting;
mod snapshot;
mod words;

use std::io::{BufRead, Read as _, Write};

use battle::Arena;
use catalog::Catalog;
use words::{Words, decode_hex, encode_hex};

pub use catalog::rom_section;

const MAX_REQUEST_LEN: u64 = 1 << 20;

pub fn serve<'r>(
    read: impl Fn(&str) -> Result<&'r [u8], String> + 'r,
    mut requests: impl BufRead,
    mut replies: impl Write,
) -> Result<(), String> {
    let mut catalog = Catalog::new(read)?;
    let mut arena = Arena::default();
    let mut line = String::new();
    loop {
        line.clear();
        let read = requests
            .by_ref()
            .take(MAX_REQUEST_LEN)
            .read_line(&mut line)
            .map_err(|error| format!("read error: {error}"))?;
        if read == 0 {
            return Ok(());
        }
        if !line.ends_with('\n') {
            if (read as u64) < MAX_REQUEST_LEN {
                return Err("the last request has no line end".to_owned());
            }
            return Err(format!(
                "request without an end within {MAX_REQUEST_LEN} bytes"
            ));
        }
        let reply = answer(line.trim_end(), &mut catalog, &mut arena)
            .unwrap_or_else(|error| format!("error: {error}"));
        writeln!(replies, "{reply}")
            .and_then(|()| replies.flush())
            .map_err(|error| format!("write error: {error}"))?;
    }
}

fn answer(request: &str, catalog: &mut Catalog<'_>, arena: &mut Arena) -> Result<String, String> {
    let (command, rest) = request.split_once(' ').unwrap_or((request, ""));
    let mut words = Words::new(rest);
    match command {
        "section" => catalog.section(rest).map(encode_hex),
        "table" => {
            let name = words.text("table")?;
            let bytes = decode_hex(words.text("bytes")?)?;
            words.end()?;
            catalog.replace(name, bytes).map(|()| "ok".to_owned())
        }
        "actions" => battle::supported_actions(catalog),
        "conditions" => Ok(battle::supported_conditions()),
        "verdicts" => arena.verdicts(words, catalog),
        "battle" => arena.start(rest),
        "seed" => arena.seed(words),
        "keep" => arena.keep(),
        "rewind" => arena.rewind(),
        "turn" => arena.turn(words, catalog),
        "events" => Ok(arena.events()),
        "choose" => arena.choose(words, catalog),
        "aim" => arena.aim(words, catalog),
        "score" => arena.score(words, catalog),
        "scout" => arena.scout(words, catalog),
        "share" => scouting::share(words),
        "roll" => scouting::roll(words),
        "draws" => primitives::draws(words),
        "save" => primitives::save_slot(words),
        "slot" => primitives::read_slot(words),
        "judge" => roster::judge(rest, &catalog.roster_rules()?),
        "range" => roster::range(words, &catalog.roster_rules()?),
        "skills" => catalog
            .skill_tables()
            .map(|(damage, tokugi)| listing::skills(damage, tokugi)),
        "itemrules" => catalog
            .item_tables()
            .map(|(rules, _)| listing::item_rules(rules)),
        "species" => Ok(listing::species(&catalog.roster_tables()?)),
        "enemies" => Ok(listing::enemies(&catalog.roster_tables()?)),
        "skillsets" => Ok(listing::skill_sets(&catalog.roster_tables()?)),
        "items" => Ok(listing::items(&catalog.roster_tables()?)),
        other => Err(format!("unknown request {other}")),
    }
}
