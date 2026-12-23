use super::{Charted, Refusals};
use crate::facts::{Facts, FunctionFacts, Place, Span};
use crate::image::Module;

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

pub fn covers(facts: &Facts, address: u32) -> bool {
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
    match (count, called) {
        (0, _) => Err("no module holds it"),
        (1, _) => Err("a single module holds it, name it"),
        (_, 0) if is_call => Err("no module starts a function there"),
        (_, 1) if is_call => Err("a single module starts a function there, name it"),
        _ => Ok(()),
    }
}
