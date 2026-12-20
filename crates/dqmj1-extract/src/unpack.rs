use std::collections::BTreeMap;
use std::fs;
use std::path::{Component, Path, PathBuf};

use playdqmj1_core::nds::{FpkArchive, Rom};

use crate::ExtractError;
use crate::sha256::sha256_hex;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnpackOptions {
    pub unpack_fpk: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnpackReport {
    pub files_written: usize,
    pub manifest_sha256: String,
}

pub fn unpack_rom_bytes(
    bytes: &[u8],
    out_dir: &Path,
    options: UnpackOptions,
) -> Result<UnpackReport, ExtractError> {
    let rom = Rom::parse(bytes)?;
    fs::create_dir_all(out_dir)?;
    let mut manifest: BTreeMap<String, (usize, String)> = BTreeMap::new();

    write_tracked(out_dir, "arm9.bin", rom.arm9()?, &mut manifest)?;
    write_tracked(out_dir, "arm7.bin", rom.arm7()?, &mut manifest)?;

    for ovl in rom.arm9_overlays() {
        let rel = format!("overlays/arm9_overlay_{:04}.bin", ovl.id);
        write_tracked(out_dir, &rel, rom.overlay_bytes(ovl)?, &mut manifest)?;
    }

    let mut sorted_entries: Vec<_> = rom.nitrofs().entries().iter().collect();
    sorted_entries.sort_by(|a, b| a.path.cmp(&b.path));

    for entry in sorted_entries {
        let payload = rom.nitrofs().file_by_id(usize::from(entry.file_id))?;
        let rel = format!("nitrofs/{}", entry.path);
        write_tracked(out_dir, &rel, payload, &mut manifest)?;
        if options.unpack_fpk && payload.starts_with(b"FPK\0") {
            let archive = FpkArchive::parse(payload)?;
            for inner in archive.entries() {
                let inner_rel = format!("fpk/{}/{}", entry.path, inner.name);
                write_tracked(out_dir, &inner_rel, inner.data, &mut manifest)?;
            }
        }
    }

    let mut manifest_text = String::new();
    for (rel, (size, digest)) in &manifest {
        use std::fmt::Write as _;
        let _ = writeln!(&mut manifest_text, "{digest}\t{size}\t{rel}");
    }
    let manifest_bytes = manifest_text.as_bytes();
    fs::write(out_dir.join("manifest.tsv"), manifest_bytes)?;
    Ok(UnpackReport {
        files_written: manifest.len(),
        manifest_sha256: sha256_hex(manifest_bytes),
    })
}

pub fn unpack_rom_path(
    rom_path: &Path,
    out_dir: &Path,
    options: UnpackOptions,
) -> Result<UnpackReport, ExtractError> {
    let bytes = fs::read(rom_path)?;
    unpack_rom_bytes(&bytes, out_dir, options)
}

fn write_tracked(
    root: &Path,
    rel: &str,
    data: &[u8],
    manifest: &mut BTreeMap<String, (usize, String)>,
) -> Result<(), ExtractError> {
    let dest = safe_join(root, rel)?;
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(&dest, data)?;
    manifest.insert(rel.to_owned(), (data.len(), sha256_hex(data)));
    Ok(())
}

fn safe_join(root: &Path, rel: &str) -> Result<PathBuf, ExtractError> {
    let rel_path = Path::new(rel);
    if rel_path.is_absolute() {
        return Err(ExtractError::InvalidPath(rel.to_owned()));
    }
    let mut out = root.to_path_buf();
    for comp in rel_path.components() {
        match comp {
            Component::Normal(part) => out.push(part),
            _ => return Err(ExtractError::InvalidPath(rel.to_owned())),
        }
    }
    Ok(out)
}
