use std::collections::HashMap;
use std::io::Cursor;

use dqmj1_inspect::drive::serve;

const SKILL_COUNT: usize = 256;
const UNUSED_FORMULA: u8 = 250;
const FIGHTER: &str = "20 400 200 200 100 100 200 5 0 0";
const TIERS: &str = "1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1";

fn rules(count: usize) -> Vec<u8> {
    let mut table = vec![0; count * 8];
    for record in table.as_chunks_mut::<8>().0.iter_mut().skip(1) {
        record[0] = UNUSED_FORMULA;
    }
    table
}

fn tokugi() -> Vec<u8> {
    let mut table = vec![0; SKILL_COUNT * 40];
    table[5] = 2;
    table[32..34].fill(u8::MAX);
    table
}

fn sections() -> HashMap<&'static str, Vec<u8>> {
    let mut items = b"ITEM\x01\0\0\0".to_vec();
    items.resize(8 + 92, 0);
    HashMap::from([
        ("DamageTbl.bin", rules(SKILL_COUNT)),
        ("TokugiDataTbl.bin", tokugi()),
        ("DamageItemTbl.bin", rules(1)),
        ("ItemTbl.bin", items),
        ("AI_ActionTBL.bin", vec![0; 256]),
        ("AI_CorrectTbl.bin", vec![0; 2_048]),
        ("AI_IntelTBL.bin", vec![0; 2_560]),
        ("AI_PatternTbl.bin", vec![0xFF; 240]),
        ("AI_TargetSelectAllyTbl.bin", vec![0; 1_280]),
        ("AI_TargetSelectEnemyTbl.bin", vec![0; 768]),
        ("AI_TargetSelectItemTbl.bin", vec![0; 32]),
        ("arm9", vec![0xAB, 0xCD]),
    ])
}

fn converse(requests: &[&str]) -> Result<Vec<String>, String> {
    let sections = sections();
    let mut replies = Vec::new();
    let text = requests.iter().map(|line| format!("{line}\n"));
    serve(
        |name| {
            let section = sections.get(name).map(Vec::as_slice);
            section.ok_or_else(|| format!("no section {name}"))
        },
        Cursor::new(text.collect::<String>()),
        &mut replies,
    )?;
    let replies = String::from_utf8(replies).map_err(|error| error.to_string())?;
    Ok(replies.lines().map(str::to_owned).collect())
}

fn duel(mode: u8) -> String {
    format!(
        "battle {mode} 7 99 5 77;fighter 0 {FIGHTER} {TIERS};fighter 1 {FIGHTER} {TIERS};item 0 0 1"
    )
}

fn field<'r>(reply: &'r str, name: &str) -> Option<&'r str> {
    let mut words = reply.split(' ').filter_map(|word| word.split_once('='));
    words
        .find(|(known, _)| *known == name)
        .map(|(_, value)| value)
}

#[test]
fn a_turn_reports_every_fighter_and_both_generators() -> Result<(), String> {
    let replies = converse(&[&duel(2), "turn 0 4 skill 0", "events"])?;
    assert_eq!(replies[0], "ok");
    let turn = replies[1].as_str();
    assert_eq!(field(turn, "0.hp"), Some("400"));
    let left: u16 = field(turn, "4.hp")
        .and_then(|hp| hp.parse().ok())
        .ok_or("4.hp")?;
    assert!(left < 400);
    assert_eq!(
        field(turn, "amounts"),
        Some(format!("-{}", 400 - left).as_str())
    );
    assert_eq!(field(turn, "4.Poison"), Some("0:0"));
    assert_eq!(field(turn, "4.Defense"), Some("0:0"));
    assert_eq!(field(turn, "side1.interceptor"), Some("none"));
    assert_eq!(field(turn, "synced"), Some("5:77"));
    assert_ne!(field(turn, "solo"), Some("7:99"));
    assert_eq!(field(turn, "5.hp"), None);
    assert!(replies[2].contains("Damaged"));
    Ok(())
}

#[test]
fn a_network_battle_draws_from_the_synced_generator() -> Result<(), String> {
    let replies = converse(&[&duel(0x80), "turn 0 4 skill 0"])?;
    assert_eq!(field(&replies[1], "solo"), Some("7:99"));
    assert_ne!(field(&replies[1], "synced"), Some("5:77"));
    Ok(())
}

#[test]
fn a_kept_battle_replays_the_same_turn() -> Result<(), String> {
    let turn = "turn 0 4 skill 0";
    let replies = converse(&[
        &duel(0),
        "keep",
        turn,
        "rewind",
        turn,
        "rewind",
        "seed 1 2 3 4",
        turn,
    ])?;
    assert_eq!(replies[2], replies[4]);
    assert_ne!(replies[2], replies[7]);
    Ok(())
}

#[test]
fn a_faulty_request_is_answered_and_the_next_one_served() -> Result<(), String> {
    for (request, reply) in [
        ("dance", "error: unknown request dance"),
        ("turn 0 4 skill 0", "error: no battle has started"),
        ("rewind", "error: no battle was kept"),
        ("battle 2 1 2 3", "error: missing seed"),
        ("battle 2 1 2 3 4 5", "error: unexpected word 5"),
        ("battle 2 1 2 3 4;fighter 2 1", "error: unknown side"),
        ("battle 2 1 2 3 4;fighter 0 x", "error: invalid level: x"),
        (
            "table ItemTbl.bin 0",
            "error: odd number of hexadecimal digits",
        ),
        (
            "table ItemTbl.bin 0g",
            "error: invalid hexadecimal digit 0x67",
        ),
        ("table arm9 00", "error: table arm9 cannot be replaced"),
        ("draws game 1 2 5000", "error: 5000 draws, at most 4096"),
        ("draws dice 1 2 1", "error: unknown generator dice"),
        ("section overlay9", "error: no section overlay9"),
        ("slot 00", "error: slot shorter than its checksum range"),
    ] {
        let replies = converse(&[request, "section arm9"])?;
        assert_eq!(replies, [reply, "abcd"], "{request}");
    }
    Ok(())
}

#[test]
fn a_refused_table_leaves_the_former_one() -> Result<(), String> {
    let replies = converse(&["skills", "table DamageTbl.bin 00", "skills"])?;
    assert!(replies[1].starts_with("error: "));
    assert_eq!(replies[0], replies[2]);
    let mut changed = rules(SKILL_COUNT);
    changed[8] = 0;
    let digits = changed.iter().map(|byte| format!("{byte:02x}"));
    let digits = digits.collect::<Vec<_>>().concat();
    let replies = converse(&[&format!("table DamageTbl.bin {digits}"), "skills"])?;
    assert_eq!(replies[0], "ok");
    assert!(replies[1].starts_with("0,0,0,2,0,0 0,0,0,0,0,0 250,"));
    Ok(())
}

#[test]
fn a_request_without_an_end_stops_the_driver() {
    let sections = sections();
    let endless = "0".repeat((1 << 20) + 1);
    let served = serve(
        |name| {
            sections
                .get(name)
                .map(Vec::as_slice)
                .ok_or_else(String::new)
        },
        Cursor::new(endless),
        Vec::new(),
    );
    assert_eq!(
        served,
        Err("request without an end within 1048576 bytes".to_owned())
    );
}

#[test]
fn a_written_save_slot_is_read_back_and_a_broken_one_refused() -> Result<(), String> {
    let slot = converse(&["save 4660 0102030405060708"])?.remove(0);
    let checksum = u64::from(0x0403_0201u32) + u64::from(0x0807_0605u32);
    let replies = converse(&[&format!("slot {slot}")])?;
    assert_eq!(replies, [format!("checksum={checksum} accepted=1")]);
    let broken = slot.replacen("0102030405060708", "0102030405060709", 1);
    let replies = converse(&[&format!("slot {broken}")])?;
    assert!(replies[0].ends_with("accepted=0"));
    Ok(())
}

#[test]
fn a_mind_scores_a_skill_with_its_generators() -> Result<(), String> {
    let replies = converse(&[&duel(2), "score 0 0 0 0", "choose 0 3 0", "choose 0 9 0"])?;
    assert_eq!(field(&replies[1], "score"), Some("0"));
    assert_eq!(field(&replies[1], "missing"), Some("0"));
    assert_eq!(field(&replies[2], "skill"), Some("0"));
    assert_eq!(field(&replies[2], "solo"), Some("7:99"));
    assert!(replies[3].starts_with("error: "));
    Ok(())
}
