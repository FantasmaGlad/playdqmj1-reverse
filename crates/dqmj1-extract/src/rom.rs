use std::fs::File;
use std::io::{self, Read};
use std::path::Path;

use crate::ExtractError;

pub const MAX_ROM_BYTES: u64 = 512 * 1024 * 1024;

pub fn read_rom(path: &Path) -> Result<Vec<u8>, ExtractError> {
    let file = File::open(path).map_err(ExtractError::at(path))?;
    let announced = file.metadata().map_err(ExtractError::at(path))?.len();
    read_at_most(file, announced, MAX_ROM_BYTES)
        .map_err(ExtractError::at(path))?
        .ok_or_else(|| ExtractError::RomTooLarge(path.to_path_buf()))
}

pub fn read_at_most(source: impl Read, announced: u64, limit: u64) -> io::Result<Option<Vec<u8>>> {
    if announced > limit {
        return Ok(None);
    }
    let mut bytes = Vec::new();
    let read = source
        .take(limit.saturating_add(1))
        .read_to_end(&mut bytes)?;
    Ok((read as u64 <= limit).then_some(bytes))
}
