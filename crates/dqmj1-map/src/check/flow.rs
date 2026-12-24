use std::collections::BTreeSet;

use super::functions::contains;
use super::ledger::Key;
use super::{Charted, Refusals};
use crate::facts::{Facts, FunctionFacts, Span};
use crate::flow::{Answer, FunctionFlow, ModuleFlow, Nature, Word};

pub struct Known<'a> {
    pub game: &'a BTreeSet<Key>,
    pub called: &'a BTreeSet<Key>,
}

pub fn called(charted: &Charted) -> BTreeSet<Key> {
    let mut found = BTreeSet::new();
    for facts in charted.values() {
        for call in facts.functions.iter().flat_map(|function| &function.calls) {
            let seen = charted.keys().filter(|module| match call.module {
                Some(known) => known == **module,
                None => facts.module.sees(**module),
            });
            found.extend(seen.map(|module| (*module, call.address)));
        }
    }
    found
}

pub fn check(facts: &Facts, flow: &ModuleFlow, known: &Known<'_>, refusals: &mut Refusals) {
    let module = facts.module;
    let expected = facts.functions.iter().map(|function| function.span.address);
    if !expected.eq(flow.functions.iter().map(|function| function.address)) {
        refusals.add(
            module,
            "flow.json does not hold the functions of facts.json",
        );
        return;
    }
    for (function, flow) in facts.functions.iter().zip(&flow.functions) {
        let key = (module, flow.address);
        let mut refuse = |reason: &str| {
            refusals.add(module, format!("flow of {:#010x}: {reason}", flow.address));
        };
        check_arguments(flow, &mut refuse);
        check_results(flow, known.called.contains(&key), &mut refuse);
        check_jumps(function, flow, &mut refuse);
        check_unreached(function, flow, known.game.contains(&key), &mut refuse);
    }
}

fn check_arguments(flow: &FunctionFlow, refuse: &mut impl FnMut(&str)) {
    let doubted = flow.uncertain.iter().map(|(word, _)| word);
    if !doubted.clone().is_sorted_by(|a, b| a < b) {
        refuse("uncertain_arguments are not sorted");
    }
    if doubted.clone().any(|word| flow.arguments.contains(word)) {
        refuse("an argument is both read and uncertain");
    }
    let copied = flow.result.words.iter();
    let copied = copied.filter(|word| **word != Word::Register(0));
    for word in copied {
        if !flow.arguments.contains(word) && !doubted.clone().any(|known| known == word) {
            refuse("the result copies a register that is no argument");
        }
    }
}

fn check_results(flow: &FunctionFlow, called: bool, refuse: &mut impl FnMut(&str)) {
    let answers = [flow.result_read, flow.result_high_read];
    if !called && answers.contains(&Answer::Yes) {
        refuse("a caller reads its result, but nothing calls it");
    }
    let empty = flow.result_high.kinds.is_empty() && flow.result_high.words.is_empty();
    if flow.result_high_read == Answer::No && !empty {
        refuse("result_high is given although no caller reads it");
    }
}

fn check_jumps(function: &FunctionFacts, flow: &FunctionFlow, refuse: &mut impl FnMut(&str)) {
    let entry = function.mode.alignment();
    if !flow
        .jumps
        .is_sorted_by(|before, after| before.address < after.address)
    {
        refuse("jumps are not sorted");
    }
    for table in &flow.jumps {
        let size = table.cases.saturating_mul(entry);
        let last = table.first.saturating_add(size).saturating_sub(1);
        let inside = contains(function.span, table.address) && contains(function.span, last);
        if !inside || table.address.checked_add(2 * entry) != Some(table.first) {
            refuse("a jump table is outside or away from its jump");
        }
    }
}

fn check_unreached(
    function: &FunctionFacts,
    flow: &FunctionFlow,
    game: bool,
    refuse: &mut impl FnMut(&str),
) {
    let mut end = function.span.address;
    for island in &flow.unreached {
        let span = Span {
            address: island.address,
            size: island.size,
        };
        let inside = island.address >= end && span.end() <= function.span.end();
        if !inside || island.size == 0 {
            refuse("unreached bytes overlap or lie outside");
        }
        end = span.end();
        if game && island.nature == Nature::Unknown {
            refuse("unreached bytes of the game have no name");
        }
    }
}
