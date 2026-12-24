use std::fs;
use std::path::Path;

use crate::LinkError;
use crate::cartridge::Cartridge;
use crate::cli::{Action, Command, USAGE, VERSION};
use crate::output::Staged;
use crate::report::Report;

pub fn run(command: &Command, expected: &str) -> Result<String, LinkError> {
    let report = match &command.action {
        Action::Help => return Ok(format!("{USAGE}\n")),
        Action::Version => return Ok(format!("{VERSION}\n")),
        Action::Original { rom, out } => original(rom, out, expected)?,
    };
    Ok(report.print(command.as_json))
}

fn require_other_file(rom: &Path, out: &Path) -> Result<(), LinkError> {
    let source = fs::canonicalize(rom).map_err(LinkError::at(rom))?;
    if fs::exists(out).map_err(LinkError::at(out))? {
        let target = fs::canonicalize(out).map_err(LinkError::at(out))?;
        if source == target {
            return Err(LinkError::refused("the ROM would be written over itself"));
        }
    }
    Ok(())
}

fn original(rom: &Path, out: &Path, expected: &str) -> Result<Report, LinkError> {
    require_other_file(rom, out)?;
    let cartridge = Cartridge::open(rom, expected)?;
    let (startup, memory) = cartridge.load()?;
    let changes = cartridge.changes(&startup, &memory)?;
    let mut staged = Staged::new(out)?;
    let built = cartridge.store(&changes, &mut staged)?;
    if built != cartridge.digest() {
        return Err(LinkError::refused(format!(
            "the ROM built again is {built}"
        )));
    }
    staged.publish()?;
    Ok(Report::new("OK", "original")
        .text("rom", cartridge.digest())
        .text("built", built))
}
