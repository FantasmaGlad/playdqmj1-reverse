#[path = "@SIM@/tests/battle/fixture/mod.rs"]
mod fixture;
#[path = "@SIM@/tests/battle/scenes/mod.rs"]
mod scenes;

use std::fmt::Write as _;

use fixture::Scene;
use fixture::tables::Tables;
use playdqmj1_sim::{ActionKind, BattleOrder, FighterSpec};

fn hex(bytes: &[u8]) -> String {
    bytes.iter().fold(String::new(), |mut text, byte| {
        let _ = write!(text, "{byte:02x}");
        text
    })
}

fn joined(values: impl Iterator<Item = u32>) -> String {
    values.map(|value| value.to_string()).collect::<Vec<_>>().join(" ")
}

fn fighter(side: usize, own: &FighterSpec) -> String {
    let stats = [
        own.max_hp, own.max_mp, own.attack, own.defense, own.agility, own.wisdom,
    ];
    let head = [u32::from(own.level)].into_iter().chain(stats.map(u32::from));
    let tail = [u32::from(own.family), u32::from(own.weapon), own.traits.bits()];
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

fn show(scene: &Scene) {
    let (counter, value) = scene.seed;
    println!("scene {} {counter} {value} {}", scene.mode as u8, scene.name);
    for (side, team) in scene.teams.iter().enumerate() {
        for own in team {
            println!("{}", fighter(side, own));
        }
    }
    for (side, stock) in scene.items.iter().enumerate() {
        for stack in stock {
            println!("item {side} {} {}", stack.item_id, stack.count);
        }
    }
    for orders in &scene.turns {
        let orders: Vec<String> = orders.iter().map(order).collect();
        println!("turn {}", orders.join(" "));
    }
}

fn main() {
    let tables = Tables::synthetic();
    for (name, bytes) in [
        ("DamageTbl.bin", &tables.damage),
        ("TokugiDataTbl.bin", &tables.tokugi),
        ("DamageItemTbl.bin", &tables.damage_items),
        ("ItemTbl.bin", &tables.items),
    ] {
        println!("table {name} {}", hex(bytes));
    }
    scenes::all().iter().for_each(show);
}
