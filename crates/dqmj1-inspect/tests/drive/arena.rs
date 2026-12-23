use std::collections::HashMap;
use std::io::Cursor;

use dqmj1_inspect::drive::serve;

pub const SKILL_COUNT: usize = 256;
pub const TURN: &str = "turn 0 4 skill 0 4 4 skill 218";
const SKILL_SIZE: usize = 40;
const SIDE: usize = 0x05;
const CATEGORIES: usize = 0x17;
const FLAGS: usize = 0x1C;
const CAP: usize = 0x20;
const BLOW_AIMS: ([u8; 5], [u8; 3]) = ([138, 139, 140, 141, 141], [11, 11, 11]);
const FIGHTER: &str = "20 400 200 200 100 100 200 5 0 0";
pub const SCRIPT: &str = "0 0 0 0 0 0 0 0";

pub type Sections = HashMap<&'static str, Vec<u8>>;

pub fn tiers(tier: u8) -> String {
    vec![tier.to_string(); 28].join(" ")
}

pub fn sections() -> Sections {
    let mut items = b"ITEM\x01\0\0\0".to_vec();
    items.resize(8 + 92, 0);
    let mut aims = [vec![0; 1_280], vec![0; 768]];
    aims[0][..5].copy_from_slice(&BLOW_AIMS.0);
    aims[1][..3].copy_from_slice(&BLOW_AIMS.1);
    let [by_wit, by_instinct] = aims;
    let mut sections = HashMap::from([
        ("DamageTbl.bin", vec![0; SKILL_COUNT * 8]),
        ("TokugiDataTbl.bin", vec![0; SKILL_COUNT * SKILL_SIZE]),
        ("DamageItemTbl.bin", vec![0; 8]),
        ("ItemTbl.bin", items),
        ("AI_ActionTBL.bin", vec![0; 256]),
        ("AI_CorrectTbl.bin", vec![0; 2_048]),
        ("AI_IntelTBL.bin", vec![0; 2_560]),
        ("AI_PatternTbl.bin", vec![0xFF; 240]),
        ("AI_TargetSelectAllyTbl.bin", by_wit),
        ("AI_TargetSelectEnemyTbl.bin", by_instinct),
        ("AI_TargetSelectItemTbl.bin", vec![0; 32]),
        ("arm9", vec![0xAB, 0xCD]),
    ]);
    with_skill(&mut sections, 0, 0, 2, 0);
    sections
}

pub fn with_skill(sections: &mut Sections, id: usize, formula: u8, side: u8, flags: u32) {
    if let Some(damage) = sections.get_mut("DamageTbl.bin") {
        damage[id * 8] = formula;
    }
    if let Some(tokugi) = sections.get_mut("TokugiDataTbl.bin") {
        let record = &mut tokugi[id * SKILL_SIZE..][..SKILL_SIZE];
        record[SIDE] = side;
        record[CATEGORIES..CATEGORIES + 2].fill(1);
        record[FLAGS..FLAGS + 4].copy_from_slice(&flags.to_le_bytes());
        record[CAP..CAP + 2].fill(u8::MAX);
    }
}

pub fn converse_with(sections: &Sections, requests: &[&str]) -> Result<Vec<String>, String> {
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

pub fn converse(requests: &[&str]) -> Result<Vec<String>, String> {
    converse_with(&sections(), requests)
}

pub fn duel(mode: u8) -> String {
    let tiers = tiers(1);
    format!(
        "battle {mode} 7 99 5 77;fighter 0 {FIGHTER} {SCRIPT} {tiers};fighter 1 {FIGHTER} {SCRIPT} {tiers};item 0 0 1"
    )
}

pub fn field<'r>(reply: &'r str, name: &str) -> Option<&'r str> {
    let mut words = reply.split(' ').filter_map(|word| word.split_once('='));
    words
        .find(|(known, _)| *known == name)
        .map(|(_, value)| value)
}
