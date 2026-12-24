use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;

use dqmj1_extract::digest::sha256_hex;
use dqmj1_map::check::{Checked, check_facts};
use dqmj1_map::decode::Mode;
use dqmj1_map::facts::{Facts, Span};
use dqmj1_map::files::{notes_path, read_text};
use dqmj1_map::image::{Module, Processor};
use dqmj1_map::json::{Value, parse};

use crate::LinkError;
use crate::error::Refusals;
use crate::memory::Memory;

const NOT_THE_GAME: &str = "Not the game. ";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Function {
    pub span: Span,
    pub mode: Mode,
    pub is_game: bool,
    pub is_settled: bool,
}

impl Function {
    pub fn start(&self) -> u32 {
        self.span.address
    }

    pub fn end(&self) -> u32 {
        self.span.end()
    }

    pub fn pointer(&self) -> u32 {
        self.start() | u32::from(self.mode == Mode::Thumb)
    }

    pub fn holds(&self, address: u32) -> bool {
        (self.start()..self.end()).contains(&address)
    }
}

pub type Place = (Module, u32);

#[derive(Debug, Default)]
pub struct Chart {
    functions: BTreeMap<Place, Function>,
    data: BTreeMap<Module, Vec<Span>>,
    covered: BTreeMap<Module, Span>,
}

impl Chart {
    pub fn open(map: &Path, memory: &Memory) -> Result<Self, LinkError> {
        let checked = check_facts(map)?;
        let mut refusals = Refusals::default();
        let mut chart = Self::default();
        for facts in checked.charted.values() {
            let module = facts.module;
            if module.processor() != Processor::Arm9 {
                continue;
            }
            if describes(facts, memory) {
                chart.add(facts, &checked, &outsiders(map, module)?);
            } else {
                refusals.add(format!("the map of {module} describes another ROM"));
            }
        }
        for module in memory.modules() {
            if !chart.covered.contains_key(&module) {
                refusals.add(format!("{module} is not in the map"));
            }
        }
        refusals.into_result()?;
        Ok(chart)
    }

    fn add(&mut self, facts: &Facts, checked: &Checked, outsiders: &BTreeSet<u32>) {
        let module = facts.module;
        for function in &facts.functions {
            let span = function.span;
            let is_game = checked.is_game(module, span.address);
            let known = Function {
                span,
                mode: function.mode,
                is_game,
                is_settled: is_game || outsiders.contains(&span.address),
            };
            self.functions.insert((module, span.address), known);
        }
        let mut data = [facts.data.as_slice(), &facts.unattributed].concat();
        data.sort_unstable();
        self.data.insert(module, data);
        let size = facts.image.size.saturating_add(facts.zeroed);
        let address = facts.image.address;
        self.covered.insert(module, Span { address, size });
    }

    pub fn function(&self, place: Place) -> Option<&Function> {
        self.functions.get(&place)
    }

    pub fn functions(&self, module: Module) -> impl DoubleEndedIterator<Item = &Function> {
        let range = (module, 0)..=(module, u32::MAX);
        self.functions.range(range).map(|(_, function)| function)
    }

    pub fn data(&self, module: Module) -> &[Span] {
        self.data.get(&module).map_or(&[], Vec::as_slice)
    }

    pub fn covers(&self, module: Module, address: u32) -> bool {
        let covered = self.covered.get(&module);
        covered.is_some_and(|span| (span.address..span.end()).contains(&address))
    }

    pub fn over(&self, module: Module, address: u32) -> Option<&Function> {
        let before = self.functions.range((module, 0)..=(module, address));
        let (_, function) = before.last()?;
        function.holds(address).then_some(function)
    }

    pub fn starting_at(&self, from: Module, pointer: u32) -> impl Iterator<Item = Place> {
        let (address, mode) = Mode::of_pointer(pointer);
        self.seen_from(from).filter_map(move |module| {
            let function = self.functions.get(&(module, address))?;
            (function.mode == mode).then_some((module, address))
        })
    }

    pub fn holding(&self, from: Module, address: u32) -> impl Iterator<Item = Place> {
        self.seen_from(from).filter_map(move |module| {
            let function = self.over(module, address)?;
            Some((module, function.start()))
        })
    }

    pub fn explains(&self, from: Module, beside: Module, address: u32) -> bool {
        let mut others = self.seen_from(from).filter(|module| *module != beside);
        others.any(|module| {
            let function = self.over(module, address);
            self.covers(module, address)
                && function.is_none_or(|function| function.start() == address)
        })
    }

    fn seen_from(&self, from: Module) -> impl Iterator<Item = Module> {
        let modules = self.covered.keys().copied();
        modules.filter(move |module| from.sees(*module))
    }
}

fn outsiders(map: &Path, module: Module) -> Result<BTreeSet<u32>, LinkError> {
    let path = notes_path(map, module);
    if !fs::exists(&path).map_err(LinkError::at(&path))? {
        return Ok(BTreeSet::new());
    }
    let notes = parse(&read_text(&path)?);
    let notes =
        notes.map_err(|cause| LinkError::refused(format!("{}: {cause}", path.display())))?;
    let entries = notes.get("entries").and_then(Value::as_list);
    let outsiders = entries.unwrap_or_default().iter().filter_map(|note| {
        let origin = |field| note.get("origin")?.get(field)?.as_text();
        let named = matches!(origin("value")?, "sdk" | "library");
        let address = note.get("address")?.as_text()?.strip_prefix("0x")?;
        let address = u32::from_str_radix(address, 16).ok()?;
        (named || origin("evidence")?.starts_with(NOT_THE_GAME)).then_some(address)
    });
    Ok(outsiders.collect())
}

fn describes(facts: &Facts, memory: &Memory) -> bool {
    memory.region(facts.module).is_some_and(|region| {
        region.address == facts.image.address
            && region.size() == facts.image.size
            && region.zeroed == facts.zeroed
            && sha256_hex(&region.bytes) == facts.sha256
    })
}
