use std::collections::BTreeMap;

use super::functions::{contains, covers, function_over};
use super::ledger::Key;
use super::{Charted, Refusals};
use crate::facts::{Facts, FunctionFacts, Place};
use crate::flow::{Answer, Base, FunctionFlow, ModuleAccesses, ModuleFlow, Reach};

type Flows<'a> = BTreeMap<Key, &'a FunctionFlow>;

pub struct Known<'a> {
    pub charted: &'a Charted,
    pub flows: Flows<'a>,
}

pub fn index(flows: &[ModuleFlow]) -> Flows<'_> {
    let functions = flows.iter().flat_map(|flow| {
        let functions = flow.functions.iter();
        functions.map(move |function| ((flow.module, function.address), function))
    });
    functions.collect()
}

pub fn check(facts: &Facts, found: &ModuleAccesses, known: &Known<'_>, refusals: &mut Refusals) {
    let module = facts.module;
    let expected = facts.functions.iter().map(|function| function.span.address);
    if !expected.eq(found.functions.iter().map(|function| function.address)) {
        refusals.add(
            module,
            "accesses.json does not hold the functions of facts.json",
        );
        return;
    }
    for (function, found) in facts.functions.iter().zip(&found.functions) {
        let mut refuse = |site: u32, reason: &str| {
            refusals.add(module, format!("access at {site:#010x}: {reason}"));
        };
        if !found.accesses.is_sorted_by(|before, after| before < after) {
            refuse(found.address, "accesses are not sorted");
        }
        for reach in &found.accesses {
            let aligned = reach.site.is_multiple_of(function.mode.alignment());
            if !contains(function.span, reach.site) || !aligned {
                refuse(reach.site, "outside its function");
            }
            check_shape(reach, &mut refuse);
            check_base(function, (module, found.address), reach, known, &mut refuse);
        }
    }
}

fn check_shape(reach: &Reach, refuse: &mut impl FnMut(u32, &str)) {
    let whole = reach.width.is_multiple_of(4);
    if !matches!(reach.width, 1 | 2) && (!whole || reach.width == 0) {
        refuse(reach.site, "no instruction has this width");
    }
    if reach.signed.is_some() == (reach.writes || whole) {
        refuse(reach.site, "only a load of a part of a word has a sign");
    }
    if !reach.steps.is_sorted_by(|before, after| before < after) || reach.steps.contains(&0) {
        refuse(reach.site, "steps are not sorted");
    }
}

fn check_base(
    function: &FunctionFacts,
    owner: Key,
    reach: &Reach,
    known: &Known<'_>,
    refuse: &mut impl FnMut(u32, &str),
) {
    match reach.base {
        Base::Argument(word) => {
            let known = known.flows.get(&owner).is_some_and(|flow| {
                let mut doubted = flow.uncertain.iter();
                flow.arguments.contains(&word)
                    || flow.unusual.contains(&word)
                    || doubted.any(|(doubted, _)| *doubted == word)
            });
            if !known {
                refuse(reach.site, "its base is no argument of flow.json");
            }
        }
        Base::Result(Some(callee)) => {
            if !function.calls.contains(&callee) {
                refuse(
                    reach.site,
                    "its base comes from a function that is not called",
                );
            }
            let flow = callee.module.map(|module| (module, callee.address));
            let flow = flow.and_then(|key| known.flows.get(&key));
            if flow.is_some_and(|flow| flow.result_read == Answer::No) {
                refuse(
                    reach.site,
                    "its base is a result that flow.json says unread",
                );
            }
        }
        Base::Fixed(place) if holds_data(known.charted, place, reach) => {
            let named = if reach.writes {
                &function.writes
            } else {
                &function.reads
            };
            if !names(named, place, reach) {
                refuse(reach.site, "facts.json does not name its address");
            }
        }
        _ => {}
    }
}

fn holds_data(charted: &Charted, place: Place, reach: &Reach) -> bool {
    let exact = place.address.wrapping_add_signed(reach.offset);
    let facts = place.module.and_then(|module| charted.get(&module));
    facts.is_some_and(|facts| {
        let is_data = |address| covers(facts, address) && function_over(facts, address).is_none();
        is_data(place.address) && is_data(exact)
    })
}

fn names(known: &[Place], place: Place, reach: &Reach) -> bool {
    let exact = place.address.wrapping_add_signed(reach.offset);
    let mut known = known.iter();
    known.any(|known| known.address == place.address || known.address == exact)
}
