mod accesses;
mod cartridge;
mod citation;
mod counterparts;
mod evidence;
mod flow;
mod functions;
mod ledger;
mod memory;
mod notes;
mod proofs;
mod spans;

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};

use playdqmj1_core::nds::Rom;

use self::evidence::Claims;
pub use self::ledger::Key;
use self::ledger::Ledger;
use self::notes::Note;
use crate::MapError;
use crate::facts::Facts;
use crate::files::{
    ACCESSES, FACTS, FLOW, NOTES, STATUS, accesses_path, facts_path, flow_path, notes_path,
    read_text,
};
use crate::flow::{MODULES, ModuleAccesses, ModuleFlow, Reading};
use crate::image::Module;
use crate::json::{Schema, Value, one_entry_per_line, parse};
use crate::status::status;

const FACTS_SCHEMA: &str = include_str!("../../../../schema/facts.schema.json");
const ACCESSES_SCHEMA: &str = include_str!("../../../../schema/accesses.schema.json");
const FLOW_SCHEMA: &str = include_str!("../../../../schema/flow.schema.json");
const NOTES_SCHEMA: &str = include_str!("../../../../schema/notes.schema.json");
const STATUS_SCHEMA: &str = include_str!("../../../../schema/status.schema.json");
const GAME: &str = "game";
const START_CODE: Key = (Module::Arm9, 0x0200_0800);
const BESIDE_MODULES: [&str; 3] = ["README.md", ".gitattributes", STATUS];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Counts {
    pub functions: usize,
    pub notes: usize,
}

#[derive(Debug, Clone, Default)]
pub struct Refusals(Vec<String>);

impl Refusals {
    pub fn add(&mut self, owner: impl fmt::Display, reason: impl AsRef<str>) {
        self.0.push(format!("{owner}: {}", reason.as_ref()));
    }

    pub fn into_result(self) -> Result<(), MapError> {
        if self.0.is_empty() {
            Ok(())
        } else {
            Err(MapError::Refused(self.0))
        }
    }
}

pub type Charted = BTreeMap<Module, Facts>;

#[derive(Debug)]
pub struct Checked {
    pub charted: Charted,
    notes: Vec<Note>,
    claims: Claims,
}

impl Checked {
    pub fn is_game(&self, module: Module, address: u32) -> bool {
        let mut notes = self.notes.iter();
        let note = notes.find(|note| (note.module, note.address) == (module, address));
        note.is_some_and(|note| note.origin == GAME)
    }

    fn game(&self) -> BTreeSet<Key> {
        let game = self.notes.iter().filter(|note| note.origin == GAME);
        game.map(|note| (note.module, note.address)).collect()
    }
}

pub fn check(map: &Path) -> Result<Counts, MapError> {
    let checked = check_facts(map)?;
    let mut refusals = Refusals::default();
    let flows = check_flows(map, &checked, &mut refusals)?;
    check_accesses(map, &checked.charted, &flows, &mut refusals)?;
    check_status(map, &checked.charted, &mut refusals)?;
    refusals.into_result()?;
    let notes = checked.notes.len();
    let functions = checked
        .charted
        .values()
        .map(|facts| facts.functions.len())
        .sum();
    Ok(Counts { functions, notes })
}

pub fn check_facts(map: &Path) -> Result<Checked, MapError> {
    let charted = read_charted(map)?;
    let mut refusals = Refusals::default();
    memory::check(&charted, &mut refusals);
    for facts in charted.values() {
        spans::check(facts, &mut refusals);
        functions::check(facts, &charted, &mut refusals);
        counterparts::check(facts, &mut refusals);
    }
    let (notes, claims) = check_notes(map, &charted, &mut refusals)?;
    refusals.into_result()?;
    Ok(Checked {
        charted,
        notes,
        claims,
    })
}

fn read_charted(map: &Path) -> Result<Charted, MapError> {
    let mut refusals = Refusals::default();
    require_known_files(map, &mut refusals)?;
    let mut charted = Charted::new();
    let schema = schema(FACTS_SCHEMA)?;
    for module in Module::ALL {
        let text = read_text(&facts_path(map, module))?;
        let value = document(module, FACTS, &text, &schema, &mut refusals);
        if let Some(facts) = value.as_ref().and_then(Facts::read) {
            if facts.module == module {
                charted.insert(module, facts);
            } else {
                refusals.add(module, "facts.json describes another module");
            }
        }
    }
    refusals.into_result()?;
    Ok(charted)
}

fn check_flows(
    map: &Path,
    checked: &Checked,
    refusals: &mut Refusals,
) -> Result<Vec<ModuleFlow>, MapError> {
    let schema = schema(FLOW_SCHEMA)?;
    let known = flow::Known {
        game: &checked.game(),
        called: &flow::called(&checked.charted),
    };
    let mut flows = Vec::new();
    for module in MODULES {
        let text = read_text(&flow_path(map, module))?;
        let Some(value) = document(module, FLOW, &text, &schema, refusals) else {
            continue;
        };
        match ModuleFlow::read(&value).filter(|flow| flow.module == module) {
            Some(flow) => {
                if let Some(facts) = checked.charted.get(&module) {
                    flow::check(facts, &flow, &known, refusals);
                }
                flows.push(flow);
            }
            None => refusals.add(
                module,
                "flow.json is out of order or describes another module",
            ),
        }
    }
    Ok(flows)
}

fn check_accesses(
    map: &Path,
    charted: &Charted,
    flows: &[ModuleFlow],
    refusals: &mut Refusals,
) -> Result<(), MapError> {
    let schema = schema(ACCESSES_SCHEMA)?;
    let known = accesses::Known {
        charted,
        flows: accesses::index(flows),
    };
    for module in MODULES {
        let text = read_text(&accesses_path(map, module))?;
        let Some(value) = document(module, ACCESSES, &text, &schema, refusals) else {
            continue;
        };
        let found = ModuleAccesses::read(&value).filter(|found| found.module == module);
        if let (Some(found), Some(facts)) = (&found, charted.get(&module)) {
            accesses::check(facts, found, &known, refusals);
        } else {
            let reason = "accesses.json is out of order or describes another module";
            refusals.add(module, reason);
        }
    }
    Ok(())
}

fn read_all<T>(
    map: &Path,
    file: fn(&Path, Module) -> PathBuf,
    read: fn(&Value) -> Option<T>,
) -> Result<Vec<T>, MapError> {
    let modules = MODULES.into_iter().map(|module| {
        let path = file(map, module);
        let value = parse(&read_text(&path)?).ok();
        let reason = format!("{}: not a file of the map", path.display());
        let found = value.as_ref().and_then(read);
        found.ok_or(MapError::Refused(vec![reason]))
    });
    modules.collect()
}

pub fn read_accesses(map: &Path) -> Result<Vec<ModuleAccesses>, MapError> {
    read_all(map, accesses_path, ModuleAccesses::read)
}

pub fn read_flows(map: &Path) -> Result<Vec<ModuleFlow>, MapError> {
    read_all(map, flow_path, ModuleFlow::read)
}

fn check_notes(
    map: &Path,
    charted: &Charted,
    refusals: &mut Refusals,
) -> Result<(Vec<Note>, Claims), MapError> {
    let schema = schema(NOTES_SCHEMA)?;
    let mut book = notes::Book::default();
    for facts in charted.values() {
        let path = notes_path(map, facts.module);
        if !fs::exists(&path).map_err(MapError::at(&path))? {
            continue;
        }
        let text = read_text(&path)?;
        if let Some(value) = document(facts.module, NOTES, &text, &schema, refusals) {
            book.check(facts, &value, refusals);
        }
    }
    let ledger = Ledger::new(charted, &book.notes);
    notes::check_calls(charted, &ledger, refusals);
    let claims = evidence::check(&ledger, &book.notes, refusals);
    Ok((book.notes, claims))
}

fn check_status(map: &Path, charted: &Charted, refusals: &mut Refusals) -> Result<(), MapError> {
    let text = read_text(&map.join(STATUS))?;
    document("status", STATUS, &text, &schema(STATUS_SCHEMA)?, refusals);
    let expected = one_entry_per_line(&status(charted.values())?);
    if let Some(line) = first_difference(&text, &expected) {
        let reason = format!("status.json line {line} differs from what the map proves");
        refusals.add("status", reason);
    }
    Ok(())
}

fn schema(text: &str) -> Result<Schema, MapError> {
    let refused = |reason: String| MapError::Refused(vec![format!("schema: {reason}")]);
    let value = parse(text).map_err(|cause| refused(cause.to_string()))?;
    Schema::new(value).map_err(refused)
}

fn document(
    owner: impl fmt::Display + Copy,
    name: &str,
    text: &str,
    schema: &Schema,
    refusals: &mut Refusals,
) -> Option<Value> {
    let value = match parse(text) {
        Ok(value) => value,
        Err(cause) => {
            refusals.add(owner, format!("{name}: {cause}"));
            return None;
        }
    };
    let broken = schema.refusals(&value);
    for reason in &broken {
        refusals.add(owner, format!("{name}{reason}"));
    }
    if one_entry_per_line(&value) != text {
        refusals.add(owner, format!("{name} is not written one entry per line"));
    }
    broken.is_empty().then_some(value)
}

fn require_known_files(map: &Path, refusals: &mut Refusals) -> Result<(), MapError> {
    for entry in fs::read_dir(map).map_err(MapError::at(map))? {
        let path = entry.map_err(MapError::at(map))?.path();
        let name = path.file_name().and_then(|name| name.to_str());
        let module = name.and_then(Module::named);
        let Some(module) = module else {
            if !name.is_some_and(|name| BESIDE_MODULES.contains(&name)) {
                let reason = format!("{}: not part of the map", path.display());
                refusals.0.push(reason);
            }
            continue;
        };
        for file in fs::read_dir(&path).map_err(MapError::at(&path))? {
            let file = file.map_err(MapError::at(&path))?.file_name();
            let flows = (file == FLOW || file == ACCESSES) && MODULES.contains(&module);
            if file != FACTS && file != NOTES && !flows {
                refusals.add(module, format!("{} is not part of the map", file.display()));
            }
        }
    }
    Ok(())
}

pub fn check_against(map: &Path, facts: Vec<Facts>, paired: bool) -> Result<(), MapError> {
    let mut refusals = Refusals::default();
    for mut found in facts {
        let written = read_text(&facts_path(map, found.module))?;
        if !paired {
            keep_counterparts(&mut found, &written);
        }
        let expected = one_entry_per_line(&found.to_value());
        if let Some(line) = first_difference(&written, &expected) {
            let reason = format!("facts.json line {line} differs from the ROM");
            refusals.add(found.module, reason);
        }
    }
    refusals.into_result()
}

pub fn check_reading_against(map: &Path, reading: &Reading) -> Result<(), MapError> {
    let mut refusals = Refusals::default();
    let flows = reading.flows.iter();
    let flows = flows.map(|flow| {
        (
            flow.module,
            FLOW,
            flow_path(map, flow.module),
            flow.to_value(),
        )
    });
    let accesses = reading.accesses.iter().map(|found| {
        let path = accesses_path(map, found.module);
        (found.module, ACCESSES, path, found.to_value())
    });
    for (module, name, path, value) in flows.chain(accesses) {
        let expected = one_entry_per_line(&value);
        if let Some(line) = first_difference(&read_text(&path)?, &expected) {
            refusals.add(module, format!("{name} line {line} differs from the ROM"));
        }
    }
    refusals.into_result()
}

pub fn check_cartridge(map: &Path, rom: &Rom<'_>) -> Result<(), MapError> {
    let mut refusals = Refusals::default();
    let Checked { claims, .. } = check_facts(map)?;
    cartridge::check(&claims, rom, &mut refusals)?;
    refusals.into_result()
}

fn keep_counterparts(found: &mut Facts, written: &str) {
    let Some(known) = parse(written).ok().and_then(|value| Facts::read(&value)) else {
        return;
    };
    for (function, known) in found.functions.iter_mut().zip(known.functions) {
        function.regions = known.regions;
    }
}

fn first_difference(written: &str, expected: &str) -> Option<usize> {
    if written == expected {
        return None;
    }
    let same = written.split('\n').zip(expected.split('\n'));
    Some(1 + same.take_while(|(left, right)| left == right).count())
}
