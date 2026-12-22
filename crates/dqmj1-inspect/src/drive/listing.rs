use playdqmj1_core::formats::tables::growth::{DamageItemTable, DamageTable};
use playdqmj1_core::formats::tables::skill::TokugiTable;
use playdqmj1_core::sim::RosterTables;

use super::words::list;

pub fn skills(damage: DamageTable<'_>, tokugi: TokugiTable<'_>) -> String {
    let rows = (0..tokugi.len()).filter_map(|id| {
        let entry = tokugi.get(id)?;
        Some(list([
            i16::from(damage.formula_index(id)?),
            i16::from(damage.reach(id)?),
            i16::from(entry.target_spread()),
            i16::from(entry.target_side()),
            entry.signed_mp_cost(),
            i16::from(entry.element()),
        ]))
    });
    rows.collect::<Vec<_>>().join(" ")
}

pub fn item_rules(rules: DamageItemTable<'_>) -> String {
    let rows = (0..rules.len())
        .filter_map(|id| Some(list([rules.formula_index(id)?, rules.effect_flags(id)?])));
    rows.collect::<Vec<_>>().join(" ")
}

pub fn species(tables: &RosterTables<'_>) -> String {
    let rows = tables.species.iter().map(|species| {
        list([
            u16::from(species.library_number()),
            u16::from(species.family()),
            u16::from(species.weapon_types()),
            u16::from(species.skill_group()),
        ]) + ","
            + &list(species.max_stats().to_array())
    });
    rows.collect::<Vec<_>>().join(" ")
}

pub fn enemies(tables: &RosterTables<'_>) -> String {
    let rows = tables.enemies.iter().map(|enemy| {
        let [first, second, third] = enemy.skill_groups();
        list([
            enemy.species_id(),
            u16::from(enemy.level()),
            u16::from(first),
            u16::from(second),
            u16::from(third),
        ])
    });
    rows.collect::<Vec<_>>().join(" ")
}

pub fn skill_sets(tables: &RosterTables<'_>) -> String {
    let rows = tables.skill_sets.iter().map(|set| {
        let tiers = set.tiers();
        let learned = tiers.flat_map(|tier| [u16::from(tier.effect), tier.tokugi]);
        list(core::iter::once(set.max_points()).chain(learned))
    });
    rows.collect::<Vec<_>>().join(" ")
}

pub fn items(tables: &RosterTables<'_>) -> String {
    let rows = tables.items.iter().map(|item| {
        list([
            item.category(),
            item.weapon_type(),
            item.field_effect(),
            item.taught_skill_group(),
        ])
    });
    rows.collect::<Vec<_>>().join(" ")
}
