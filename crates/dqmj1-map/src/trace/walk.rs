use std::collections::BTreeSet;

use super::body::{Body, Defect, Step};
use super::table;
use crate::decode::{Effect, Flow, Instruction, LINK, Mode, PROGRAM};
use crate::image::Image;

pub fn trace(image: &Image<'_>, entry: u32, mode: Mode, limit: u32) -> Body {
    trace_with(image, entry, mode, limit, &[])
}

pub fn trace_with(
    image: &Image<'_>,
    entry: u32,
    mode: Mode,
    limit: u32,
    epilogues: &[u32],
) -> Body {
    let mut last_calls = BTreeSet::new();
    loop {
        let walk = Walk {
            image,
            last_calls: &last_calls,
            body: Body::new(entry, mode, limit.min(image.end())),
            pending: epilogues.iter().copied().chain([entry]).collect(),
        };
        let body = walk.run();
        let Some(call) = call_without_return(&body) else {
            return body;
        };
        if !last_calls.insert(call) {
            return body;
        }
    }
}

struct Walk<'a> {
    image: &'a Image<'a>,
    last_calls: &'a BTreeSet<u32>,
    body: Body,
    pending: Vec<u32>,
}

impl Walk<'_> {
    fn run(mut self) -> Body {
        while let Some(address) = self.pending.pop() {
            self.follow(address);
        }
        self.find_overlaps();
        self.body.close();
        self.body
    }

    fn follow(&mut self, start: u32) {
        let mut address = start;
        let mut before: Option<Instruction> = None;
        while !self.body.steps.contains_key(&address) {
            if !(self.body.entry..self.body.limit).contains(&address) {
                self.body.defects.insert(Defect::FallsThrough(address));
                return;
            }
            let mut instruction = self.image.instruction(self.body.mode, address);
            if !instruction.is_valid() {
                self.body.defects.insert(Defect::Invalid(address));
                return;
            }
            if before.is_some_and(|before| links_after(address, before)) {
                instruction.flow = calling(instruction.flow);
            }
            let next = instruction.continues() && !self.last_calls.contains(&address);
            self.record(address, instruction, next);
            if !next {
                return;
            }
            before = Some(instruction);
            address += instruction.size;
        }
    }

    fn record(&mut self, address: u32, instruction: Instruction, next: bool) {
        let mut jumps = Vec::new();
        match instruction.flow {
            Flow::Jump { target } if self.is_inside(target) => jumps.push(target),
            Flow::Jump { target } => {
                self.body.leaves.insert((address, target));
            }
            Flow::Table { .. } => {
                match table::read(self.image, &self.body, address, &instruction) {
                    Some(found) => {
                        if let Some((first, end)) = found.offsets {
                            let offsets = (first..end).step_by(2).map(|offset| (offset, 2));
                            self.body.literals.extend(offsets);
                        }
                        jumps = found.targets;
                    }
                    None => {
                        self.body.defects.insert(Defect::UnboundedTable(address));
                    }
                }
            }
            _ => {}
        }
        if let Effect::Literal { address, width, .. } = instruction.effect {
            self.body.literals.insert(address, width);
            if !self.is_inside(address) {
                self.body.defects.insert(Defect::LiteralOutside(address));
            }
        }
        self.pending.extend(&jumps);
        let step = Step {
            instruction,
            next,
            jumps,
        };
        self.body.steps.insert(address, step);
    }

    fn is_inside(&self, address: u32) -> bool {
        (self.body.entry..self.body.limit).contains(&address)
    }

    fn find_overlaps(&mut self) {
        let mut end = 0;
        for (&address, step) in &self.body.steps {
            if address < end {
                self.body.defects.insert(Defect::InsideInstruction(address));
            }
            end = address + step.instruction.size;
            let covered = self.body.literals.range(address..end).next();
            if let Some((&literal, _)) = covered {
                self.body.defects.insert(Defect::LiteralInCode(literal));
            }
        }
    }
}

fn links_after(address: u32, before: Instruction) -> bool {
    match before.effect {
        Effect::Copy {
            register: LINK,
            source: PROGRAM,
        } => true,
        Effect::Constant {
            register: LINK,
            value,
        } => value == address + before.size,
        _ => false,
    }
}

fn calling(flow: Flow) -> Flow {
    match flow {
        Flow::JumpRegister { register } => Flow::CallRegister { register },
        Flow::JumpLoaded => Flow::CallRegister { register: PROGRAM },
        other => other,
    }
}

fn call_without_return(body: &Body) -> Option<u32> {
    body.defects.iter().find_map(|defect| match *defect {
        Defect::Invalid(address) | Defect::LiteralInCode(address) => last_call(body, address, true),
        Defect::FallsThrough(address) => last_call(body, address, false),
        _ => None,
    })
}

fn last_call(body: &Body, end: u32, through: bool) -> Option<u32> {
    let mut expected = end;
    for (&address, step) in body.steps.range(..end).rev() {
        if address + step.instruction.size != expected || !step.next {
            return None;
        }
        if step.instruction.is_call() && !step.instruction.conditional {
            return Some(address);
        }
        if !through {
            return None;
        }
        expected = address;
    }
    None
}
