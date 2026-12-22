use playdqmj1_core::save::{SaveSlot, compute_slot_checksum};
use playdqmj1_core::sim::{AnsiLcg, BattlePrng, PrngState};

use super::words::{Words, decode_hex, encode_hex};

const MAX_DRAWS: usize = 4_096;

pub fn draws(mut words: Words<'_>) -> Result<String, String> {
    let kind = words.text("generator")?;
    let [counter, value] = words.numbers("seed")?;
    let count: usize = words.number("count")?;
    words.end()?;
    if count > MAX_DRAWS {
        return Err(format!("{count} draws, at most {MAX_DRAWS}"));
    }
    let (seed, idle) = (PrngState::new(counter, value), PrngState::default());
    let mut battle = if kind == "synced" {
        BattlePrng::new(idle, seed)
    } else {
        BattlePrng::new(seed, idle)
    };
    let mut ansi = AnsiLcg::new(value);
    let mut game = seed;
    let mut drawn = Vec::with_capacity(count);
    for _ in 0..count {
        drawn.push(match kind {
            "game" => game.next_u32(),
            "solo" => battle.next_u32(false),
            "synced" => battle.next_u32(true),
            "ansi" => u32::from(ansi.next_u16()),
            other => return Err(format!("unknown generator {other}")),
        });
    }
    let shown: Vec<String> = drawn.iter().map(u32::to_string).collect();
    Ok(shown.join(" "))
}

pub fn save_slot(mut words: Words<'_>) -> Result<String, String> {
    let play_time_bits = words.number("play time")?;
    let payload = decode_hex(words.text("payload")?)?;
    words.end()?;
    let mut slot = SaveSlot::empty();
    slot.header.play_time_bits = play_time_bits;
    slot.payload
        .get_mut(..payload.len())
        .ok_or("payload longer than a save slot")?
        .copy_from_slice(&payload);
    slot.refresh_checksum();
    let bytes = slot.to_bytes().map_err(|error| error.to_string())?;
    Ok(encode_hex(&bytes))
}

pub fn read_slot(mut words: Words<'_>) -> Result<String, String> {
    let bytes = decode_hex(words.text("slot")?)?;
    words.end()?;
    let checksum = compute_slot_checksum(&bytes).ok_or("slot shorter than its checksum range")?;
    let accepted = u8::from(SaveSlot::parse(&bytes).is_ok());
    Ok(format!("checksum={checksum} accepted={accepted}"))
}
