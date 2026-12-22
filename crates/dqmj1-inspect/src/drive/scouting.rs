use playdqmj1_core::sim::{ScoutOdds, eval_scout_contribution_bp, roll_scout_success};

use super::battle::generators;
use super::snapshot;
use super::words::Words;

pub fn share(mut words: Words<'_>) -> Result<String, String> {
    let damage = words.number("damage")?;
    let odds = ScoutOdds {
        rate: words.number("rate")?,
        owned_count: words.number("owned count")?,
        initial_hp: words.number("initial hp")?,
        hp: words.number("hp")?,
        max_hp: words.number("max hp")?,
        target_attack: words.number("target attack")?,
        scout_attack: words.number("scout attack")?,
    };
    words.end()?;
    let share = eval_scout_contribution_bp(damage, &odds);
    Ok(format!("share={share}"))
}

pub fn roll(mut words: Words<'_>) -> Result<String, String> {
    let chance = words.number("chance")?;
    let synced: u8 = words.number("synced")?;
    let mut prng = generators(&mut words)?;
    words.end()?;
    let result = roll_scout_success(chance, &mut prng, synced != 0);
    Ok(format!(
        "succeeded={} {}",
        u8::from(result.succeeded),
        snapshot::prng(&prng)
    ))
}
