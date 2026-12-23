use std::collections::BTreeMap;

use dqmj1_map::decode::Mode;
use dqmj1_map::facts::{Facts, FunctionFacts, JAPAN, PairCounts, RegionFacts, Span, pair};
use dqmj1_map::image::Module;

const HERE: Module = Module::Arm9;

fn region(functions: &[(u32, &str)], calls: &[(u32, &[u32])]) -> RegionFacts {
    let functions = functions.iter().map(|&(address, signature)| FunctionFacts {
        span: Span { address, size: 4 },
        mode: Mode::Arm,
        signature: signature.to_owned(),
        calls: Vec::new(),
        indirect_calls: Vec::new(),
        reads: Vec::new(),
        writes: Vec::new(),
        regions: BTreeMap::new(),
    });
    let facts = Facts {
        module: HERE,
        sha256: String::new(),
        image: Span {
            address: 0,
            size: 0x1000,
        },
        zeroed: 0,
        functions: functions.collect(),
        data: Vec::new(),
        unattributed: Vec::new(),
    };
    let calls = calls.iter().map(|(caller, targets)| {
        let targets = targets.iter().map(|target| (HERE, *target));
        ((HERE, *caller), targets.collect())
    });
    RegionFacts {
        facts: vec![facts],
        calls: calls.collect(),
    }
}

fn paired(ours: &mut RegionFacts, theirs: &RegionFacts) -> (Vec<(u32, u32)>, PairCounts) {
    let counts = pair(ours, theirs)[0];
    let functions = ours.facts[0].functions.iter();
    let pairs = functions.filter_map(|function| {
        let found = function.regions.get(JAPAN)?;
        Some((function.span.address, found.address))
    });
    (pairs.collect(), counts)
}

#[test]
fn only_a_signature_alone_on_both_sides_is_paired() {
    let mut ours = region(&[(0, "a"), (4, "b"), (8, "b"), (12, "c"), (16, "d")], &[]);
    let theirs = region(
        &[(100, "d"), (104, "a"), (108, "b"), (112, "c"), (116, "c")],
        &[],
    );
    let (pairs, counts) = paired(&mut ours, &theirs);
    assert_eq!(pairs, [(0, 104), (16, 100)]);
    for function in &ours.facts[0].functions {
        for found in function.regions.values() {
            let expected = (function.span.size, &function.signature);
            assert_eq!((found.size, &found.signature), expected);
        }
    }
    let expected = PairCounts {
        module: HERE,
        single: 2,
        several: 3,
        contradicted: 0,
        absent: 0,
    };
    assert_eq!(counts, expected);
}

#[test]
fn calls_of_another_number_contradict_nothing() {
    let functions = [(0, "caller"), (4, "small"), (8, "other")];
    let mut ours = region(&functions, &[(0, &[4])]);
    let theirs = region(&functions, &[(0, &[8, 4])]);
    let (pairs, counts) = paired(&mut ours, &theirs);
    assert_eq!((pairs.len(), counts.contradicted), (3, 0));
}

#[test]
fn a_pair_that_the_calls_contradict_is_dropped_with_its_caller() {
    let functions = [(0, "caller"), (4, "small"), (8, "other"), (12, "gone")];
    let mut ours = region(&functions, &[(0, &[4]), (8, &[4, 12])]);
    let others = [(0, "caller"), (4, "small"), (8, "other"), (12, "real")];
    let theirs = region(&others, &[(0, &[12]), (8, &[4, 12])]);
    let (pairs, counts) = paired(&mut ours, &theirs);
    assert_eq!(pairs, [(8, 8)]);
    assert_eq!(
        (counts.single, counts.contradicted, counts.absent),
        (1, 2, 1)
    );
}
