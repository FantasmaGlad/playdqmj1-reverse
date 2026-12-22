use super::{Charted, Refusals};
use crate::facts::{Facts, FunctionFacts, Place, Span};
use crate::image::{Module, Processor};

pub fn check(facts: &Facts, charted: &Charted, refusals: &mut Refusals) {
    let module = facts.module;
    for function in &facts.functions {
        let start = function.span.address;
        let mut refuse = |reason: String| refusals.add(module, format!("{start:#010x}: {reason}"));
        if !start.is_multiple_of(function.mode.alignment()) {
            refuse(format!("not aligned for {}", function.mode.name()));
        }
        for site in &function.indirect_calls {
            let aligned = site.is_multiple_of(function.mode.alignment());
            if !contains(function.span, *site) || !aligned {
                refuse(format!("indirect call at {site:#010x} is outside"));
            }
        }
        if !function.indirect_calls.is_sorted_by(|a, b| a < b) {
            refuse("indirect_calls are not sorted".to_owned());
        }
        for (name, places) in [
            ("calls", &function.calls),
            ("reads", &function.reads),
            ("writes", &function.writes),
        ] {
            if !places.is_sorted_by(|a, b| a < b) {
                refuse(format!("{name} are not sorted"));
            }
            for place in places {
                if let Err(reason) = locate(module, *place, charted, name == "calls") {
                    refuse(format!("{name} {:#010x}: {reason}", place.address));
                }
            }
        }
    }
    check_counterparts(facts, refusals);
}

fn check_counterparts(facts: &Facts, refusals: &mut Refusals) {
    let mut taken: Vec<(&String, u32)> = facts
        .functions
        .iter()
        .flat_map(|function| &function.regions)
        .map(|(region, found)| (region, found.address))
        .collect();
    taken.sort_unstable();
    for [before, after] in taken.array_windows() {
        if before == after {
            let (region, address) = after;
            let reason = format!("{region} {address:#010x} is the counterpart of two functions");
            refusals.add(facts.module, reason);
        }
    }
}

pub fn contains(span: Span, address: u32) -> bool {
    (span.address..span.end()).contains(&address)
}

pub fn function_over(facts: &Facts, address: u32) -> Option<&FunctionFacts> {
    let next = facts
        .functions
        .partition_point(|function| function.span.address <= address);
    let function = facts.functions.get(next.checked_sub(1)?)?;
    contains(function.span, address).then_some(function)
}

fn covers(facts: &Facts, address: u32) -> bool {
    let end = facts.image.end().saturating_add(facts.zeroed);
    (facts.image.address..end).contains(&address)
}

fn starts(facts: &Facts, address: u32) -> bool {
    function_over(facts, address).is_some_and(|function| function.span.address == address)
}

fn locate(
    from: Module,
    place: Place,
    charted: &Charted,
    is_call: bool,
) -> Result<(), &'static str> {
    let address = place.address;
    let Some(module) = place.module else {
        return locate_unknown(from, address, charted, is_call);
    };
    if !from.sees(module) {
        return Err("the module is never loaded beside this one");
    }
    let facts = charted.get(&module).ok_or("the module is not in the map")?;
    if !covers(facts, address) {
        return Err("outside the module");
    }
    match function_over(facts, address) {
        Some(function) if function.span.address == address => Ok(()),
        Some(_) => Err("inside a function"),
        None if is_call => Err("not the start of a function"),
        None => Ok(()),
    }
}

fn locate_unknown(
    from: Module,
    address: u32,
    charted: &Charted,
    is_call: bool,
) -> Result<(), &'static str> {
    let over = charted
        .values()
        .filter(|facts| from.sees(facts.module) && covers(facts, address));
    let (count, called) = over.fold((0, 0), |(count, called), facts| {
        (count + 1, called + usize::from(starts(facts, address)))
    });
    match (from.processor(), count) {
        (_, 1) => Err("a single module holds it, name it"),
        (Processor::Arm9, 0) => Err("no module holds it"),
        _ if is_call && called == 1 => Err("a single module starts a function there, name it"),
        _ => Ok(()),
    }
}
