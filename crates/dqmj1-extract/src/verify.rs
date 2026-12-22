use std::fmt;
use std::path::Path;

use playdqmj1_core::nds::{FpkArchive, Region, Rom};

use crate::ExtractError;
use crate::digest::sha256_hex;
use crate::rom::read_rom;
use crate::tables::region_name;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct VerifyReport {
    pub title: String,
    pub game_code: String,
    pub region: Region,
    pub rom_size: usize,
    pub sha256: String,
    pub fat_entries: usize,
    pub nitrofs_files: usize,
    pub arm9_overlays: usize,
    pub fpk_archives: usize,
    pub fpk_inner_files: usize,
    pub banner_present: bool,
}

impl fmt::Display for VerifyReport {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "title={}", self.title.escape_default())?;
        writeln!(f, "game_code={}", self.game_code)?;
        writeln!(f, "region={}", region_name(self.region))?;
        writeln!(f, "rom_size={}", self.rom_size)?;
        writeln!(f, "sha256={}", self.sha256)?;
        writeln!(f, "fat_entries={}", self.fat_entries)?;
        writeln!(f, "nitrofs_files={}", self.nitrofs_files)?;
        writeln!(f, "arm9_overlays={}", self.arm9_overlays)?;
        writeln!(f, "fpk_archives={}", self.fpk_archives)?;
        writeln!(f, "fpk_inner_files={}", self.fpk_inner_files)?;
        writeln!(f, "banner_present={}", self.banner_present)
    }
}

pub fn verify_rom_bytes(bytes: &[u8]) -> Result<VerifyReport, ExtractError> {
    let rom = Rom::parse(bytes)?;
    let _ = rom.arm9()?;
    let _ = rom.arm7()?;
    for ovl in rom.arm9_overlays() {
        let _ = rom.overlay_bytes(ovl)?;
    }
    for ovl in rom.arm7_overlays() {
        let _ = rom.overlay_bytes(ovl)?;
    }
    let banner_present = rom.banner()?.is_some();
    let mut fpk_archives = 0usize;
    let mut fpk_inner_files = 0usize;
    for entry in rom.nitrofs().entries() {
        let payload = rom.nitrofs().file_by_id(usize::from(entry.file_id))?;
        if payload.starts_with(b"FPK\0") {
            let archive = FpkArchive::parse(payload)?;
            fpk_archives += 1;
            fpk_inner_files += archive.entries().len();
        }
    }
    Ok(VerifyReport {
        title: rom.header().title_str().to_owned(),
        game_code: rom.header().game_code_str().to_owned(),
        region: rom.profile().region,
        rom_size: bytes.len(),
        sha256: sha256_hex(bytes),
        fat_entries: rom.nitrofs().fat().len(),
        nitrofs_files: rom.nitrofs().entries().len(),
        arm9_overlays: rom.arm9_overlays().len(),
        fpk_archives,
        fpk_inner_files,
        banner_present,
    })
}

pub fn verify_rom_path(path: &Path) -> Result<VerifyReport, ExtractError> {
    verify_rom_bytes(&read_rom(path)?)
}
