use std::collections::BTreeSet;

use crate::decode::{Effect, Flow, Mode, PROGRAM, bit};
use crate::image::{Image, THUMB_PADDING};
use crate::trace::Body;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Nature {
    Epilogue,
    Padding,
    Table,
    Code,
    Unknown,
}

impl Nature {
    const ALL: [Self; 5] = [
        Self::Epilogue,
        Self::Padding,
        Self::Table,
        Self::Code,
        Self::Unknown,
    ];

    pub const fn name(self) -> &'static str {
        match self {
            Self::Epilogue => "epilogue",
            Self::Padding => "padding",
            Self::Table => "table",
            Self::Code => "code",
            Self::Unknown => "unknown",
        }
    }

    pub fn named(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|nature| nature.name() == name)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Island {
    pub address: u32,
    pub size: u32,
    pub nature: Nature,
}

fn reached(body: &Body) -> BTreeSet<u32> {
    let mut found = BTreeSet::new();
    let mut pending = vec![body.entry];
    while let Some(address) = pending.pop() {
        let Some(step) = body.steps.get(&address) else {
            continue;
        };
        if found.insert(address) {
            pending.extend(&step.jumps);
            pending.extend(step.next.then(|| address + step.instruction.size));
        }
    }
    found
}

pub fn islands(image: &Image<'_>, body: &Body) -> Vec<Island> {
    let reached = reached(body);
    let missed = body.steps.iter();
    let missed = missed.filter(|(address, _)| !reached.contains(address));
    let missed = missed.map(|(&address, step)| (address, address + step.instruction.size));
    let mut spans: Vec<(u32, u32)> = body.holes().chain(missed).collect();
    spans.sort_unstable();
    let mut merged: Vec<(u32, u32)> = Vec::new();
    for (start, end) in spans {
        match merged.last_mut() {
            Some(last) if last.1 == start => last.1 = end,
            _ => merged.push((start, end)),
        }
    }
    let islands = merged.into_iter().map(|(start, end)| Island {
        address: start,
        size: end - start,
        nature: nature(image, body, start, end),
    });
    islands.collect()
}

fn nature(image: &Image<'_>, body: &Body, start: u32, end: u32) -> Nature {
    let bytes = image.range(start, end);
    if body.mode == Mode::Thumb && THUMB_PADDING.iter().any(|half| half == bytes) {
        return Nature::Padding;
    }
    let named = body
        .steps
        .values()
        .any(|step| match step.instruction.effect {
            Effect::Constant { value, .. } if step.instruction.reads & bit(PROGRAM) != 0 => {
                value < end && value + (end - start) >= start
            }
            _ => false,
        });
    if named {
        return Nature::Table;
    }
    let (mut address, mut restores, mut leaves) = (start, true, false);
    while address < end {
        let instruction = image.instruction(body.mode, address);
        if !instruction.is_valid() {
            return Nature::Unknown;
        }
        leaves = !instruction.continues();
        restores &= instruction.unstacks() || instruction.flow == Flow::Return;
        address += instruction.size;
    }
    match (address == end, restores && leaves) {
        (true, true) => Nature::Epilogue,
        (true, false) => Nature::Code,
        _ => Nature::Unknown,
    }
}
