use std::fs::File;
use std::io::Read;
use std::path::Path;

use crate::ExtractError;

pub const MAX_ROM_BYTES: u64 = 512 * 1024 * 1024;

pub fn read_rom(path: &Path) -> Result<Vec<u8>, ExtractError> {
    let too_large = || ExtractError::RomTooLarge(path.to_path_buf());
    let file = File::open(path).map_err(ExtractError::at(path))?;
    let len = file.metadata().map_err(ExtractError::at(path))?.len();
    if len > MAX_ROM_BYTES {
        return Err(too_large());
    }
    let mut bytes = Vec::new();
    let read = file
        .take(MAX_ROM_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(ExtractError::at(path))?;
    if read as u64 > MAX_ROM_BYTES {
        return Err(too_large());
    }
    Ok(bytes)
}
