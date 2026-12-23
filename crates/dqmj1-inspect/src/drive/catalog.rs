use std::borrow::Cow;

use playdqmj1_core::formats::tables::ai::AiTables;
use playdqmj1_core::formats::tables::growth::{AbilityCurveTable, DamageItemTable, DamageTable};
use playdqmj1_core::formats::tables::item::ItemTable;
use playdqmj1_core::formats::tables::monster::{BattleEnemyTable, MonsterSpeciesTable};
use playdqmj1_core::formats::tables::skill::{SkillBonusTable, SkillSetTable, TokugiTable};
use playdqmj1_core::nds::Rom;
use playdqmj1_core::sim::{BattleRules, RosterRules, RosterTables};

const REPLACEABLE: [&str; 11] = [
    "DamageTbl.bin",
    "TokugiDataTbl.bin",
    "DamageItemTbl.bin",
    "ItemTbl.bin",
    "AI_ActionTBL.bin",
    "AI_CorrectTbl.bin",
    "AI_IntelTBL.bin",
    "AI_PatternTbl.bin",
    "AI_TargetSelectAllyTbl.bin",
    "AI_TargetSelectEnemyTbl.bin",
    "AI_TargetSelectItemTbl.bin",
];

type Section<'r> = Result<&'r [u8], String>;

pub struct Catalog<'r> {
    read: Box<dyn Fn(&str) -> Section<'r> + 'r>,
    battle: [Cow<'r, [u8]>; REPLACEABLE.len()],
}

pub fn rom_section<'r>(rom: &Rom<'r>, name: &str) -> Section<'r> {
    match name {
        "arm9" => rom.arm9().map_err(|error| error.to_string()),
        "bonuses" => {
            let table = rom.profile().skill_bonuses;
            let table = table.ok_or("the skill bonus table of this region is unknown")?;
            rom.arm9_table(table).map_err(|error| error.to_string())
        }
        _ => name
            .strip_prefix("overlay")
            .map_or_else(|| rom_file(rom, name), |id| rom_overlay(rom, id)),
    }
}

fn rom_file<'r>(rom: &Rom<'r>, name: &str) -> Section<'r> {
    rom.nitrofs()
        .file_by_path(name)
        .ok_or_else(|| format!("the rom holds no file {name}"))?
        .map_err(|error| format!("{name}: {error}"))
}

fn rom_overlay<'r>(rom: &Rom<'r>, id: &str) -> Section<'r> {
    let mut entries = rom.arm9_overlays().iter();
    let entry = entries
        .find(|entry| entry.id.to_string() == id)
        .ok_or_else(|| format!("the rom holds no overlay {id}"))?;
    if entry.is_compressed() {
        return Err(format!("overlay {id} is compressed"));
    }
    rom.overlay_bytes(entry).map_err(|error| error.to_string())
}

impl<'r> Catalog<'r> {
    pub fn new(read: impl Fn(&str) -> Section<'r> + 'r) -> Result<Self, String> {
        let mut battle = REPLACEABLE.map(|_| Cow::default());
        for (table, name) in battle.iter_mut().zip(REPLACEABLE) {
            *table = Cow::Borrowed(read(name)?);
        }
        Ok(Self {
            read: Box::new(read),
            battle,
        })
    }

    pub fn section(&self, name: &str) -> Section<'r> {
        (self.read)(name)
    }

    pub fn replace(&mut self, name: &str, bytes: Vec<u8>) -> Result<(), String> {
        let index = REPLACEABLE
            .iter()
            .position(|known| *known == name)
            .ok_or_else(|| format!("table {name} cannot be replaced"))?;
        let previous = std::mem::replace(&mut self.battle[index], Cow::Owned(bytes));
        self.battle_rules()
            .and_then(|_| self.ai_tables())
            .map(|_| ())
            .inspect_err(|_| self.battle[index] = previous)
    }

    pub fn skill_tables(&self) -> Result<(DamageTable<'_>, TokugiTable<'_>), String> {
        let [damage, tokugi, ..] = &self.battle;
        Ok((
            DamageTable::parse(damage).map_err(|error| error.to_string())?,
            TokugiTable::parse(tokugi).map_err(|error| error.to_string())?,
        ))
    }

    pub fn item_tables(&self) -> Result<(DamageItemTable<'_>, ItemTable<'_>), String> {
        let [_, _, damage_items, items, ..] = &self.battle;
        Ok((
            DamageItemTable::parse(damage_items).map_err(|error| error.to_string())?,
            ItemTable::parse(items).map_err(|error| error.to_string())?,
        ))
    }

    pub fn battle_rules(&self) -> Result<BattleRules<'_>, String> {
        let (damage, tokugi) = self.skill_tables()?;
        let (damage_items, items) = self.item_tables()?;
        let rules = BattleRules::new(damage, tokugi, &self.ai_tables()?)
            .map_err(|error| error.to_string())?;
        Ok(rules.with_items(damage_items, items))
    }

    pub fn ai_tables(&self) -> Result<AiTables<'_>, String> {
        let [.., action, correct, intel, pattern, ally, enemy, item] = &self.battle;
        AiTables::parse(action, correct, intel, pattern, ally, enemy, item)
            .map_err(|error| error.to_string())
    }

    pub fn roster_tables(&self) -> Result<RosterTables<'_>, String> {
        Ok(RosterTables {
            species: MonsterSpeciesTable::parse(self.section("EnmyKindTbl.bin")?)
                .map_err(|error| error.to_string())?,
            enemies: BattleEnemyTable::parse(self.section("BtlEnmyPrm.bin")?)
                .map_err(|error| error.to_string())?,
            growth: AbilityCurveTable::parse(self.section("AbilityTbl.bin")?)
                .map_err(|error| error.to_string())?,
            skill_sets: SkillSetTable::parse(self.section("SkillTbl.bin")?)
                .map_err(|error| error.to_string())?,
            bonuses: SkillBonusTable::parse(self.section("bonuses")?)
                .map_err(|error| error.to_string())?,
            items: ItemTable::parse(self.section("ItemTbl.bin")?)
                .map_err(|error| error.to_string())?,
        })
    }

    pub fn roster_rules(&self) -> Result<RosterRules<'_>, String> {
        RosterRules::new(self.roster_tables()?).map_err(|error| error.to_string())
    }
}
