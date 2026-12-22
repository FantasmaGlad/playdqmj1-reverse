use std::path::{Path, PathBuf};

use crate::ExtractError;

pub const MAX_COMPONENT_BYTES: usize = 255;
pub const MAX_PATH_BYTES: usize = 1_024;

const RESERVED_NAMES: [&str; 6] = ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"];
const RESERVED_PORTS: [&str; 2] = ["COM", "LPT"];
const PORT_NUMBERS: [&str; 12] = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "\u{b9}", "\u{b2}", "\u{b3}",
];

pub fn safe_join(root: &Path, rel: &str) -> Result<PathBuf, ExtractError> {
    if rel.len() > MAX_PATH_BYTES || !rel.split('/').all(is_portable_name) {
        return Err(ExtractError::InvalidPath(rel.to_owned()));
    }
    let mut out = root.to_path_buf();
    out.extend(rel.split('/'));
    Ok(out)
}

fn is_portable_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= MAX_COMPONENT_BYTES
        && !name.ends_with(['.', ' '])
        && !name.contains(|c: char| c.is_control() || "\\/:*?\"<>|".contains(c))
        && !is_reserved_on_windows(name)
}

fn is_reserved_on_windows(name: &str) -> bool {
    let stem = name.split('.').next().unwrap_or(name);
    let stem = stem.trim_end_matches(' ').to_uppercase();
    RESERVED_NAMES.contains(&stem.as_str())
        || RESERVED_PORTS.iter().any(|port| {
            stem.strip_prefix(port)
                .is_some_and(|number| PORT_NUMBERS.contains(&number))
        })
}
