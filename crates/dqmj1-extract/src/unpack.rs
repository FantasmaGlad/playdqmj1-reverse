use std::fmt;
use std::path::Path;

use playdqmj1_core::nds::{FpkArchive, Rom};

use crate::ExtractError;
use crate::digest::sha256_hex;
use crate::output::FileSet;
use crate::rom::read_rom;

pub const MANIFEST: &str = "manifest.tsv";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnpackOptions {
    pub unpack_fpk: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnpackReport {
    pub files_written: usize,
    pub manifest_sha256: String,
}

impl fmt::Display for UnpackReport {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "files_written={}", self.files_written)?;
        writeln!(f, "manifest_sha256={}", self.manifest_sha256)
    }
}

pub fn unpack_rom_bytes(
    bytes: &[u8],
    out_dir: &Path,
    options: UnpackOptions,
) -> Result<UnpackReport, ExtractError> {
    let rom = Rom::parse(bytes)?;
    let copies = if options.unpack_fpk { 2 } else { 1 };
    let files = list_files(&rom, options, bytes.len().saturating_mul(copies))?;
    let manifest = describe(&files);
    files.write_to(out_dir, (MANIFEST, &manifest))?;
    Ok(UnpackReport {
        files_written: files.iter().count(),
        manifest_sha256: sha256_hex(manifest.as_bytes()),
    })
}

pub fn unpack_rom_path(
    rom_path: &Path,
    out_dir: &Path,
    options: UnpackOptions,
) -> Result<UnpackReport, ExtractError> {
    unpack_rom_bytes(&read_rom(rom_path)?, out_dir, options)
}

fn list_files<'a>(
    rom: &Rom<'a>,
    options: UnpackOptions,
    limit: usize,
) -> Result<FileSet<'a>, ExtractError> {
    let mut files = FileSet::within(limit);
    files.add("arm9.bin".to_owned(), rom.arm9()?)?;
    files.add("arm7.bin".to_owned(), rom.arm7()?)?;
    for overlay in rom.arm9_overlays() {
        let path = format!("overlays/arm9_overlay_{:04}.bin", overlay.id);
        files.add(path, rom.overlay_bytes(overlay)?)?;
    }
    for entry in rom.nitrofs().entries() {
        let payload = rom.nitrofs().file_by_id(usize::from(entry.file_id))?;
        files.add(format!("nitrofs/{}", entry.path), payload)?;
        if options.unpack_fpk && payload.starts_with(b"FPK\0") {
            for inner in FpkArchive::parse(payload)?.entries() {
                files.add(format!("fpk/{}/{}", entry.path, inner.name), inner.data)?;
            }
        }
    }
    Ok(files)
}

fn describe(files: &FileSet<'_>) -> String {
    let mut text = String::new();
    for (path, data) in files.iter() {
        let size = data.len().to_string();
        text.extend([&sha256_hex(data), "\t", &size, "\t", path, "\n"]);
    }
    text
}
