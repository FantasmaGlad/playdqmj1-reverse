use playdqmj1_core::nds::Rom;

use super::{Evidence, Seed, Territory, survey};
use crate::MapError;
use crate::decode::Mode;
use crate::image::{Module, split};
use crate::trace::Defect;

#[derive(Debug, Clone)]
pub struct Survey<'a> {
    pub territories: Vec<Territory<'a>>,
    pub tables: Vec<(Module, u32)>,
}

pub fn survey_rom<'a>(rom: &Rom<'a>) -> Result<Survey<'a>, MapError> {
    let images = split(rom)?;
    let header = rom.header();
    let entries = [
        (Module::Arm9, header.arm9.entry_address),
        (Module::Arm7, header.arm7.entry_address),
    ];
    let mut seeds: Vec<Seed> = entries
        .into_iter()
        .map(|(module, pointer)| seed(module, pointer, Evidence::Entry, pointer))
        .collect();
    let mut tables = Vec::new();
    for overlay in rom.arm9_overlays() {
        let found = Module::overlay(overlay.id);
        let Some(image) = images.iter().find(|image| Some(image.module) == found) else {
            return Err(MapError::UnknownOverlay(overlay.id));
        };
        let (start, end) = (overlay.static_init_start, overlay.static_init_end);
        if start > end || start < image.address || end > image.end() {
            return Err(MapError::UnreadableOverlay(overlay.id));
        }
        tables.push((image.module, start));
        for (address, pointer) in image.words(start, end) {
            if pointer != 0 {
                seeds.push(seed(image.module, pointer, Evidence::Initializer, address));
            }
        }
    }
    for seed in &seeds {
        let image = images.iter().find(|image| image.module == seed.module);
        if !image.is_some_and(|image| image.holds(seed.address)) {
            return Err(MapError::EntryOutside(seed.module, seed.address));
        }
    }
    let territories = survey(images, &seeds);
    require_sound(&territories)?;
    Ok(Survey {
        territories,
        tables,
    })
}

fn require_sound(territories: &[Territory<'_>]) -> Result<(), MapError> {
    let mut refusals = Vec::new();
    for territory in territories {
        for (address, function) in &territory.functions {
            let broken = function.body.defects.iter().find(|defect| match defect {
                Defect::FallsThrough(next) => !territory.functions.contains_key(next),
                Defect::LiteralOutside(_) => false,
                _ => true,
            });
            if let Some(defect) = broken {
                let module = territory.image.module;
                refusals.push(format!(
                    "{module}: {address:#010x} is no function: {defect}"
                ));
            }
        }
    }
    if refusals.is_empty() {
        Ok(())
    } else {
        Err(MapError::Refused(refusals))
    }
}

fn seed(module: Module, pointer: u32, evidence: Evidence, origin: u32) -> Seed {
    let (address, mode) = Mode::of_pointer(pointer);
    Seed {
        module,
        address,
        mode,
        evidence,
        origin,
    }
}
