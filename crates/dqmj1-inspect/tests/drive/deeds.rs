use crate::arena::{SCRIPT, Sections, converse_with, field, sections, tiers, with_skill};

const COUNTER: usize = 1;
const SLEEP: usize = 2;
const SACRIFICE: usize = 3;
const PRIORITY: u32 = 1 << 4;
const CRITICAL: u32 = 1 << 5;
const NEEDS_SIGHT: u32 = 1 << 8;
const DODGED: u32 = 1 << 9;
const COUNTERED: u32 = 1 << 23;
const RIPOSTED: u32 = 1 << 24;
const CRITICAL_MASTER: u32 = 1 << 4;
const RIPOSTE: u32 = 1 << 9;

fn table(attack_flags: u32) -> Sections {
    let mut sections = sections();
    with_skill(&mut sections, 0, 0, 2, attack_flags);
    with_skill(&mut sections, COUNTER, 142, 0, PRIORITY);
    with_skill(&mut sections, SLEEP, 58, 2, PRIORITY);
    with_skill(&mut sections, SACRIFICE, 28, 2, 0);
    with_skill(&mut sections, 218, 1, 0, 0);
    with_skill(&mut sections, 220, 177, 0, 0);
    sections
}

fn fighter(side: u8, hp: u16, agility: u16, traits: u32) -> String {
    let tiers = tiers(0);
    format!("fighter {side} 20 {hp} 200 200 100 {agility} 200 5 0 {traits} {SCRIPT} {tiers} 1 2 3")
}

fn play(sections: &Sections, fighters: &[String; 2], turn: &str) -> Result<Vec<String>, String> {
    let [own, foe] = fighters;
    let mut turns = Vec::new();
    for seed in 0..64 {
        let battle = format!("battle 2 {seed} 99 {seed} 99;{own};{foe};item 0 0 2;item 1 0 1");
        let mut replies = converse_with(sections, &[&battle, turn])?;
        turns.push(replies.remove(1));
    }
    Ok(turns)
}

fn told<'r>(turns: &'r [String], name: &str) -> Vec<&'r str> {
    turns
        .iter()
        .filter_map(|turn| field(turn, name))
        .filter(|told| !told.is_empty())
        .collect()
}

fn losses(turn: &str) -> Option<[u16; 2]> {
    let left = |name| field(turn, name)?.parse::<u16>().ok();
    Some([900 - left("0.hp")?, 900 - left("4.hp")?])
}

#[test]
fn a_riposte_is_an_amount_of_the_turn() -> Result<(), String> {
    let fighters = [fighter(0, 900, 100, 0), fighter(1, 900, 100, RIPOSTE)];
    for turn in play(
        &table(RIPOSTED),
        &fighters,
        "turn 0 4 skill 0 4 4 skill 220",
    )? {
        let [own, foe] = losses(&turn).ok_or("hp")?;
        assert!(own > 0);
        assert_eq!(
            field(&turn, "amounts"),
            Some(format!("-{foe},-{own}").as_str())
        );
    }
    Ok(())
}

#[test]
fn a_reflected_blow_is_an_amount_of_the_turn() -> Result<(), String> {
    let fighters = [fighter(0, 900, 100, 0), fighter(1, 900, 100, 0)];
    for turn in play(&table(COUNTERED), &fighters, "turn 0 4 skill 0 4 4 skill 1")? {
        let [own, foe] = losses(&turn).ok_or("hp")?;
        assert!(own > 0 && foe == 0, "{turn}");
        assert_eq!(field(&turn, "amounts"), Some(format!("-{own}").as_str()));
        assert_eq!(field(&turn, "criticals"), Some(""));
    }
    Ok(())
}

#[test]
fn a_critical_hit_names_its_striker() -> Result<(), String> {
    let sharp = fighter(0, 900, 100, CRITICAL_MASTER);
    let fighters = [sharp, fighter(1, 900, 100, 0)];
    let turns = play(
        &table(CRITICAL),
        &fighters,
        "turn 0 4 skill 0 4 4 skill 220",
    )?;
    let struck = told(&turns, "criticals");
    assert!(!struck.is_empty() && struck.len() < turns.len());
    assert!(struck.iter().all(|slot| *slot == "0"));
    Ok(())
}

#[test]
fn a_dodge_and_a_blind_blow_name_their_target() -> Result<(), String> {
    let fighters = [fighter(0, 900, 0, 0), fighter(1, 900, 999, 0)];
    let turns = play(&table(DODGED), &fighters, "turn 0 4 skill 0 4 4 skill 220")?;
    let missed = told(&turns, "missed");
    assert!(!missed.is_empty() && missed.len() < turns.len());
    assert!(missed.iter().all(|one| *one == "4:Evaded"));

    let mut blinding = table(NEEDS_SIGHT);
    with_skill(&mut blinding, SLEEP, 57, 2, PRIORITY);
    let turns = play(&blinding, &fighters, "turn 0 4 skill 0 4 0 skill 2")?;
    assert!(told(&turns, "missed").contains(&"4:Blindness"));
    Ok(())
}

#[test]
fn a_lost_action_names_its_actor_and_its_cause() -> Result<(), String> {
    let fighters = [fighter(0, 900, 100, 0), fighter(1, 900, 100, 0)];
    let turns = play(&table(0), &fighters, "turn 0 4 skill 0 4 0 skill 2")?;
    let lost = told(&turns, "lost");
    assert!(lost.contains(&"0:Sleep"));
    assert!(lost.iter().all(|one| *one == "0:Sleep"));
    Ok(())
}

#[test]
fn the_winner_is_told_when_a_side_has_fallen() -> Result<(), String> {
    let (weak, strong) = (
        |side| fighter(side, 1, 100, 0),
        |side| fighter(side, 900, 100, 0),
    );
    for (own, foe, turn, winner) in [
        (strong(0), weak(1), "turn 0 4 skill 0 4 4 skill 220", "0"),
        (weak(0), strong(1), "turn 0 0 skill 220 4 0 skill 0", "1"),
        (
            strong(0),
            strong(1),
            "turn 0 4 skill 0 4 4 skill 220",
            "none",
        ),
    ] {
        for played in play(&table(0), &[own, foe], turn)? {
            assert_eq!(field(&played, "winner"), Some(winner));
        }
    }
    let fighters = [strong(0), weak(1)];
    let turns = play(&table(0), &fighters, "turn 0 4 skill 3 4 4 skill 220")?;
    assert!(told(&turns, "winner").contains(&"draw"));
    Ok(())
}

#[test]
fn the_stock_of_each_side_is_told() -> Result<(), String> {
    let mut sections = table(0);
    if let Some(items) = sections.get_mut("ItemTbl.bin") {
        items[8 + 1] = 100;
    }
    if let Some(rules) = sections.get_mut("DamageItemTbl.bin") {
        rules[0] = 191;
    }
    let fighters = [fighter(0, 900, 100, 0), fighter(1, 900, 100, 0)];
    let idle = "turn 0 0 skill 220 4 4 skill 220";
    for (order, own, foe) in [
        ("", "0x2", "0x1"),
        (" 3 0 item 0", "0x1", "0x1"),
        (" 7 4 item 0", "0x2", ""),
    ] {
        for turn in play(&sections, &fighters, &format!("{idle}{order}"))? {
            assert_eq!(field(&turn, "stock0"), Some(own), "{order}");
            assert_eq!(field(&turn, "stock1"), Some(foe), "{order}");
        }
    }
    Ok(())
}
