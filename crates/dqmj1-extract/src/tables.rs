use std::fmt;
use std::path::Path;

use playdqmj1_core::formats::FormatError;
use playdqmj1_core::formats::tables::ai::AiTables;
use playdqmj1_core::formats::tables::growth::{AbilityCurveTable, DamageItemTable, DamageTable};
use playdqmj1_core::formats::tables::item::ItemTable;
use playdqmj1_core::formats::tables::monster::{BattleEnemyTable, MonsterSpeciesTable};
use playdqmj1_core::formats::tables::skill::{SkillBonusTable, SkillSetTable, TokugiTable};
use playdqmj1_core::nds::{Region, Rom};
use playdqmj1_core::sim::{BattleRules, RosterRules, RosterTables, SimError};

use crate::ExtractError;
use crate::digest::sha256_hex;
use crate::output::FileSet;
use crate::rom::read_rom;

pub const MANIFEST: &str = "manifest.json";
const DAMAGE: &str = "DamageTbl.bin";
const TOKUGI: &str = "TokugiDataTbl.bin";
const SPECIES: &str = "EnmyKindTbl.bin";
pub const NITROFS_TABLES: [&str; 8] = [
    DAMAGE,
    TOKUGI,
    "DamageItemTbl.bin",
    "ItemTbl.bin",
    SPECIES,
    "BtlEnmyPrm.bin",
    "AbilityTbl.bin",
    "SkillTbl.bin",
];
pub const MIND_TABLES: [&str; 7] = [
    "AI_ActionTBL.bin",
    "AI_CorrectTbl.bin",
    "AI_IntelTBL.bin",
    "AI_PatternTbl.bin",
    "AI_TargetSelectAllyTbl.bin",
    "AI_TargetSelectEnemyTbl.bin",
    "AI_TargetSelectItemTbl.bin",
];
pub const ARM9_BONUS_TABLE: &str = "SkillBonusTbl.bin";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TableFile {
    pub name: String,
    pub size: usize,
    pub sha256: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TablesReport {
    pub region: Region,
    pub rom_sha256: String,
    pub files: Vec<TableFile>,
}

impl TablesReport {
    pub fn to_json(&self) -> String {
        let files: Vec<String> = self.files.iter().map(TableFile::to_json).collect();
        format!(
            "{{\n  \"region\": \"{}\",\n  \"rom_sha256\": \"{}\",\n  \"files\": [\n{}\n  ]\n}}\n",
            self.region.code(),
            self.rom_sha256,
            files.join(",\n")
        )
    }
}

impl TableFile {
    fn to_json(&self) -> String {
        format!(
            "    {{ \"name\": \"{}\", \"size\": {}, \"sha256\": \"{}\" }}",
            self.name, self.size, self.sha256
        )
    }
}

impl fmt::Display for TablesReport {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "region={}", self.region.code())?;
        writeln!(f, "rom_sha256={}", self.rom_sha256)?;
        for file in &self.files {
            writeln!(f, "{}\t{}\t{}", file.sha256, file.size, file.name)?;
        }
        Ok(())
    }
}

pub fn write_tables_bytes(bytes: &[u8], out_dir: &Path) -> Result<TablesReport, ExtractError> {
    let rom = Rom::parse(bytes)?;
    let tables = list_tables(&rom, bytes.len())?;
    let files = tables.iter().map(|(name, data)| TableFile {
        name: name.to_owned(),
        size: data.len(),
        sha256: sha256_hex(data),
    });
    let report = TablesReport {
        region: rom.profile().region,
        rom_sha256: sha256_hex(bytes),
        files: files.collect(),
    };
    tables.write_to(out_dir, (MANIFEST, &report.to_json()))?;
    Ok(report)
}

pub fn write_tables_path(rom_path: &Path, out_dir: &Path) -> Result<TablesReport, ExtractError> {
    write_tables_bytes(&read_rom(rom_path)?, out_dir)
}

fn list_tables<'a>(rom: &Rom<'a>, limit: usize) -> Result<FileSet<'a>, ExtractError> {
    let profile = rom.profile();
    let bonuses = profile
        .skill_bonuses
        .ok_or(ExtractError::BonusTableUnknown(profile.region))?;
    let mut tables = FileSet::within(limit);
    tables.add(ARM9_BONUS_TABLE.to_owned(), rom.arm9_table(bonuses)?)?;
    for entry in rom.nitrofs().entries() {
        if file_names().any(|name| name.eq_ignore_ascii_case(&entry.path)) {
            let data = rom.nitrofs().file_by_id(usize::from(entry.file_id))?;
            tables.add(entry.path.clone(), data)?;
        }
    }
    for name in NITROFS_TABLES {
        check(name, read_table(rom, name)?)?;
    }
    let mut minds = [&[][..]; MIND_TABLES.len()];
    for (slot, name) in minds.iter_mut().zip(MIND_TABLES) {
        *slot = read_table(rom, name)?;
    }
    check_battle(rom, minds)?;
    check_roster(rom, rom.arm9_table(bonuses)?)?;
    Ok(tables)
}

fn file_names() -> impl Iterator<Item = &'static str> {
    NITROFS_TABLES.into_iter().chain(MIND_TABLES)
}

fn read_table<'a>(rom: &Rom<'a>, name: &'static str) -> Result<&'a [u8], ExtractError> {
    let found = rom.nitrofs().file_by_path(name);
    Ok(found.ok_or(ExtractError::TableMissing(name))??)
}

fn parse_table<'a, T>(
    rom: &Rom<'a>,
    name: &'static str,
    parse: impl FnOnce(&'a [u8]) -> Result<T, FormatError>,
) -> Result<T, ExtractError> {
    parse(read_table(rom, name)?).map_err(|cause| ExtractError::TableUnreadable { name, cause })
}

fn check_battle(rom: &Rom<'_>, minds: [&[u8]; MIND_TABLES.len()]) -> Result<(), ExtractError> {
    let [action, correct, intel, pattern, ally, enemy, item] = minds;
    let minds =
        AiTables::parse(action, correct, intel, pattern, ally, enemy, item).map_err(|cause| {
            ExtractError::TableUnreadable {
                name: mind_at_fault(&cause),
                cause,
            }
        })?;
    let damage = parse_table(rom, DAMAGE, DamageTable::parse)?;
    let tokugi = parse_table(rom, TOKUGI, TokugiTable::parse)?;
    BattleRules::new(damage, tokugi, &minds)
        .map(|_| ())
        .map_err(|cause| ExtractError::TableUnplayable {
            name: match cause {
                SimError::IncompleteCatalog { name, .. } => file_of(name).unwrap_or(DAMAGE),
                _ => DAMAGE,
            },
            cause,
        })
}

fn check_roster(rom: &Rom<'_>, bonuses: &[u8]) -> Result<(), ExtractError> {
    let tables = RosterTables {
        species: parse_table(rom, SPECIES, MonsterSpeciesTable::parse)?,
        enemies: parse_table(rom, "BtlEnmyPrm.bin", BattleEnemyTable::parse)?,
        growth: parse_table(rom, "AbilityTbl.bin", AbilityCurveTable::parse)?,
        skill_sets: parse_table(rom, "SkillTbl.bin", SkillSetTable::parse)?,
        bonuses: SkillBonusTable::parse(bonuses).map_err(|cause| {
            ExtractError::TableUnreadable {
                name: ARM9_BONUS_TABLE,
                cause,
            }
        })?,
        items: parse_table(rom, "ItemTbl.bin", ItemTable::parse)?,
    };
    RosterRules::new(tables)
        .map(|_| ())
        .map_err(|cause| ExtractError::TableRefused {
            name: file_of(cause.table).unwrap_or(SPECIES),
            cause,
        })
}

fn mind_at_fault(cause: &FormatError) -> &'static str {
    let table = match cause {
        FormatError::InvalidLength { table, .. } | FormatError::InvalidAlignment { table, .. } => {
            table
        }
        _ => "",
    };
    file_of(table).unwrap_or(MIND_TABLES[0])
}

fn file_of(table: &str) -> Option<&'static str> {
    file_names().find(|file| file.strip_suffix(".bin") == Some(table))
}

fn check(name: &'static str, data: &[u8]) -> Result<(), ExtractError> {
    match has_records(name, data) {
        Ok(true) => Ok(()),
        Ok(false) => Err(ExtractError::TableEmpty(name)),
        Err(cause) => Err(ExtractError::TableUnreadable { name, cause }),
    }
}

fn has_records(name: &str, data: &[u8]) -> Result<bool, FormatError> {
    Ok(match name {
        "DamageTbl.bin" => !DamageTable::parse(data)?.is_empty(),
        "TokugiDataTbl.bin" => !TokugiTable::parse(data)?.is_empty(),
        "DamageItemTbl.bin" => !DamageItemTable::parse(data)?.is_empty(),
        "ItemTbl.bin" => !ItemTable::parse(data)?.is_empty(),
        "EnmyKindTbl.bin" => !MonsterSpeciesTable::parse(data)?.is_empty(),
        "BtlEnmyPrm.bin" => !BattleEnemyTable::parse(data)?.is_empty(),
        "SkillTbl.bin" => !SkillSetTable::parse(data)?.is_empty(),
        "AbilityTbl.bin" => AbilityCurveTable::parse(data)?.delta(0, 1).is_some(),
        _ => false,
    })
}
