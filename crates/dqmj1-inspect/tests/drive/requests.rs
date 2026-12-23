use std::io::Cursor;

use dqmj1_inspect::drive::serve;

use crate::arena::{SKILL_COUNT, TURN, converse, converse_with, duel, field, sections};

#[test]
fn a_turn_reports_every_fighter_and_both_generators() -> Result<(), String> {
    let replies = converse(&[&duel(2), TURN, "events"])?;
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
    let replies = converse(&[&duel(0x80), TURN])?;
    assert_eq!(field(&replies[1], "solo"), Some("7:99"));
    assert_ne!(field(&replies[1], "synced"), Some("5:77"));
    Ok(())
}

#[test]
fn a_kept_battle_replays_the_same_turn() -> Result<(), String> {
    let replies = converse(&[
        &duel(0),
        "keep",
        TURN,
        "rewind",
        TURN,
        "rewind",
        "seed 1 2 3 4",
        TURN,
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
        ("draws dice 1 2 0", "error: unknown generator dice"),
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
    let mut changed = vec![0; SKILL_COUNT * 8];
    changed[8] = 250;
    let digits = changed.iter().map(|byte| format!("{byte:02x}"));
    let digits = digits.collect::<Vec<_>>().concat();
    let replies = converse(&[&format!("table DamageTbl.bin {digits}"), "skills"])?;
    assert_eq!(replies[0], "ok");
    assert!(replies[1].starts_with("0,0,0,2,0 250,0,0,0,0 0,"));
    Ok(())
}

#[test]
fn a_replaced_table_of_items_is_read_by_every_request() -> Result<(), String> {
    let mut sections = sections();
    sections.extend([
        ("EnmyKindTbl.bin", b"EKT\0\0\0\0\0".to_vec()),
        ("BtlEnmyPrm.bin", b"BEPT\0\0\0\0".to_vec()),
        ("AbilityTbl.bin", vec![0; 32 * 99]),
        ("SkillTbl.bin", b"SKIL\0\0\0\0".to_vec()),
        ("bonuses", vec![0; 24]),
    ]);
    let empty = "table ItemTbl.bin 4954454d00000000";
    let replies = converse_with(&sections, &["items", empty, "items"])?;
    assert_eq!(replies, ["0,0,0,0", "ok", ""]);
    Ok(())
}

#[test]
fn a_refused_request_changes_nothing() -> Result<(), String> {
    let rows = format!("{}fa", "00".repeat(8)) + &"00".repeat(SKILL_COUNT * 8 - 9);
    let table = format!("table DamageTbl.bin {rows}");
    let battle = duel(2).replace("fighter 1 20", "fighter 1 200");
    for refused in [
        &format!("{table} more"),
        &battle,
        &format!("{} more", duel(2)),
        "battle 2 1 2 3 4;fighter 0 1",
        "seed 1 2 3",
        "seed 1 2 3 4 5",
        "turn 0 4 skill 0 4 4 skill 218 x",
        "turn 0 9 skill 0 4 4 skill 218",
        "turn 0 4 skill 0",
        "turn 1 4 skill 0 4 4 skill 218",
        "scout 9 100 0 0",
        "scout 4 100 0 4",
        "turn 8 4 mind 0 4 4 skill 218",
        "turn 0 4 mind 4 4 4 skill 218",
        "score 0 9 0",
        "score 0 0 0 0",
        "choose 0 9",
        "aim 9 0",
        "verdicts 0 9 0",
        "verdicts 0 0 0 0",
    ] {
        let start = [&duel(2), "keep", TURN, "events"];
        let end = ["events", "skills", TURN, "rewind", TURN];
        let plain = converse(&[&start[..], &end].concat())?;
        let mut tried = converse(&[&start[..], &[refused], &end].concat())?;
        let reply = tried.remove(start.len());
        let name = &refused[..refused.len().min(40)];
        assert!(reply.starts_with("error: "), "{name}: {reply}");
        assert!(tried == plain, "{name} changed a later reply");
    }
    Ok(())
}

#[test]
fn each_battle_generator_draws_from_its_own_state() -> Result<(), String> {
    let replies = converse(&[
        "draws solo 5 9 4",
        "draws synced 5 9 4",
        "draws synced 0 0 4",
    ])?;
    assert_eq!(replies[0], replies[1]);
    assert_ne!(replies[1], replies[2]);
    Ok(())
}

#[test]
fn the_odds_of_a_scouting_are_asked_without_a_battle() -> Result<(), String> {
    let replies = converse(&[
        "share 60 100 0 400 400 400 100 200",
        "share 60 100 1 400 400 400 100 200",
        "share 60 100 0 400 400 400 100",
        "roll 10000 0 5 9 1 2",
        "roll 0 1 1 2 5 9",
    ])?;
    assert_eq!(replies[0], "share=500");
    assert_eq!(replies[1], "share=250");
    assert_eq!(replies[2], "error: missing scout attack");
    let generators =
        |reply: &str| ["solo", "synced"].map(|name| field(reply, name).map(str::to_owned));
    assert_eq!(field(&replies[3], "succeeded"), Some("1"));
    assert_eq!(generators(&replies[3])[1].as_deref(), Some("1:2"));
    assert_eq!(field(&replies[4], "succeeded"), Some("0"));
    assert_eq!(generators(&replies[4])[0].as_deref(), Some("1:2"));
    assert_ne!(generators(&replies[4])[1].as_deref(), Some("5:9"));
    Ok(())
}

#[test]
fn a_request_without_an_end_stops_the_driver() {
    let sections = sections();
    let endless = "0".repeat((1 << 20) + 1);
    for (requests, refusal) in [
        (endless, "request without an end within 1048576 bytes"),
        ("actions".to_owned(), "the last request has no line end"),
    ] {
        let served = serve(
            |name| {
                sections
                    .get(name)
                    .map(Vec::as_slice)
                    .ok_or_else(String::new)
            },
            Cursor::new(requests),
            Vec::new(),
        );
        assert_eq!(served, Err(refusal.to_owned()));
    }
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
    let replies = converse(&[&duel(2), "score 0 0 0", "choose 0 3", "choose 0 9"])?;
    assert_eq!(field(&replies[1], "score"), Some("0"));
    assert_eq!(field(&replies[1], "missing"), Some("0"));
    assert_eq!(field(&replies[2], "skill"), Some("0"));
    assert_eq!(field(&replies[2], "target"), Some("4"));
    assert_eq!(field(&replies[2], "solo"), Some("8:2036022714"));
    assert!(replies[3].starts_with("error: "));
    Ok(())
}

#[test]
fn a_mind_plays_the_turn_of_a_fighter_without_an_order() -> Result<(), String> {
    let replies = converse(&[
        &duel(2),
        "keep",
        "turn 0 4 mind 0 4 4 skill 218",
        "events",
        "rewind",
        TURN,
        "events",
    ])?;
    let struck = |events: &str| events.contains("Damaged");
    assert!(field(&replies[2], "0.hp").is_some(), "{}", replies[2]);
    assert_eq!((struck(&replies[3]), struck(&replies[6])), (true, true));
    Ok(())
}

#[test]
fn aims_and_verdicts_are_asked_without_moving_the_battle() -> Result<(), String> {
    let asked = [
        "conditions",
        "aim 0 0 218",
        "verdicts 0 0 0",
        "aim 0 0 218",
        TURN,
    ];
    let battle = duel(2);
    let replies = converse(&[&[battle.as_str()][..], &asked].concat())?;
    let aims: Vec<_> = replies[2].split(' ').collect();
    assert_eq!(aims.len(), 2);
    assert!(aims[0].starts_with("4:") && aims[1].starts_with("0:"));
    assert_eq!(replies[2], replies[4]);
    let known = replies[1].matches('1').count();
    let verdicts: Vec<_> = replies[3].split(' ').collect();
    assert_eq!(verdicts.len(), known);
    assert!(verdicts.iter().all(|verdict| {
        let answer = verdict.split_once('=').map(|(_, answer)| answer);
        answer.is_some_and(|answer| {
            ["0:", "1:", "-1:"]
                .iter()
                .any(|told| answer.starts_with(told))
        })
    }));
    assert_eq!(replies[5], converse(&[&battle, TURN])?[1]);
    Ok(())
}
