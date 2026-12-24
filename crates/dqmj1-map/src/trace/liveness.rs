use std::collections::BTreeMap;

use super::body::{Body, Step};
use crate::decode::{Flow, Instruction, LINK, bit};

pub const ARGUMENTS: u16 = 0b0000_0000_0000_1111;
pub const RESULT: u8 = 0;
const CHANGED_BY_CALL: u16 = 0b0101_0000_0000_1111;
const FOURTH_ARGUMENT: u16 = 0b0000_0000_0000_1000;
pub const KEPT_BY_CALLS: u16 = 0b0000_1111_1111_0000;

pub type Live = BTreeMap<u32, u16>;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Needs {
    pub transfers: BTreeMap<u32, u16>,
    pub after: u16,
    pub result: bool,
}

impl Needs {
    pub fn unknown() -> Self {
        Self {
            result: true,
            ..Self::default()
        }
    }

    pub fn at(&self, site: u32) -> u16 {
        self.transfers.get(&site).copied().unwrap_or(ARGUMENTS)
    }
}

pub fn live(body: &Body, needs: &Needs) -> Live {
    let mut live = Live::new();
    let mut changed = true;
    while changed {
        changed = false;
        for (&address, step) in body.steps.iter().rev() {
            let wanted = before(address, step, needs, body, &live);
            changed |= live.insert(address, wanted) != Some(wanted);
        }
    }
    live
}

pub fn live_after(address: u32, step: &Step, needs: &Needs, body: &Body, live: &Live) -> u16 {
    let following = step.next.then(|| address + step.instruction.size);
    let mut wanted = 0;
    for successor in following.into_iter().chain(step.jumps.iter().copied()) {
        wanted |= if body.runs(successor) {
            live.get(&successor).copied().unwrap_or(0)
        } else {
            needs.after
        };
    }
    wanted
}

fn before(address: u32, step: &Step, needs: &Needs, body: &Body, live: &Live) -> u16 {
    let instruction = &step.instruction;
    let (mut read, mut written) = (used(instruction), instruction.writes);
    match instruction.flow {
        Flow::Return if needs.result => read |= bit(RESULT),
        Flow::Call { .. } | Flow::CallRegister { .. } => {
            read |= needs.at(address);
            written |= CHANGED_BY_CALL;
        }
        Flow::JumpRegister { .. } | Flow::JumpLoaded => read |= needs.at(address),
        Flow::Jump { .. } if step.jumps.is_empty() => read |= needs.at(address),
        _ => {}
    }
    if instruction.conditional {
        written = 0;
    }
    read | (live_after(address, step, needs, body, live) & !written)
}

fn used(instruction: &Instruction) -> u16 {
    let read = instruction.reads;
    let saves = instruction.stores_on_stack() && read & (KEPT_BY_CALLS | bit(LINK)) != 0;
    if saves && read & ARGUMENTS == FOURTH_ARGUMENT {
        read & !FOURTH_ARGUMENT
    } else {
        read
    }
}
