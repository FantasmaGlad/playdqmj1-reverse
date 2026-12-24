use std::fs;
use std::path::{Path, PathBuf};

use dqmj1_extract::rom::{read_at_most, read_rom};
use playdqmj1_core::nds::{Region, Rom};

use crate::MapError;
use crate::facts::{Facts, JAPAN, build};
use crate::flow::Reading;
use crate::image::{Image, Module};
use crate::json::one_entry_per_line;
use crate::status::status;
use crate::survey::{Survey, survey_rom};

pub const FACTS: &str = "facts.json";
pub const ACCESSES: &str = "accesses.json";
pub const FLOW: &str = "flow.json";
pub const STATUS: &str = "status.json";
pub const NOTES: &str = "notes.json";
const MAX_FILE_MEBIBYTES: u64 = 8;
pub const MAX_FILE_BYTES: u64 = MAX_FILE_MEBIBYTES * 1024 * 1024;

pub fn facts_path(map: &Path, module: Module) -> PathBuf {
    map.join(module.name()).join(FACTS)
}

pub fn flow_path(map: &Path, module: Module) -> PathBuf {
    map.join(module.name()).join(FLOW)
}

pub fn accesses_path(map: &Path, module: Module) -> PathBuf {
    map.join(module.name()).join(ACCESSES)
}

pub fn notes_path(map: &Path, module: Module) -> PathBuf {
    map.join(module.name()).join(NOTES)
}

pub fn with_rom<T>(
    path: &Path,
    region: Region,
    work: impl FnOnce(&Rom<'_>) -> Result<T, MapError>,
) -> Result<T, MapError> {
    let bytes = read_rom(path)?;
    let rom = Rom::parse(&bytes)?;
    let found = rom.profile().region;
    if found != region {
        return Err(MapError::OtherRegion {
            expected: region,
            found,
        });
    }
    work(&rom)
}

pub fn with_survey<T>(
    path: &Path,
    region: Region,
    work: impl FnOnce(&Survey<'_>) -> Result<T, MapError>,
) -> Result<T, MapError> {
    with_rom(path, region, |rom| work(&survey_rom(rom)?))
}

pub fn facts_of(survey: &Survey<'_>) -> Vec<Facts> {
    build(&survey.territories, &survey.tables)
}

pub fn write_facts(map: &Path, facts: &[Facts]) -> Result<(), MapError> {
    for module in facts {
        let path = facts_path(map, module.module);
        write(&path, one_entry_per_line(&module.to_value()).as_bytes())?;
    }
    write_status(map, facts)
}

pub fn write_reading(map: &Path, reading: &Reading) -> Result<(), MapError> {
    for flow in &reading.flows {
        let path = flow_path(map, flow.module);
        write(&path, one_entry_per_line(&flow.to_value()).as_bytes())?;
    }
    for found in &reading.accesses {
        let path = accesses_path(map, found.module);
        write(&path, one_entry_per_line(&found.to_value()).as_bytes())?;
    }
    Ok(())
}

pub fn write_status<'a>(
    map: &Path,
    facts: impl IntoIterator<Item = &'a Facts>,
) -> Result<(), MapError> {
    let status = one_entry_per_line(&status(facts)?);
    write(&map.join(STATUS), status.as_bytes())
}

pub fn require_no_counterparts(map: &Path) -> Result<(), MapError> {
    for module in Module::ALL {
        let path = facts_path(map, module);
        let known = fs::exists(&path).map_err(MapError::at(&path))?;
        if known && read_text(&path)?.contains(&format!("\"{JAPAN}\"")) {
            let reason = "holds Japanese counterparts, give --jpn to keep them";
            return Err(MapError::Refused(vec![format!("{module}: {reason}")]));
        }
    }
    Ok(())
}

pub fn write_images(out: &Path, survey: &Survey<'_>) -> Result<(), MapError> {
    let mut layout = Vec::new();
    for territory in &survey.territories {
        let Image {
            module,
            address,
            bytes,
            zeroed,
        } = &territory.image;
        let size = bytes.len();
        layout.push(format!("module {module} {address:#010x} {size} {zeroed}"));
        write(&out.join(format!("{module}.bin")), bytes)?;
    }
    for territory in &survey.territories {
        for (address, function) in &territory.functions {
            if function.evidence.is_declared() {
                let module = territory.image.module;
                layout.push(format!("entry {module} {address:#010x}"));
            }
        }
    }
    let layout = layout.join("\n") + "\n";
    write(&out.join("layout.txt"), layout.as_bytes())
}

pub fn write(path: &Path, bytes: &[u8]) -> Result<(), MapError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(MapError::at(parent))?;
    }
    fs::write(path, bytes).map_err(MapError::at(path))
}

pub fn read_file(path: &Path) -> Result<Vec<u8>, MapError> {
    let file = fs::File::open(path).map_err(MapError::at(path))?;
    let announced = file.metadata().map_err(MapError::at(path))?.len();
    let reason = format!("{}: larger than {MAX_FILE_MEBIBYTES} MiB", path.display());
    read_at_most(file, announced, MAX_FILE_BYTES)
        .map_err(MapError::at(path))?
        .ok_or_else(|| MapError::Refused(vec![reason]))
}

pub fn read_text(path: &Path) -> Result<String, MapError> {
    let refused = |_| MapError::Refused(vec![format!("{}: not UTF-8", path.display())]);
    String::from_utf8(read_file(path)?).map_err(refused)
}
