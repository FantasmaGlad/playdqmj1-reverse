use std::collections::{BTreeMap, BTreeSet};

use super::{Atlas, Counterpart, Facts, FunctionFacts};
use crate::image::Module;
use crate::survey::Survey;

pub const JAPAN: &str = "jpn";

pub type CallOrder = BTreeMap<(Module, u32), Vec<(Module, u32)>>;

type Pairs = BTreeMap<(Module, u32), Counterpart>;
type BySignature<'a> = BTreeMap<&'a str, Vec<&'a FunctionFacts>>;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RegionFacts {
    pub facts: Vec<Facts>,
    pub calls: CallOrder,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PairCounts {
    pub module: Module,
    pub single: usize,
    pub several: usize,
    pub contradicted: usize,
    pub absent: usize,
}

pub fn call_order(survey: &Survey<'_>) -> CallOrder {
    let atlas = Atlas {
        territories: &survey.territories,
    };
    let mut order = CallOrder::new();
    for territory in &survey.territories {
        let from = territory.image.module;
        for (&address, function) in &territory.functions {
            let calls = function.references.calls.iter();
            let places = calls.filter_map(|(reference, mode)| {
                let place = atlas.call(from, reference.address, *mode)?;
                Some((place.module?, place.address))
            });
            order.insert((from, address), places.collect());
        }
    }
    order
}

pub fn pair(ours: &mut RegionFacts, theirs: &RegionFacts) -> Vec<PairCounts> {
    let mut counts = Vec::new();
    let mut pairs = Pairs::new();
    for facts in &ours.facts {
        let other = theirs
            .facts
            .iter()
            .find(|other| other.module == facts.module);
        counts.push(pair_module(facts, other, &mut pairs));
    }
    let refused = contradicted(&pairs, &ours.calls, &theirs.calls);
    for (facts, counts) in ours.facts.iter_mut().zip(&mut counts) {
        for function in &mut facts.functions {
            let key = (facts.module, function.span.address);
            let Some(found) = pairs.remove(&key) else {
                continue;
            };
            if refused.contains(&key) {
                counts.single -= 1;
                counts.contradicted += 1;
            } else {
                function.regions.insert(JAPAN.to_owned(), found);
            }
        }
    }
    counts
}

fn pair_module(facts: &Facts, other: Option<&Facts>, pairs: &mut Pairs) -> PairCounts {
    let mine = by_signature(Some(facts));
    let theirs = by_signature(other);
    let mut counts = PairCounts {
        module: facts.module,
        single: 0,
        several: 0,
        contradicted: 0,
        absent: 0,
    };
    for (signature, same) in mine {
        match (same.as_slice(), theirs.get(signature).map(Vec::as_slice)) {
            (_, None) => counts.absent += same.len(),
            ([function], Some([only])) => {
                counts.single += 1;
                let key = (facts.module, function.span.address);
                pairs.insert(key, counterpart(only));
            }
            _ => counts.several += same.len(),
        }
    }
    counts
}

fn contradicted(pairs: &Pairs, ours: &CallOrder, theirs: &CallOrder) -> BTreeSet<(Module, u32)> {
    let mut refused = BTreeSet::new();
    for (caller, found) in pairs {
        let (Some(calls), Some(others)) =
            (ours.get(caller), theirs.get(&(caller.0, found.address)))
        else {
            continue;
        };
        for (callee, other) in calls.iter().zip(others) {
            let expected = pairs.get(callee).map(|found| (callee.0, found.address));
            if calls.len() == others.len() && expected.is_some_and(|expected| expected != *other) {
                refused.extend([*caller, *callee]);
            }
        }
    }
    refused
}

fn by_signature(facts: Option<&Facts>) -> BySignature<'_> {
    let mut found = BySignature::new();
    for function in facts.into_iter().flat_map(|facts| &facts.functions) {
        let signature = function.signature.as_str();
        found.entry(signature).or_default().push(function);
    }
    found
}

fn counterpart(function: &FunctionFacts) -> Counterpart {
    Counterpart {
        address: function.span.address,
        size: function.span.size,
        signature: function.signature.clone(),
    }
}
