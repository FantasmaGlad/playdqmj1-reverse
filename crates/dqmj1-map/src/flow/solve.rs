use std::collections::{BTreeMap, BTreeSet};

use super::form::{Form, LAST_ARGUMENT, Outcome, Root, Word};
use super::kind::Kind;
use super::local::{Demand, Local, Passage};
use super::machine::run;
use super::value::Value;
use crate::image::Module;
use crate::survey::{Function, Survey, Territory, pointed_functions};

pub type Key = (Module, u32);
type Words = BTreeMap<Word, Demand>;

const REGISTERS: [Word; 4] = [
    Word::Register(0),
    Word::Register(1),
    Word::Register(2),
    Word::Register(3),
];

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Left {
    pub kinds: BTreeSet<Kind>,
    pub words: BTreeSet<Word>,
}

#[derive(Debug)]
pub struct Node {
    pub local: Local,
    pub targets: Vec<Vec<Key>>,
    calls: BTreeMap<u32, usize>,
    pub results: [Demand; 2],
    pub left: [Left; 2],
}

pub type Nodes = BTreeMap<Key, Node>;

pub fn solve(survey: &Survey<'_>, modules: &[Module]) -> Nodes {
    let mut nodes = trace_all(survey, modules);
    let pointed = pointed_functions(&survey.territories);
    while spread_words(&mut nodes) | spread_results(&mut nodes, &pointed) {}
    while spread_left(&mut nodes) {}
    nodes
}

fn trace_all(survey: &Survey<'_>, modules: &[Module]) -> Nodes {
    let mut nodes = Nodes::new();
    let territories = survey.territories.iter();
    let known = territories.filter(|territory| modules.contains(&territory.image.module));
    let mut pending: Vec<Key> = known
        .flat_map(|territory| {
            let module = territory.image.module;
            territory
                .functions
                .keys()
                .map(move |entry| (module, *entry))
        })
        .collect();
    while let Some(key) = pending.pop() {
        let Some((territory, function)) = function_at(survey, key) else {
            continue;
        };
        if nodes.contains_key(&key) {
            continue;
        }
        let local = run(&territory.image, &function.body, key.1);
        let passages = local.passages.iter();
        let targets: Vec<Vec<Key>> = passages
            .map(|passage| targets(survey, key.0, function, passage))
            .collect();
        pending.extend(targets.iter().flatten());
        let calls = local.passages.iter().enumerate();
        let calls = calls.filter(|(_, passage)| !passage.ends);
        let node = Node {
            calls: calls
                .map(|(index, passage)| (passage.site, index))
                .collect(),
            local,
            targets,
            results: [Demand::default(); 2],
            left: Default::default(),
        };
        nodes.insert(key, node);
    }
    nodes
}

fn function_at<'a>(
    survey: &'a Survey<'a>,
    (module, address): Key,
) -> Option<(&'a Territory<'a>, &'a Function)> {
    let mut territories = survey.territories.iter();
    let territory = territories.find(|territory| territory.image.module == module)?;
    let function = territory.function_over(address)?;
    function.body.runs(address).then_some((territory, function))
}

fn targets(survey: &Survey<'_>, from: Module, function: &Function, passage: &Passage) -> Vec<Key> {
    let found = &function.references;
    let mut known = found.calls.iter().chain(&found.jumps);
    let known = known
        .find_map(|(reference, _)| (reference.site == passage.site).then_some(reference.address));
    let Some(address) = passage.falls.or(known) else {
        return Vec::new();
    };
    let over = survey
        .territories
        .iter()
        .filter(|territory| from.sees(territory.image.module) && territory.image.covers(address));
    let mut keys: Vec<Key> = over
        .map(|territory| (territory.image.module, address))
        .collect();
    let starts = |key: &Key| {
        let mut territories = survey.territories.iter();
        territories.any(|known| known.image.module == key.0 && known.functions.contains_key(&key.1))
    };
    if keys.iter().any(starts) {
        keys.retain(starts);
    }
    keys
}

fn wanted(nodes: &Nodes, passage: &Passage, targets: &[Key]) -> Words {
    let callees: Option<Vec<&Node>> = targets.iter().map(|key| nodes.get(key)).collect();
    let callees = callees.unwrap_or_default();
    match callees.as_slice() {
        [] => {
            let above = passage.ends.then_some(0);
            let stack = passage.stack.keys().copied().chain(above);
            let words = REGISTERS.into_iter().chain(stack.map(Word::Stack));
            words.map(|word| (word, Demand::INDIRECT)).collect()
        }
        [only] => only.local.words.clone(),
        several => {
            let mut words = Words::new();
            for (word, demand) in several.iter().flat_map(|node| &node.local.words) {
                let known = words.entry(*word).or_insert(*demand);
                *known = known.and(*demand);
            }
            for (word, demand) in &mut words {
                let known = |node: &&Node| {
                    let demand = node.local.words.get(word);
                    demand.is_some_and(|demand| demand.is_read())
                };
                if !several.iter().all(known) {
                    *demand = Demand::OVERLAY;
                }
            }
            words
        }
    }
}

impl Passage {
    pub fn received(&self, word: Word) -> Value {
        match word {
            Word::Register(register) => {
                let known = self.registers.get(&register);
                known.cloned().unwrap_or_default()
            }
            Word::Stack(index) => self
                .stack
                .get(&index)
                .cloned()
                .or_else(|| self.above(index))
                .unwrap_or_else(Value::unknown),
        }
    }

    fn above(&self, index: u32) -> Option<Value> {
        let offset = self.stack_at?.checked_add_unsigned(index.checked_mul(4)?)?;
        let word = Word::Stack(u32::try_from(offset).ok()? / 4);
        Some(Value::of(Form::at(Root::Argument { word, sure: true }, 0)))
    }
}

fn spread_words(nodes: &mut Nodes) -> bool {
    let mut changed = false;
    let keys: Vec<Key> = nodes.keys().rev().copied().collect();
    for key in keys {
        let Some(node) = nodes.get(&key) else {
            continue;
        };
        let mut found = Vec::new();
        for (passage, targets) in node.local.passages.iter().zip(&node.targets) {
            let words = wanted(nodes, passage, targets).into_iter();
            let falls = passage.falls.is_some();
            for (word, demand) in words.filter(|(word, _)| falls || !word.is_unusual()) {
                if matches!(word, Word::Stack(_)) {
                    found.extend(passage.lost.iter().map(|root| (*root, Demand::STACK)));
                }
                let received = passage.received(word);
                let roots = received.received().filter(|root| {
                    let high = matches!(root, Root::Outcome { of, .. } if of.high);
                    demand.is_read() || !high
                });
                found.extend(roots.map(|root| (root, demand)));
                let behind = passage.behind.get(&word).into_iter().flatten();
                found.extend(behind.map(|root| (*root, Demand::STACK)));
            }
        }
        if let Some(node) = nodes.get_mut(&key) {
            for (root, demand) in found {
                changed |= node.local.need(root, demand);
            }
        }
    }
    changed
}

fn add(known: &mut [Demand; 2], found: [Demand; 2]) -> bool {
    let before = *known;
    for (known, found) in known.iter_mut().zip(found) {
        *known = known.and(found);
    }
    *known != before
}

fn demands(node: &Node, passage: &Passage, targets: usize) -> [Demand; 2] {
    let demands = [false, true].map(|high| {
        let of = Outcome {
            site: passage.site,
            high,
        };
        node.local.outcomes.get(&of).copied().unwrap_or_default()
    });
    let demands = if passage.ends { node.results } else { demands };
    demands.map(|demand| {
        if targets > 1 && !demand.is_none() {
            Demand::OVERLAY
        } else {
            demand
        }
    })
}

fn spread_results(nodes: &mut Nodes, pointed: &BTreeSet<Key>) -> bool {
    let mut changed = false;
    let mut elsewhere = [Demand::default(); 2];
    let keys: Vec<Key> = nodes.keys().copied().collect();
    for key in keys {
        let mut wanted = Vec::new();
        if let Some(node) = nodes.get_mut(&key) {
            let results = node.results;
            for (low, high) in node.local.returned.clone() {
                for (value, demand) in [low, high].iter().zip(results) {
                    changed |= node.local.need_all(value.received(), demand);
                }
            }
            for (passage, targets) in node.local.passages.iter().zip(&node.targets) {
                let demands = demands(node, passage, targets.len());
                wanted.extend(targets.iter().map(|target| (*target, demands)));
                if targets.is_empty() {
                    add(&mut elsewhere, demands);
                }
            }
        }
        for (target, demands) in wanted {
            if let Some(callee) = nodes.get_mut(&target) {
                changed |= add(&mut callee.results, demands);
            }
        }
    }
    let [low, high] = elsewhere;
    let unseen = [!low.is_none(), high.is_read()].map(|read| {
        if read {
            Demand::INDIRECT
        } else {
            Demand::default()
        }
    });
    for key in pointed {
        if let Some(callee) = nodes.get_mut(key) {
            changed |= add(&mut callee.results, unseen);
        }
    }
    changed
}

fn spread_left(nodes: &mut Nodes) -> bool {
    let mut changed = false;
    let keys: Vec<Key> = nodes.keys().copied().collect();
    for key in keys {
        let Some(node) = nodes.get(&key) else {
            continue;
        };
        let mut found = [Left::default(), Left::default()];
        let reader = Reader { nodes, node };
        for (high, left) in found.iter_mut().enumerate() {
            let returned = node.local.returned.iter();
            let returned = returned.map(|(low, other)| if high == 0 { low } else { other });
            let mut asked: Vec<Ask> = returned.cloned().map(Ask::Value).collect();
            let passages = node.local.passages.iter().enumerate();
            let ends = passages.filter(|(_, passage)| passage.ends);
            asked.extend(ends.map(|(index, _)| Ask::Outcome(index, high == 1)));
            *left = reader.answer(asked);
        }
        if node.left != found {
            changed = true;
            if let Some(node) = nodes.get_mut(&key) {
                node.left = found;
            }
        }
    }
    changed
}

enum Ask {
    Value(Value),
    Outcome(usize, bool),
}

struct Reader<'a> {
    nodes: &'a Nodes,
    node: &'a Node,
}

impl Reader<'_> {
    fn answer(&self, mut asked: Vec<Ask>) -> Left {
        let mut left = Left::default();
        let mut seen = BTreeSet::new();
        while let Some(ask) = asked.pop() {
            match ask {
                Ask::Value(value) => self.read(&value, &mut left, &mut asked),
                Ask::Outcome(index, high) => {
                    if seen.insert((index, high)) {
                        self.follow(index, high, &mut left, &mut asked);
                    }
                }
            }
        }
        left
    }

    fn read(&self, value: &Value, left: &mut Left, asked: &mut Vec<Ask>) {
        for form in value.forms() {
            let kind = match form.received() {
                Some(Root::Argument { word, .. }) if word <= Word::Register(LAST_ARGUMENT) => {
                    left.words.insert(word);
                    continue;
                }
                Some(Root::Outcome { of, .. }) => match self.node.calls.get(&of.site) {
                    Some(&index) => {
                        asked.push(Ask::Outcome(index, of.high));
                        continue;
                    }
                    None => Kind::Word,
                },
                _ if form.root == Root::Number => form.kind,
                _ => Kind::Word,
            };
            left.kinds.insert(kind);
        }
    }

    fn follow(&self, index: usize, high: bool, left: &mut Left, asked: &mut Vec<Ask>) {
        let targets = self.node.targets.get(index).map_or(&[][..], Vec::as_slice);
        let callees = targets.iter().map(|target| self.nodes.get(target));
        let callees: Option<Vec<&Node>> = callees.collect();
        let callees = callees.filter(|callees| !callees.is_empty());
        let (Some(callees), Some(passage)) = (callees, self.node.local.passages.get(index)) else {
            left.kinds.insert(Kind::Word);
            return;
        };
        let mut words = BTreeSet::new();
        for callee in callees {
            let [low, other] = &callee.left;
            let known = if high { other } else { low };
            left.kinds.extend(&known.kinds);
            words.extend(known.words.iter().copied());
        }
        let received = words.into_iter().map(|word| passage.received(word));
        asked.extend(received.map(Ask::Value));
    }
}
