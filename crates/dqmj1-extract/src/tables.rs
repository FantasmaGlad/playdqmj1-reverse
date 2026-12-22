use std::fmt;
use std::path::Path;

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
            region_name(self.region),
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
        writeln!(f, "region={}", region_name(self.region))?;
        writeln!(f, "rom_sha256={}", self.rom_sha256)?;
        for file in &self.files {
            writeln!(f, "{}\t{}\t{}", file.sha256, file.size, file.name)?;
        }
        Ok(())
    }
}

pub const fn region_name(region: Region) -> &'static str {
    match region {
        Region::Eur => "EUR",
        Region::Usa => "USA",
        Region::Jpn => "JPN",
    }
}

pub fn write_tables_bytes(bytes: &[u8], out_dir: &Path) -> Result<TablesReport, ExtractError> {
    let rom = Rom::parse(bytes)?;
    let tables = list_tables(&rom)?;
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

fn list_tables<'a>(rom: &Rom<'a>) -> Result<FileSet<'a>, ExtractError> {
    let profile = rom.profile();
    let bonuses = profile
        .skill_bonuses
        .ok_or(ExtractError::BonusTableUnknown(profile.region))?;
    let mut tables = FileSet::default();
    tables.add(ARM9_BONUS_TABLE.to_owned(), rom.arm9_table(bonuses)?)?;
    for name in NITROFS_TABLES {
        let data = rom
            .nitrofs()
            .file_by_path(name)
            .ok_or(ExtractError::TableMissing(name))??;
        tables.add(name.to_owned(), data)?;
    }
    Ok(tables)
}
