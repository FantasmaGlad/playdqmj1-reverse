use std::collections::{BTreeMap, BTreeSet};

use dqmj1_extract::digest::sha256_hex;

use super::data::{marks, spans};
use super::{Atlas, Facts, FunctionFacts, Place, Span, sign};
use crate::image::Module;
use crate::survey::{Function, Territory};
use crate::trace::{Defect, Reference};

pub fn build(territories: &[Territory<'_>], tables: &[(Module, u32)]) -> Vec<Facts> {
    let atlas = Atlas { territories };
    let marks = marks(atlas, tables);
    let none = BTreeSet::new();
    let facts = territories.iter().map(|territory| {
        let image = &territory.image;
        let known = marks.get(&image.module).unwrap_or(&none);
        let (data, unattributed) = spans(territory, known);
        let functions = territory.functions.values();
        Facts {
            module: image.module,
            sha256: sha256_hex(image.bytes),
            image: Span {
                address: image.address,
                size: image.size(),
            },
            zeroed: image.zeroed,
            functions: functions
                .map(|function| describe(atlas, territory, function))
                .collect(),
            data,
            unattributed,
        }
    });
    facts.collect()
}

fn describe(atlas: Atlas<'_>, territory: &Territory<'_>, function: &Function) -> FunctionFacts {
    let module = territory.image.module;
    let (body, found) = (&function.body, &function.references);
    let span = Span {
        address: body.entry,
        size: body.end() - body.entry,
    };
    let places = |references: &mut dyn Iterator<Item = &Reference>| -> Vec<Place> {
        let places = references.filter_map(|reference| atlas.data(module, reference.address));
        places.collect::<BTreeSet<_>>().into_iter().collect()
    };
    let falls = body.defects.iter().filter_map(|defect| match *defect {
        Defect::FallsThrough(next) => Some((next, body.mode)),
        _ => None,
    });
    let calls = found.calls.iter().chain(&found.jumps);
    let calls: BTreeSet<Place> = calls
        .map(|(reference, mode)| (reference.address, *mode))
        .chain(falls)
        .filter_map(|(address, mode)| atlas.call(module, address, mode))
        .collect();
    FunctionFacts {
        span,
        mode: body.mode,
        signature: sign(atlas, territory, function, span),
        calls: calls.into_iter().collect(),
        indirect_calls: found.indirect.iter().copied().collect(),
        reads: places(&mut found.reads.iter().chain(&found.pointers)),
        writes: places(&mut found.writes.iter()),
        regions: BTreeMap::new(),
    }
}
