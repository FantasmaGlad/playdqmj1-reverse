use std::collections::{BTreeMap, BTreeSet};

use crate::MapError;
use crate::decode::Mode;
use crate::image::Module;
use crate::survey::{Function, Survey, Territory};

const MAX_LINES: usize = 1 << 20;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Cause {
    Same,
    Unreached,
    Merged,
    OtherOverlay,
    JumpTarget,
    InData,
    OtherMode,
    Split,
    EndsEarlier,
    EndsLater,
}

impl Cause {
    pub const fn name(self) -> &'static str {
        match self {
            Self::Same => "same",
            Self::Unreached => "map only, no function of Ghidra covers it",
            Self::Merged => "map only, Ghidra merges it with the function before",
            Self::OtherOverlay => {
                "Ghidra only, an address that resident code calls in another overlay"
            }
            Self::JumpTarget => "Ghidra only, inside a function of the map",
            Self::InData => "Ghidra only, in what the map holds as data",
            Self::OtherMode => "ARM on one side, Thumb on the other",
            Self::Split => "Ghidra ends the function where it starts another one",
            Self::EndsEarlier => "Ghidra ends the function earlier",
            Self::EndsLater => "Ghidra ends the function later",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Difference {
    pub module: Module,
    pub cause: Cause,
    pub address: u32,
    pub detail: String,
}

type Found = BTreeMap<(Module, u32), (Mode, BTreeSet<u32>)>;

pub fn read_functions(texts: &[String]) -> Result<Found, MapError> {
    let mut found = Found::new();
    for line in texts.iter().flat_map(|text| text.lines()).take(MAX_LINES) {
        let refused = || MapError::Refused(vec![format!("not a function: {line:?}")]);
        let (module, address, size, mode) = read_line(line).ok_or_else(refused)?;
        let entry = found.entry((module, address));
        let (known, ends) = entry.or_insert((mode, BTreeSet::new()));
        if *known != mode {
            return Err(refused());
        }
        ends.insert(address.checked_add(size).ok_or_else(refused)?);
    }
    Ok(found)
}

fn read_line(line: &str) -> Option<(Module, u32, u32, Mode)> {
    let words: Vec<&str> = line.split(' ').collect();
    let &[module, address, size, mode] = words.as_slice() else {
        return None;
    };
    let mode = match mode {
        "arm" => Mode::Arm,
        "thumb" => Mode::Thumb,
        _ => return None,
    };
    let address = u32::from_str_radix(address.strip_prefix("0x")?, 16).ok()?;
    Some((Module::named(module)?, address, size.parse().ok()?, mode))
}

pub fn compare(survey: &Survey<'_>, found: &Found) -> Vec<Difference> {
    let called = called_by_residents(survey);
    let mut differences = Vec::new();
    for territory in &survey.territories {
        let module = territory.image.module;
        let theirs = || found.range((module, 0)..=(module, u32::MAX));
        let mut add = |cause, address, detail| {
            differences.push(Difference {
                module,
                cause,
                address,
                detail,
            });
        };
        for (&address, function) in &territory.functions {
            let (cause, detail) = match found.get(&(module, address)) {
                Some((mode, ends)) => against(function, *mode, ends, |end| {
                    found.contains_key(&(module, end)) && !territory.functions.contains_key(&end)
                }),
                None => missing(function, theirs(), address),
            };
            add(cause, address, detail);
        }
        for (&(_, address), _) in theirs() {
            if territory.functions.contains_key(&address) {
                continue;
            }
            let (cause, detail) = extra(territory, address, called.contains(&address));
            add(cause, address, detail);
        }
    }
    differences
}

fn against(
    function: &Function,
    mode: Mode,
    ends: &BTreeSet<u32>,
    is_split: impl Fn(u32) -> bool,
) -> (Cause, String) {
    let end = function.body.code_end();
    let last = ends.last().copied().unwrap_or(function.body.entry);
    if mode != function.body.mode {
        return (Cause::OtherMode, mode.name().to_owned());
    }
    if ends.contains(&end) {
        return (Cause::Same, String::new());
    }
    let cause = match last < end {
        true if is_split(last) => Cause::Split,
        true => Cause::EndsEarlier,
        false => Cause::EndsLater,
    };
    (cause, format!("map {end:#010x}, Ghidra {last:#010x}"))
}

fn missing<'a>(
    function: &Function,
    theirs: impl Iterator<Item = (&'a (Module, u32), &'a (Mode, BTreeSet<u32>))>,
    address: u32,
) -> (Cause, String) {
    let covered = theirs
        .take_while(|((_, start), _)| *start < address)
        .any(|(_, (_, ends))| ends.last().is_some_and(|end| *end > address));
    let detail = format!(
        "{} from {:#010x}",
        function.evidence.name(),
        function.origin
    );
    if covered {
        (Cause::Merged, detail)
    } else {
        (Cause::Unreached, detail)
    }
}

fn extra(territory: &Territory<'_>, address: u32, called: bool) -> (Cause, String) {
    let Some(function) = territory.function_over(address) else {
        return (Cause::InData, String::new());
    };
    let detail = format!("inside {:#010x}", function.body.entry);
    if called && territory.image.module.is_overlay() {
        (Cause::OtherOverlay, detail)
    } else {
        (Cause::JumpTarget, detail)
    }
}

fn called_by_residents(survey: &Survey<'_>) -> BTreeSet<u32> {
    let residents = survey
        .territories
        .iter()
        .filter(|territory| !territory.image.module.is_overlay());
    residents
        .flat_map(|territory| territory.functions.values())
        .flat_map(|function| {
            let found = &function.references;
            let calls = found.calls.iter().chain(&found.jumps);
            let calls = calls.map(|(reference, _)| reference.address);
            calls.chain(found.pointers.iter().map(|reference| reference.address))
        })
        .collect()
}
