use std::collections::{BTreeMap, BTreeSet};

use super::{Atlas, Span};
use crate::image::Module;
use crate::survey::{Gap, Territory, gaps};
use crate::trace::Defect;

pub type Marks = BTreeMap<Module, BTreeSet<u32>>;

pub fn spans(territory: &Territory<'_>, marks: &BTreeSet<u32>) -> (Vec<Span>, Vec<Span>) {
    let (mut data, mut unattributed) = (Vec::new(), Vec::new());
    for gap in open(territory) {
        let mut start = gap.start;
        let mut known = false;
        for &mark in marks.range(gap.start..gap.end) {
            push(
                if known { &mut data } else { &mut unattributed },
                start,
                mark,
            );
            (start, known) = (mark, true);
        }
        push(
            if known { &mut data } else { &mut unattributed },
            start,
            gap.end,
        );
    }
    (data, unattributed)
}

fn push(spans: &mut Vec<Span>, start: u32, end: u32) {
    if start < end {
        spans.push(Span {
            address: start,
            size: end - start,
        });
    }
}

fn open(territory: &Territory<'_>) -> impl Iterator<Item = Gap> {
    gaps(territory).into_iter().filter(|gap| !gap.inside)
}

pub fn marks(atlas: Atlas<'_>, tables: &[(Module, u32)]) -> Marks {
    let mut marks = Marks::new();
    for &(module, address) in tables {
        marks.entry(module).or_default().insert(address);
    }
    for territory in atlas.territories {
        let from = territory.image.module;
        for function in territory.functions.values() {
            let found = &function.references;
            let all = found
                .reads
                .iter()
                .chain(&found.writes)
                .chain(&found.pointers);
            for reference in all {
                mark(atlas, from, reference.address, &mut marks);
            }
            for defect in &function.body.defects {
                if let Defect::LiteralOutside(address) = defect {
                    mark(atlas, from, *address, &mut marks);
                }
            }
        }
    }
    follow(atlas, &mut marks);
    marks
}

fn mark(atlas: Atlas<'_>, from: Module, address: u32, marks: &mut Marks) -> bool {
    let Some(holder) = atlas.holder(from, address) else {
        return false;
    };
    marks
        .entry(holder.image.module)
        .or_default()
        .insert(address)
}

fn follow(atlas: Atlas<'_>, marks: &mut Marks) {
    let mut grew = true;
    while grew {
        grew = false;
        for territory in atlas.territories {
            let from = territory.image.module;
            let known = marks.get(&from).cloned().unwrap_or_default();
            for span in spans(territory, &known).0 {
                for (_, value) in territory.image.words(span.address, span.end()) {
                    grew |= mark(atlas, from, value, marks);
                }
            }
        }
    }
}
