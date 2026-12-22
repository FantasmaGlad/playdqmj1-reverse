mod functions;
mod notes;
mod spans;

use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use crate::MapError;
use crate::facts::Facts;
use crate::files::{FACTS, NOTES, facts_path, notes_path, read_text};
use crate::image::Module;
use crate::json::{Schema, Value, one_entry_per_line, parse};

const FACTS_SCHEMA: &str = include_str!("../../../../schema/facts.schema.json");
const BESIDE_MODULES: [&str; 2] = ["README.md", ".gitattributes"];
const NOTES_SCHEMA: &str = include_str!("../../../../schema/notes.schema.json");

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Counts {
    pub functions: usize,
    pub notes: usize,
}

#[derive(Debug, Clone, Default)]
pub struct Refusals(Vec<String>);

impl Refusals {
    pub fn add(&mut self, module: Module, reason: impl AsRef<str>) {
        self.0.push(format!("{module}: {}", reason.as_ref()));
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

pub fn check(map: &Path) -> Result<Counts, MapError> {
    let mut refusals = Refusals::default();
    require_known_files(map, &mut refusals)?;
    let mut charted = Charted::new();
    let schema = schema(FACTS_SCHEMA)?;
    for module in Module::in_contract() {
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
    let mut refusals = Refusals::default();
    for facts in charted.values() {
        spans::check(facts, &mut refusals);
        functions::check(facts, &charted, &mut refusals);
    }
    let notes = check_notes(map, &charted, &mut refusals)?;
    refusals.into_result()?;
    let functions = charted.values().map(|facts| facts.functions.len()).sum();
    Ok(Counts { functions, notes })
}

fn check_notes(map: &Path, charted: &Charted, refusals: &mut Refusals) -> Result<usize, MapError> {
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
    Ok(book.len())
}

fn schema(text: &str) -> Result<Schema, MapError> {
    let refused = |reason: String| MapError::Refused(vec![format!("schema: {reason}")]);
    let value = parse(text).map_err(|cause| refused(cause.to_string()))?;
    Schema::new(value).map_err(refused)
}

fn document(
    module: Module,
    name: &str,
    text: &str,
    schema: &Schema,
    refusals: &mut Refusals,
) -> Option<Value> {
    let value = match parse(text) {
        Ok(value) => value,
        Err(cause) => {
            refusals.add(module, format!("{name}: {cause}"));
            return None;
        }
    };
    let broken = schema.refusals(&value);
    for reason in &broken {
        refusals.add(module, format!("{name}{reason}"));
    }
    if one_entry_per_line(&value) != text {
        refusals.add(module, format!("{name} is not written one entry per line"));
    }
    broken.is_empty().then_some(value)
}

fn require_known_files(map: &Path, refusals: &mut Refusals) -> Result<(), MapError> {
    for entry in fs::read_dir(map).map_err(MapError::at(map))? {
        let path = entry.map_err(MapError::at(map))?.path();
        let name = path.file_name().and_then(|name| name.to_str());
        let module = name.and_then(Module::named);
        let Some(module) = module.filter(|module| module.is_in_contract()) else {
            if !name.is_some_and(|name| BESIDE_MODULES.contains(&name)) {
                let reason = format!("{}: not part of the map", path.display());
                refusals.0.push(reason);
            }
            continue;
        };
        for file in fs::read_dir(&path).map_err(MapError::at(&path))? {
            let file = file.map_err(MapError::at(&path))?.file_name();
            if file != FACTS && file != NOTES {
                refusals.add(module, format!("{} is not part of the map", file.display()));
            }
        }
    }
    Ok(())
}

pub fn check_against(map: &Path, facts: Vec<Facts>) -> Result<(), MapError> {
    let mut refusals = Refusals::default();
    let in_contract = |facts: &Facts| facts.module.is_in_contract();
    for found in facts.into_iter().filter(in_contract) {
        let written = read_text(&facts_path(map, found.module))?;
        let expected = one_entry_per_line(&found.to_value());
        let mut lines = written.lines().zip(expected.lines()).enumerate();
        if let Some((index, _)) = lines.find(|(_, (left, right))| left != right) {
            let reason = format!("facts.json line {} differs from the ROM", index + 1);
            refusals.add(found.module, reason);
        } else if written != expected {
            refusals.add(found.module, "facts.json has not the length the ROM gives");
        }
    }
    refusals.into_result()
}
