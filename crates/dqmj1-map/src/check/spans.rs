use super::Refusals;
use crate::facts::{Facts, Span};

pub fn check(facts: &Facts, refusals: &mut Refusals) {
    let functions = facts.functions.iter().map(|function| function.span);
    let functions: Vec<Span> = functions.collect();
    let lists = [
        ("functions", &functions),
        ("data", &facts.data),
        ("unattributed", &facts.unattributed),
    ];
    let mut all = Vec::new();
    for (name, spans) in lists {
        for [before, after] in spans.array_windows() {
            if before.address >= after.address {
                let address = after.address;
                let reason = format!("{name}: {address:#010x} is not sorted");
                refusals.add(facts.module, reason);
            }
        }
        all.extend_from_slice(spans);
    }
    all.sort_unstable();
    require_cover(facts, &all, refusals);
}

fn require_cover(facts: &Facts, spans: &[Span], refusals: &mut Refusals) {
    let module = facts.module;
    let mut reached = facts.image.address;
    for span in spans {
        let start = span.address;
        if start > reached {
            let reason = format!("{reached:#010x} to {start:#010x} belongs to nothing");
            refusals.add(module, reason);
        }
        if start < reached {
            let reason = format!("{start:#010x} overlaps what ends at {reached:#010x}");
            refusals.add(module, reason);
        }
        reached = reached.max(span.end());
    }
    let end = facts.image.end();
    if reached != end {
        let reason = format!("the spans end at {reached:#010x}, the image at {end:#010x}");
        refusals.add(module, reason);
    }
}
