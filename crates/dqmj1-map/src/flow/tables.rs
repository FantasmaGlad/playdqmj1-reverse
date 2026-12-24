use std::collections::BTreeSet;

use crate::decode::{Effect, Flow, bit};
use crate::trace::Body;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Table {
    pub address: u32,
    pub cases: u32,
    pub first: u32,
    pub lowest: u32,
}

pub fn tables(body: &Body) -> Vec<Table> {
    let joined: BTreeSet<u32> = body
        .steps
        .values()
        .flat_map(|step| step.jumps.iter().copied())
        .collect();
    let tables = body.steps.iter().filter_map(|(&address, step)| {
        let Flow::Table { index } = step.instruction.flow else {
            return None;
        };
        Some(Table {
            address,
            cases: u32::try_from(step.jumps.len()).ok()?,
            first: address + 2 * body.mode.alignment(),
            lowest: lowest(body, &joined, address, index),
        })
    });
    tables.collect()
}

fn lowest(body: &Body, joined: &BTreeSet<u32>, address: u32, index: u8) -> u32 {
    let (mut register, mut lowest, mut after) = (index, 0_u32, address);
    for (&site, step) in body.steps.range(..address).rev() {
        if joined.contains(&after) || !step.next || site + step.instruction.size != after {
            break;
        }
        after = site;
        if step.instruction.writes & bit(register) == 0 {
            continue;
        }
        match step.instruction.effect {
            Effect::Offset { base, amount, .. } if amount <= 0 && !step.instruction.conditional => {
                lowest = lowest.saturating_add(amount.unsigned_abs());
                register = base;
            }
            Effect::Copy { source, .. } if !step.instruction.conditional => register = source,
            _ => break,
        }
    }
    lowest
}
