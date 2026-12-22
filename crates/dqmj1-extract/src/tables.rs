use std::fmt;
use std::path::Path;

use playdqmj1_core::formats::FormatError;
use playdqmj1_core::formats::tables::growth::{AbilityCurveTable, DamageItemTable, DamageTable};
use playdqmj1_core::formats::tables::item::ItemTable;
use playdqmj1_core::formats::tables::monster::{BattleEnemyTable, MonsterSpeciesTable};
use playdqmj1_core::formats::tables::skill::{SkillSetTable, TokugiTable};
use playdqmj1_core::nds::{Region, Rom};

use crate::ExtractError;
use crate::digest::sha256_hex;
use crate::output::FileSet;
use crate::rom::read_rom;

pub const MANIFEST: &str = "manifest.json";
pub const NITROFS_TABLES: [&str; 8] = [
    "DamageTbl.bin",
    "TokugiDataTbl.bin",
    "DamageItemTbl.bin",
    "ItemTbl.bin",
    "EnmyKindTbl.bin",
    "BtlEnmyPrm.bin",
    "AbilityTbl.bin",
    "SkillTbl.bin",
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
    for name in NITROFS_TABLES {
        let data = rom
            .nitrofs()
            .file_by_path(name)
            .ok_or(ExtractError::TableMissing(name))??;
        check(name, data)?;
        tables.add(name.to_owned(), data)?;
    }
    Ok(tables)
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
