use std::fs;
use std::path::Path;

use super::tree::{SYMBOLS, refused};
use crate::MapError;
use crate::facts::read_digits;
use crate::files::read_text;

pub const FILE: &str = "justified.txt";
const MOTIVES: [&str; 4] = ["outside", "across", "sign", "shape"];
const FOR_OTHER_TOOLS: [&str; 2] = ["result", "strict"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Excuse {
    pub line: usize,
    pub function: String,
    pub site: u32,
    pub field: String,
    pub motive: String,
    pub proof: String,
}

pub fn read(root: &Path) -> Result<Vec<Excuse>, MapError> {
    let path = root.join(SYMBOLS).join(FILE);
    if !fs::exists(&path).map_err(MapError::at(&path))? {
        return Ok(Vec::new());
    }
    let text = read_text(&path)?;
    let mut found = Vec::new();
    let mut before = "";
    for (index, line) in text.lines().enumerate() {
        let line_number = index + 1;
        let refuse = |reason: &str| refused(&path, format!("line {line_number}: {reason}"));
        let (kind, rest) = line.split_once(' ').unwrap_or((line, ""));
        if FOR_OTHER_TOOLS.contains(&kind) {
            continue;
        }
        if kind != "access" {
            return Err(refuse("starts with no known word"));
        }
        let malformed =
            || refuse("is not access <function> 0x<address> <field> <motive> : <proof>");
        let (place, proof) = rest.split_once(" : ").ok_or_else(malformed)?;
        let words: Vec<&str> = place.split(' ').collect();
        let [function, address, field, motive] = words.as_slice() else {
            return Err(malformed());
        };
        let site = read_digits(address).ok_or_else(malformed)?;
        let known = MOTIVES.contains(motive);
        if function.is_empty() || field.is_empty() || !known || proof.trim().is_empty() {
            return Err(malformed());
        }
        let key = line.split_once(" : ").map_or(line, |(key, _)| key);
        if key <= before {
            return Err(refuse("is given twice or not sorted"));
        }
        before = key;
        found.push(Excuse {
            line: line_number,
            function: (*function).to_owned(),
            site,
            field: (*field).to_owned(),
            motive: (*motive).to_owned(),
            proof: proof.to_owned(),
        });
    }
    Ok(found)
}
