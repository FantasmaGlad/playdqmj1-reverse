use std::collections::{BTreeMap, BTreeSet};

use dqmj1_map::decode::Mode;
use dqmj1_map::image::Module;

use crate::LinkError;
use crate::branch::hook;
use crate::chart::{Chart, Function, Place};
use crate::error::Refusals;
use crate::linker::{Absolute, Absolutes, aim_elsewhere, link};
use crate::memory::Memory;
use crate::object::{Object, Objects};
use crate::output::Workshop;
use crate::place::{ITCM_END, Placed, Pool};
use crate::reading::read_functions;
use crate::symbols::Symbols;
use crate::witness::{Candidate, Stubs, Witness};

const TRAP: [u8; 4] = 0xE7FF_DEFF_u32.to_le_bytes();
const LONGEST_HOOK: u32 = 14;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Installed {
    pub place: Place,
    pub name: String,
    pub placed: u32,
    pub entry: u32,
    pub written: bool,
    pub counter: Option<u32>,
}

#[derive(Debug, Default)]
pub struct Outcome {
    pub installed: Vec<Installed>,
    pub common: Vec<String>,
    pub doubtful: Vec<String>,
    pub compiled: u32,
    pub freed: u32,
    pub overflow: u32,
    pub fast_constants: Vec<String>,
    pub uncounted: usize,
}

pub fn build(
    memory: &mut Memory,
    chart: &Chart,
    symbols: &Symbols,
    objects: &Objects,
    workshop: &Workshop,
    witness: &Witness,
) -> Result<Outcome, LinkError> {
    let written = objects.written();
    let doubtful = require_private_bodies(memory, chart, &written)?;
    let mut pools = rooms(chart, symbols, objects)?;
    let mut outcome = Outcome {
        doubtful,
        ..Outcome::default()
    };
    let mut fast = fast_pool(memory)?;
    let placed = place_all(objects.all(), &mut pools, &mut fast, &mut outcome)?;
    let absolutes = absolutes(symbols, objects.all(), |_| None);
    let mut pieces = link(workshop, objects.all(), &placed, &absolutes)?;
    for place in written.keys() {
        if let Some(function) = chart.function(*place) {
            blank(memory, place.0, function.start(), function.end())?;
            outcome.freed += function.span.size;
        }
    }
    let (candidates, common) = candidates(objects, &placed);
    let stubs = Stubs::choose(witness, &candidates, &mut fast)?;
    let counted = candidates
        .iter()
        .filter(|one| stubs.placed.contains_key(&one.place));
    let hooks = counted.filter_map(|one| {
        let function = chart.function(one.place)?;
        Some((one.name.as_str(), function.pointer()))
    });
    aim_elsewhere(objects.all(), &placed, &mut pieces, &hooks.collect())?;
    write_pieces(memory, &placed, &pieces)?;
    stubs.write(memory)?;
    outcome.installed = install(memory, chart, candidates, &stubs)?;
    outcome.common = common;
    outcome.uncounted = stubs.uncounted;
    Ok(outcome)
}

fn rooms(
    chart: &Chart,
    symbols: &Symbols,
    objects: &Objects,
) -> Result<BTreeMap<Module, Pool>, LinkError> {
    let mut refusals = Refusals::default();
    let mut pools: BTreeMap<Module, Pool> = BTreeMap::new();
    for (place, name) in &objects.written() {
        let Some(function) = chart.function(*place) else {
            continue;
        };
        let reserved = reserved(function, objects.value_of(name));
        let start = function.start() + reserved;
        if start > function.end() {
            refusals.add(format!("{name} is too short for a jump to its replacement"));
        }
        for address in symbols.inside(place.0, function.start() + 1, function.end()) {
            refusals.add(format!("{address:#010x} is a symbol inside {name}"));
        }
        pools.entry(place.0).or_default().add(start, function.end());
    }
    refusals.into_result()?;
    Ok(pools)
}

fn reserved(function: &Function, pointer: u32) -> u32 {
    let near = function.start() & !3 | pointer & 1;
    let hook = hook(function.mode, function.start(), near);
    let size = hook.and_then(|hook| u32::try_from(hook.len()).ok());
    size.unwrap_or(LONGEST_HOOK)
}

pub fn fast_pool(memory: &Memory) -> Result<Pool, LinkError> {
    let region = memory
        .region(Module::Arm9Itcm)
        .filter(|region| region.zeroed == 0);
    let region = region.ok_or_else(|| LinkError::refused("the fast memory is not free"))?;
    let mut pool = Pool::default();
    pool.add(region.end(), ITCM_END);
    Ok(pool)
}

pub fn require_private_bodies(
    memory: &Memory,
    chart: &Chart,
    written: &BTreeMap<Place, &str>,
) -> Result<Vec<String>, LinkError> {
    let mut refusals = Refusals::default();
    let mut doubtful = Vec::new();
    read_functions(memory, chart, memory.modules(), |reading| {
        let reader = reading.place();
        let read: BTreeSet<u32> = reading.loaded().collect();
        let used: BTreeSet<u32> = reading.used(chart).chain(reading.entered(chart)).collect();
        for address in used {
            for place in chart.holding(reader.0, address) {
                let Some(name) = written.get(&place) else {
                    continue;
                };
                if place == reader || (place.1 == address && !read.contains(&address)) {
                    continue;
                }
                let (module, (from, start)) = (place.0, reader);
                let shown =
                    format!("{from} {start:#010x} uses {address:#010x} inside {module} {name}");
                if chart.explains(from, module, address) {
                    doubtful.push(shown);
                } else {
                    refusals.add(shown);
                }
            }
        }
    });
    for address in memory.entries() {
        let holders = chart.holding(Module::Arm9, *address);
        for name in holders.filter_map(|place| written.get(&place).filter(|_| place.1 != *address))
        {
            refusals.add(format!("the header names {address:#010x} inside {name}"));
        }
    }
    refusals.into_result()?;
    doubtful.extend(doubtful_data(memory, chart, written));
    Ok(doubtful)
}

fn doubtful_data(memory: &Memory, chart: &Chart, written: &BTreeMap<Place, &str>) -> Vec<String> {
    let mut doubtful = Vec::new();
    for image in memory.modules().filter_map(|module| memory.image(module)) {
        let spans = chart.data(image.module).iter();
        for (site, value) in spans.flat_map(|span| image.words(span.address, span.end())) {
            let from = image.module;
            let holders = chart.holding(from, value).filter(|place| place.1 != value);
            for name in holders.filter_map(|place| written.get(&place)) {
                doubtful.push(format!(
                    "{from} {site:#010x} holds {value:#010x} inside {name}"
                ));
            }
        }
    }
    doubtful
}

fn place_all(
    objects: &[Object],
    pools: &mut BTreeMap<Module, Pool>,
    fast: &mut Pool,
    outcome: &mut Outcome,
) -> Result<Vec<Placed>, LinkError> {
    let mut waiting = Vec::new();
    for (index, object) in objects.iter().enumerate() {
        waiting.extend(
            object
                .pieces()
                .map(|(section, piece)| (index, object, section, piece)),
        );
    }
    waiting.sort_by_key(|(index, _, section, piece)| {
        (std::cmp::Reverse(piece.size), *index, *section)
    });
    let mut placed = Vec::with_capacity(waiting.len());
    for (object, owner, section, piece) in waiting {
        let (size, align) = (piece.size, piece.align);
        let home = pools.get_mut(&owner.module);
        let home = home.and_then(|pool| pool.smallest(size, align));
        let (module, address) = if let Some(address) = home {
            (owner.module, address)
        } else {
            let full = || {
                let (name, path) = (&piece.name, &owner.path);
                LinkError::refused(format!("{path}.o {name}: no room for its {size} bytes"))
            };
            outcome.overflow += size;
            outcome.fast_constants.extend(owner.constants(piece));
            let address = fast.first(size, align).ok_or_else(full)?;
            (Module::Arm9Itcm, address)
        };
        outcome.compiled += size;
        placed.push(Placed {
            object,
            section,
            module,
            address,
        });
    }
    placed.sort_by_key(|piece| (piece.module, piece.address));
    Ok(placed)
}

pub fn absolutes(
    symbols: &Symbols,
    objects: &[Object],
    moved: impl Fn(Place) -> Option<u32>,
) -> Absolutes {
    let exports = objects.iter().flat_map(|object| &object.exports);
    let defined: BTreeSet<&String> = exports.map(|export| &export.name).collect();
    let needs = objects.iter().flat_map(|object| &object.needs);
    let mut absolutes = Absolutes::new();
    for name in needs.filter(|name| !defined.contains(name)) {
        if let Some(symbol) = symbols.get(name) {
            let pointer = moved(symbol.place).unwrap_or(symbol.pointer);
            let is_function = symbol.is_function;
            absolutes.insert(
                name.clone(),
                Absolute {
                    pointer,
                    is_function,
                },
            );
        }
    }
    absolutes
}

pub fn blank(memory: &mut Memory, module: Module, start: u32, end: u32) -> Result<(), LinkError> {
    let size = end.saturating_sub(start) as usize;
    let bytes: Vec<u8> = TRAP.into_iter().cycle().take(size).collect();
    memory.write(module, start, &bytes)
}

pub fn write_pieces(
    memory: &mut Memory,
    placed: &[Placed],
    pieces: &[Vec<u8>],
) -> Result<(), LinkError> {
    for (place, bytes) in placed.iter().zip(pieces) {
        let size = u32::try_from(bytes.len()).unwrap_or(u32::MAX);
        if place.module == Module::Arm9Itcm {
            memory.extend(Module::Arm9Itcm, place.address.saturating_add(size));
        }
        memory.write(place.module, place.address, bytes)?;
    }
    Ok(())
}

pub fn pointers(objects: &[Object], placed: &[Placed]) -> Vec<(Option<Place>, String, u32)> {
    let mut pointers = Vec::new();
    for (index, object) in objects.iter().enumerate() {
        for export in &object.exports {
            let mut pieces = placed.iter();
            let piece =
                pieces.find(|piece| piece.object == index && piece.section == export.section);
            if let Some(piece) = piece {
                pointers.push((
                    export.place,
                    export.name.clone(),
                    piece.address + export.value,
                ));
            }
        }
    }
    pointers.sort();
    pointers
}

fn candidates(objects: &Objects, placed: &[Placed]) -> (Vec<Candidate>, Vec<String>) {
    let (mut candidates, mut common) = (Vec::new(), Vec::new());
    for (place, name, pointer) in pointers(objects.all(), placed) {
        match place {
            Some(place) => candidates.push(Candidate {
                place,
                name,
                pointer,
                written: true,
                refused: None,
            }),
            None => common.push(name),
        }
    }
    (candidates, common)
}

fn install(
    memory: &mut Memory,
    chart: &Chart,
    candidates: Vec<Candidate>,
    stubs: &Stubs,
) -> Result<Vec<Installed>, LinkError> {
    let mut installed = Vec::with_capacity(candidates.len());
    for candidate in candidates {
        let Candidate {
            place,
            name,
            pointer,
            ..
        } = candidate;
        let lost = || LinkError::refused(format!("{name} is out of reach"));
        let function = chart.function(place).ok_or_else(lost)?;
        let stub = stubs.placed.get(&place);
        let target = stub.map_or(pointer, |stub| stub.address);
        let hook = hook(function.mode, function.start(), target);
        let hook = hook.filter(|hook| hook.len() <= reserved(function, pointer) as usize);
        memory.write(place.0, function.start(), &hook.ok_or_else(lost)?)?;
        installed.push(Installed {
            place,
            name,
            placed: Mode::of_pointer(pointer).0,
            entry: function.pointer(),
            written: true,
            counter: stub.map(|stub| stub.counter()),
        });
    }
    Ok(installed)
}
