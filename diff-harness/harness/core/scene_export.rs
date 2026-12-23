#[path = "@SIM@/tests/battle/fixture/mod.rs"]
mod fixture;
#[path = "@SIM@/tests/battle/scenes/mod.rs"]
mod scenes;

use std::fmt::Write as _;

use fixture::Scene;
use fixture::minds::judgement;
use fixture::tables::Tables;
use playdqmj1_sim::{ActionKind, BattleOrder, BattleState, FighterSpec, FoeScript};

fn hex(bytes: &[u8]) -> String {
    bytes.iter().fold(String::new(), |mut text, byte| {
        let _ = write!(text, "{byte:02x}");
        text
    })
}

fn joined(values: impl Iterator<Item = u32>) -> String {
    values.map(|value| value.to_string()).collect::<Vec<_>>().join(" ")
}

fn fighter(side: usize, own: &FighterSpec, script: &FoeScript) -> String {
    let stats = [
        own.max_hp, own.max_mp, own.attack, own.defense, own.agility, own.wisdom,
    ];
    let head = [u32::from(own.level)].into_iter().chain(stats.map(u32::from));
    let script = [script.instinct, script.pattern].into_iter().chain(script.actions);
    let tail = [u32::from(own.family), u32::from(own.weapon), own.traits.bits()];
    let tail = tail.into_iter().chain(script.map(u32::from));
    let lists = own.resistances.iter().chain(own.skills.as_slice());
    let numbers = head.chain(tail).chain(lists.map(|&value| u32::from(value)));
    format!("fighter {side} {}", joined(numbers))
}

fn order(own: &BattleOrder) -> String {
    let (kind, id) = match own.kind {
        ActionKind::Attack => ("skill", 0),
        ActionKind::Defend => ("skill", 218),
        ActionKind::PsycheUp => ("skill", 220),
        ActionKind::Skill(id) => ("skill", id),
        ActionKind::Item(id) => ("item", id),
    };
    format!("{} {} {kind} {id}", own.actor, own.target)
}

fn minds(scene: &Scene, state: &BattleState) -> Vec<String> {
    (0u8..)
        .zip(scene.minds_of(state))
        .filter_map(|(slot, mind)| mind.map(|mind| format!("{slot} {slot} mind {}", mind.tactic)))
        .collect()
}

fn after(scene: &Scene, turns: usize) -> BattleState {
    scene.up_to(turns).play().expect("a scene plays").state
}

fn show_judgement(scene: &Scene, turn: usize) {
    if let Some(asked) = judgement(scene, turn, &after(scene, turn + 1)) {
        let skills = joined(asked.skills.into_iter().map(u32::from));
        println!("judge {} {} {skills}", asked.slot, asked.mind.tactic);
    }
}

fn show(scene: &Scene) {
    let (counter, value) = scene.seed;
    println!("scene {} {counter} {value} {}", scene.mode as u8, scene.name);
    for (side, team) in scene.teams.iter().enumerate() {
        for (place, own) in team.iter().enumerate() {
            let script = scene.scripts.get(place).filter(|_| side == 1);
            println!("{}", fighter(side, own, script.unwrap_or(&FoeScript::default())));
        }
    }
    for (side, stock) in scene.items.iter().enumerate() {
        for stack in stock {
            println!("item {side} {} {}", stack.item_id, stack.count);
        }
    }
    for (turn, orders) in scene.turns.iter().enumerate() {
        let mut orders: Vec<String> = orders.iter().map(order).collect();
        orders.extend(minds(scene, &after(scene, turn)));
        println!("turn {}", orders.join(" "));
        show_judgement(scene, turn);
    }
}

fn main() {
    let tables = Tables::synthetic();
    for (name, bytes) in [
        ("DamageTbl.bin", &tables.damage),
        ("TokugiDataTbl.bin", &tables.tokugi),
        ("DamageItemTbl.bin", &tables.damage_items),
        ("ItemTbl.bin", &tables.items),
        ("AI_TargetSelectAllyTbl.bin", &tables.aims_by_wit),
        ("AI_TargetSelectEnemyTbl.bin", &tables.aims_by_instinct),
        ("AI_ActionTBL.bin", &tables.action),
        ("AI_CorrectTbl.bin", &tables.correct),
        ("AI_IntelTBL.bin", &tables.intel),
        ("AI_PatternTbl.bin", &tables.pattern),
    ] {
        println!("table {name} {}", hex(bytes));
    }
    scenes::all().iter().for_each(show);
}
