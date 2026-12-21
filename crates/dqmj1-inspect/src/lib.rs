use std::fmt::Write as _;

use playdqmj1_core::formats::audio::Sdat;
use playdqmj1_core::nds::{FpkArchive, NdsError, Rom};
use playdqmj1_core::save::SaveSlot;

pub mod eval;
pub mod outcome;
pub mod trace;
pub mod verify;

pub const CORE_REV: &str = env!("PLAYDQMJ1_CORE_REV");

pub fn format_header(rom: &Rom<'_>) -> String {
    let hdr = rom.header();
    let mut out = String::new();
    let _ = writeln!(out, "title={}", hdr.title_str());
    let _ = writeln!(out, "game_code={}", hdr.game_code_str());
    let _ = writeln!(out, "region={:?}", rom.profile().region);
    let _ = writeln!(out, "rom_version={}", hdr.rom_version);
    let _ = writeln!(out, "used_rom_size={}", hdr.used_rom_size);
    let _ = writeln!(
        out,
        "arm9=rom:{:#x} ram:{:#x} entry:{:#x} size:{:#x}",
        hdr.arm9.rom_offset, hdr.arm9.ram_address, hdr.arm9.entry_address, hdr.arm9.size
    );
    let _ = writeln!(
        out,
        "arm7=rom:{:#x} ram:{:#x} entry:{:#x} size:{:#x}",
        hdr.arm7.rom_offset, hdr.arm7.ram_address, hdr.arm7.entry_address, hdr.arm7.size
    );
    let _ = writeln!(
        out,
        "fnt=off:{:#x} size:{:#x}",
        hdr.fnt.offset, hdr.fnt.size
    );
    let _ = writeln!(
        out,
        "fat=off:{:#x} size:{:#x}",
        hdr.fat.offset, hdr.fat.size
    );
    let _ = writeln!(out, "logo_crc16={:#06x}", hdr.logo_crc16);
    let _ = writeln!(out, "header_crc16={:#06x}", hdr.header_crc16);
    out
}

pub fn format_overlays(rom: &Rom<'_>) -> String {
    let mut out = String::new();
    for ovl in rom.arm9_overlays() {
        let _ = writeln!(
            out,
            "arm9\tid={}\tfile_id={}\tram={:#010x}\tram_size={:#x}\tbss={:#x}\tcompressed={}",
            ovl.id,
            ovl.file_id,
            ovl.ram_address,
            ovl.ram_size,
            ovl.bss_size,
            ovl.is_compressed()
        );
    }
    out
}

pub fn format_files(rom: &Rom<'_>, ext_filter: Option<&str>) -> String {
    let mut entries: Vec<_> = rom.nitrofs().entries().iter().collect();
    entries.sort_by(|a, b| a.path.cmp(&b.path));
    let mut out = String::new();
    for entry in entries {
        if let Some(ext) = ext_filter
            && !entry
                .path
                .to_ascii_lowercase()
                .ends_with(&ext.to_ascii_lowercase())
        {
            continue;
        }
        let _ = writeln!(
            out,
            "{}\t{}\t{:#x}\t{}",
            entry.file_id,
            entry.path,
            entry.fat.start,
            entry.fat.len()
        );
    }
    out
}

pub fn format_fpk(rom: &Rom<'_>, path: &str) -> Result<String, NdsError> {
    let Some(res) = rom.nitrofs().file_by_path(path) else {
        return Err(NdsError::InvalidFileName);
    };
    let payload = res?;
    let archive = FpkArchive::parse(payload)?;
    let mut out = String::new();
    for entry in archive.entries() {
        let _ = writeln!(
            out,
            "{}\t{:#x}\t{}",
            entry.name,
            entry.offset,
            entry.data.len()
        );
    }
    Ok(out)
}

pub fn format_sdat(rom: &Rom<'_>) -> Result<String, String> {
    let sdat_path = rom.profile().sdat_path;
    let Some(res) = rom.nitrofs().file_by_path(sdat_path) else {
        return Err(format!("missing {sdat_path}"));
    };
    let payload = res.map_err(|err| format!("nds error: {err}"))?;
    let sdat = Sdat::parse(payload).map_err(|err| format!("sdat error: {err}"))?;
    let mut out = String::new();
    let _ = writeln!(out, "fat_entries={}", sdat.fat().len());
    let _ = writeln!(out, "sequences={}", sdat.sequences().len());
    let _ = writeln!(out, "banks={}", sdat.banks().len());
    let _ = writeln!(out, "wave_archives={}", sdat.wave_archives().len());
    let _ = writeln!(out, "streams={}", sdat.streams().len());
    Ok(out)
}

pub fn sample_save_slot_bytes() -> Result<Vec<u8>, String> {
    let mut slot = SaveSlot::empty();
    slot.header.play_time_bits = 0x1E | (0x15 << 6) | (0x04 << 12);
    slot.payload[0..4].copy_from_slice(&0x1122_3344u32.to_le_bytes());
    slot.payload[4..8].copy_from_slice(&0x5566_7788u32.to_le_bytes());
    slot.payload[0x100..0x104].copy_from_slice(&0xCAFE_BABEu32.to_le_bytes());
    slot.refresh_checksum();
    slot.to_bytes().map_err(|err| format!("save error: {err}"))
}
