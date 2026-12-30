use std::collections::BTreeMap;

use super::functions::{contains, covers, function_over};
use super::notes::Note;
use super::{Charted, GAME, START_CODE};
use crate::facts::{FunctionFacts, Place};
use crate::image::Module;

pub type Key = (Module, u32);

const KIT: &str = "sdk";
const NOT_THE_GAME: &str = "Not the game. ";

#[derive(Debug)]
pub struct Ledger<'a> {
    charted: &'a Charted,
    notes: BTreeMap<Key, &'a Note>,
    readers: BTreeMap<Place, Vec<Key>>,
    bodies: BTreeMap<&'a str, usize>,
}

impl<'a> Ledger<'a> {
    pub fn new(charted: &'a Charted, notes: &'a [Note]) -> Self {
        let mut readers: BTreeMap<Place, Vec<Key>> = BTreeMap::new();
        let mut bodies = BTreeMap::new();
        for facts in charted.values() {
            for function in &facts.functions {
                *bodies.entry(function.signature.as_str()).or_default() += 1;
                for place in function.reads.iter().chain(&function.writes) {
                    let reader = (facts.module, function.span.address);
                    readers.entry(*place).or_default().push(reader);
                }
            }
        }
        let notes = notes.iter().map(|note| ((note.module, note.address), note));
        Self {
            charted,
            notes: notes.collect(),
            readers,
            bodies,
        }
    }

    pub fn function(&self, key: Key) -> Option<&'a FunctionFacts> {
        let found = function_over(self.charted.get(&key.0)?, key.1);
        found.filter(|function| function.span.address == key.1)
    }

    fn rank(&self, key: Key) -> Option<usize> {
        let functions = &self.charted.get(&key.0)?.functions;
        functions
            .binary_search_by_key(&key.1, |function| function.span.address)
            .ok()
    }

    pub fn others_between(&self, first: Key, inside: Key, last: Key) -> Option<Vec<Key>> {
        let ranks = [first, inside, last].map(|key| self.rank(key));
        let [Some(first_rank), Some(rank), Some(last_rank)] = ranks else {
            return None;
        };
        let ordered = first.0 == inside.0 && last.0 == inside.0;
        let functions = &self.charted.get(&inside.0)?.functions;
        let between = functions.get(first_rank + 1..last_rank)?.iter();
        let between = between.map(|function| (inside.0, function.span.address));
        (ordered && first_rank < rank && rank < last_rank)
            .then(|| between.filter(|key| *key != inside).collect())
    }

    pub fn origin(&self, key: Key) -> Option<&'a str> {
        self.notes.get(&key).map(|note| note.origin.as_str())
    }

    pub fn is_game(&self, key: Key) -> bool {
        self.origin(key) == Some(GAME)
    }

    pub fn is_noted_apart_from_the_game(&self, key: Key) -> bool {
        self.origin(key).is_some_and(|origin| origin != GAME)
    }

    pub fn is_kit(&self, key: Key) -> bool {
        self.origin(key) == Some(KIT)
    }

    pub fn is_outsider(&self, key: Key) -> bool {
        self.notes.get(&key).is_some_and(|note| {
            matches!(note.origin.as_str(), "sdk" | "library")
                || (note.origin == "unknown" && note.evidence.starts_with(NOT_THE_GAME))
        })
    }

    pub fn may_call_the_game(&self, key: Key) -> bool {
        self.is_game(key) || (key == START_CODE && self.origin(key) == Some("unknown"))
    }

    pub fn uses(&self, function: Key, data: Key) -> bool {
        let place = Place {
            module: Some(data.0),
            address: data.1,
        };
        self.function(function)
            .is_some_and(|facts| facts.reads.contains(&place) || facts.writes.contains(&place))
    }

    pub fn calls(&self, caller: Key, target: Key) -> bool {
        let place = Place {
            module: Some(target.0),
            address: target.1,
        };
        self.function(caller)
            .is_some_and(|facts| facts.calls.contains(&place))
    }

    fn readers(&self, place: Place) -> impl Iterator<Item = Key> {
        let ambiguous = Place {
            module: None,
            ..place
        };
        let ambiguous = place.module.map(|_| ambiguous);
        let places = [Some(place), ambiguous].into_iter().flatten();
        places
            .filter_map(|place| self.readers.get(&place))
            .flatten()
            .copied()
    }

    pub fn only_the_game_reaches(&self, place: Place) -> bool {
        self.readers(place).all(|reader| self.is_game(reader))
    }

    pub fn the_game_reaches(&self, place: Place) -> bool {
        self.readers(place).any(|reader| self.is_game(reader))
    }

    pub fn data_of(&self, function: Key) -> impl Iterator<Item = Place> {
        let facts = self.function(function).into_iter();
        let places = facts.flat_map(|facts| facts.reads.iter().chain(&facts.writes));
        places.copied().filter(|place| {
            place
                .module
                .is_none_or(|module| self.function((module, place.address)).is_none())
        })
    }

    pub fn is_the_only_body(&self, function: Key) -> bool {
        let facts = self.function(function);
        facts.is_some_and(|facts| self.bodies.get(facts.signature.as_str()) == Some(&1))
    }

    pub fn starts_data(&self, key: Key) -> bool {
        let facts = self.charted.get(&key.0);
        facts.is_some_and(|facts| facts.data.iter().any(|span| span.address == key.1))
    }

    pub fn holds_entry(&self, table: Key, word: Key) -> bool {
        let facts = self.charted.get(&table.0);
        table.0 == word.0
            && word.1.is_multiple_of(4)
            && facts.is_some_and(|facts| {
                let mut spans = facts.data.iter();
                let span = spans.find(|span| contains(**span, table.1));
                span.is_some_and(|span| table.1 <= word.1 && word.1.saturating_add(4) <= span.end())
            })
    }

    pub fn aims_at_one_function(&self, from: Module, target: Key) -> bool {
        let mut others = self.charted.keys().filter(|module| **module != target.0);
        !others.any(|module| from.sees(*module) && self.function((*module, target.1)).is_some())
    }

    pub fn is_in_memory(&self, address: u32) -> bool {
        let mut modules = self.charted.values();
        modules.any(|facts| covers(facts, address))
    }

    pub fn resolve(&self, from: Module, cited: Place) -> Result<Key, String> {
        let address = cited.address;
        let refused = |reason: &str| Err(format!("it cites {address:#010x}: {reason}"));
        let seen = |module| {
            cited
                .module
                .map_or(from.sees(module), |named| named == module)
        };
        let over = self.charted.values();
        let over: Vec<_> = over
            .filter(|facts| seen(facts.module) && covers(facts, address))
            .collect();
        let own = over.iter().find(|facts| facts.module == from);
        let facts = match (own, over.as_slice()) {
            (Some(own), _) | (None, [own]) => own,
            (None, []) => return refused("no module holds it"),
            (None, _) => return refused("several modules hold it, name one"),
        };
        match function_over(facts, address) {
            Some(function) if function.span.address != address => refused("inside a function"),
            _ => Ok((facts.module, address)),
        }
    }
}
