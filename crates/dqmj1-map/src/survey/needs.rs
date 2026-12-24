use std::collections::{BTreeMap, BTreeSet};

use super::{Function, Territory, gaps};
use crate::decode::{Mode, bit};
use crate::image::Module;
use crate::trace::{ARGUMENTS, Defect, Live, Needs, RESULT, live, live_after, references};

type Key = (Module, u32);

pub fn refine(territories: &mut [Territory<'_>]) {
    let needs = Solver::new(territories).solve();
    for territory in territories {
        let module = territory.image.module;
        for (&entry, function) in &mut territory.functions {
            if let Some(needs) = needs.get(&(module, entry)) {
                function.references = references(&territory.image, &function.body, needs);
            }
        }
    }
}

pub fn pointed_functions(territories: &[Territory<'_>]) -> BTreeSet<Key> {
    let mut found = BTreeSet::new();
    for territory in territories {
        let from = territory.image.module;
        for value in pointers(territory) {
            let (address, _) = Mode::of_pointer(value);
            let holders = territories.iter().filter(|holder| {
                from.sees(holder.image.module) && holder.functions.contains_key(&address)
            });
            found.extend(holders.map(|holder| (holder.image.module, address)));
        }
        let own = territory.functions.iter();
        let own = own.filter(|(_, function)| !function.evidence.is_reached_by_calls_alone());
        found.extend(own.map(|(&entry, _)| (from, entry)));
    }
    found
}

struct Solver<'a> {
    territories: &'a [Territory<'a>],
    callers: BTreeMap<Key, BTreeSet<(u32, Key)>>,
    live: BTreeMap<Key, Live>,
    needs: BTreeMap<Key, Needs>,
    pending: BTreeSet<Key>,
}

impl<'a> Solver<'a> {
    fn new(territories: &'a [Territory<'a>]) -> Self {
        let mut solver = Self {
            territories,
            callers: BTreeMap::new(),
            live: BTreeMap::new(),
            needs: BTreeMap::new(),
            pending: BTreeSet::new(),
        };
        for territory in territories {
            let module = territory.image.module;
            for (&entry, function) in &territory.functions {
                let key = (module, entry);
                solver.needs.insert(key, Needs::default());
                for (_, target) in transfers(function) {
                    for callee in solver.holders(module, target) {
                        solver
                            .callers
                            .entry(callee)
                            .or_default()
                            .insert((target, key));
                    }
                }
            }
        }
        solver.demand_results(&pointed_functions(territories));
        solver
    }

    fn seen_by(&self, from: Module) -> impl Iterator<Item = &'a Territory<'a>> {
        let territories = self.territories.iter();
        territories.filter(move |territory| from.sees(territory.image.module))
    }

    fn function(&self, (module, entry): Key) -> Option<&'a Function> {
        let mut territories = self.territories.iter();
        let territory = territories.find(|territory| territory.image.module == module)?;
        territory.functions.get(&entry)
    }

    fn holders(&self, from: Module, address: u32) -> Vec<Key> {
        let holders = self.seen_by(from).filter_map(|territory| {
            let body = &territory.function_over(address)?.body;
            body.runs(address)
                .then_some((territory.image.module, body.entry))
        });
        holders.collect()
    }

    fn solve(mut self) -> BTreeMap<Key, Needs> {
        self.pending = self.needs.keys().copied().collect();
        while let Some(key) = self.pending.pop_last() {
            if let Some(function) = self.function(key) {
                self.find_arguments(key, function);
            }
        }
        self.pending = self.needs.keys().copied().collect();
        while let Some(key) = self.pending.pop_first() {
            if let Some(function) = self.function(key) {
                self.find_results(key, function);
            }
        }
        self.needs
    }

    fn find_arguments(&mut self, key: Key, function: &Function) {
        let mut needs = Needs::default();
        for (site, target) in transfers(function) {
            let wanted = self.wanted(key.0, target);
            match site {
                Some(site) => {
                    needs.transfers.insert(site, wanted);
                }
                None => needs.after |= wanted,
            }
        }
        let live = live(&function.body, &needs);
        let known = self.live.insert(key, live).unwrap_or_default();
        let results = self.needs.insert(key, needs).map(|needs| needs.result);
        if let Some(needs) = self.needs.get_mut(&key) {
            needs.result = results.unwrap_or_default();
        }
        let live = self.live.get(&key);
        for (target, caller) in self.callers.get(&key).into_iter().flatten() {
            let now = live.and_then(|live| live.get(target)).copied();
            let before = known.get(target).copied();
            if (now.unwrap_or(0) ^ before.unwrap_or(0)) & ARGUMENTS != 0 {
                self.pending.insert(*caller);
            }
        }
    }

    fn find_results(&mut self, key: Key, function: &Function) {
        let Some(needs) = self.needs.get(&key).cloned() else {
            return;
        };
        let body = &function.body;
        let live = live(body, &needs);
        for (site, target) in transfers(function) {
            let step = site.and_then(|site| Some((site, body.steps.get(&site)?)));
            let used = match step {
                Some((site, step)) if step.instruction.is_call() => {
                    live_after(site, step, &needs, body, &live) & bit(RESULT) != 0
                }
                _ => needs.result,
            };
            let holders = self.holders(key.0, target);
            if used || holders.len() > 1 {
                self.demand_results(&holders);
            }
        }
    }

    fn demand_results<'k>(&mut self, functions: impl IntoIterator<Item = &'k Key>) {
        for key in functions {
            if let Some(needs) = self.needs.get_mut(key)
                && !needs.result
            {
                needs.result = true;
                self.pending.insert(*key);
            }
        }
    }

    fn wanted(&self, from: Module, target: u32) -> u16 {
        let covering = self.seen_by(from);
        let covering = covering.filter(|territory| territory.image.covers(target));
        match self.holders(from, target).as_slice() {
            [key] if covering.count() == 1 => {
                let live = self.live.get(key).and_then(|live| live.get(&target));
                live.copied().unwrap_or(0)
            }
            _ => ARGUMENTS,
        }
    }
}

fn transfers(function: &Function) -> impl Iterator<Item = (Option<u32>, u32)> {
    let found = &function.references;
    let sites = found.calls.iter().chain(&found.jumps);
    let sites = sites.map(|(reference, _)| (Some(reference.site), reference.address));
    let falls = function.body.defects.iter();
    let falls = falls.filter_map(|defect| match defect {
        Defect::FallsThrough(next) => Some((None, *next)),
        _ => None,
    });
    sites.chain(falls)
}

fn pointers(territory: &Territory<'_>) -> BTreeSet<u32> {
    let functions = territory.functions.values();
    let mut found: BTreeSet<u32> = functions
        .flat_map(|function| &function.references.pointers)
        .map(|reference| reference.address)
        .collect();
    for gap in gaps(territory) {
        let words = territory.image.words(gap.start, gap.end);
        found.extend(words.map(|(_, word)| word));
    }
    found
}
