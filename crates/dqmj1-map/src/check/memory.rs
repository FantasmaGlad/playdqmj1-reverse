use super::{Charted, Refusals};
use crate::facts::Facts;

pub fn check(charted: &Charted, refusals: &mut Refusals) {
    for facts in charted.values() {
        if end(facts) > u64::from(u32::MAX) {
            refusals.add(facts.module, "the module ends beyond the address space");
        }
        for other in charted
            .range(facts.module..)
            .skip(1)
            .map(|(_, other)| other)
        {
            let apart = end(facts) <= start(other) || end(other) <= start(facts);
            if facts.module.sees(other.module) && !apart {
                let reason = format!("overlaps {} in memory", other.module);
                refusals.add(facts.module, reason);
            }
        }
    }
}

fn start(facts: &Facts) -> u64 {
    facts.image.address.into()
}

fn end(facts: &Facts) -> u64 {
    start(facts) + u64::from(facts.image.size) + u64::from(facts.zeroed)
}
