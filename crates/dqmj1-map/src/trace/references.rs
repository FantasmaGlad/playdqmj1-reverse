use std::collections::BTreeSet;

use super::body::{Body, Step};
use super::constants::{State, get, settle};
use super::liveness::{ARGUMENTS, Needs, RESULT};
use super::value::{Origin, Value};
use crate::decode::{Access, Effect, Flow, Instruction, Mode, PROGRAM, bit};
use crate::image::Image;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Reference {
    pub site: u32,
    pub address: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct References {
    pub calls: BTreeSet<(Reference, Mode)>,
    pub jumps: BTreeSet<(Reference, Mode)>,
    pub indirect: BTreeSet<u32>,
    pub reads: BTreeSet<Reference>,
    pub writes: BTreeSet<Reference>,
    pub pointers: BTreeSet<Reference>,
    pub unfollowed: BTreeSet<(Access, Origin, u32)>,
}

pub fn references(image: &Image<'_>, body: &Body, needs: &Needs) -> References {
    let states = settle(image, body);
    let mut collector = Collector {
        found: References::default(),
        body,
        needs,
        literals: BTreeSet::new(),
        used: BTreeSet::new(),
    };
    for (address, state) in &states {
        if let Some(step) = body.steps.get(address) {
            collector.visit(image, *address, step, state);
        }
    }
    collector.finish()
}

struct Collector<'a> {
    found: References,
    body: &'a Body,
    needs: &'a Needs,
    literals: BTreeSet<Reference>,
    used: BTreeSet<u32>,
}

impl Collector<'_> {
    fn visit(&mut self, image: &Image<'_>, site: u32, step: &Step, state: &State) {
        let instruction = &step.instruction;
        self.visit_flow(image, site, instruction, state);
        match instruction.effect {
            Effect::Literal {
                address, width: 4, ..
            } => {
                let literal = image.word(address);
                let literal = literal.map(|address| Reference { site, address });
                self.literals.extend(literal);
            }
            Effect::Memory {
                access,
                base,
                offset,
                index,
                stored,
                ..
            } => {
                let (base, table) = (get(state, base), index.map(|index| get(state, index)));
                let start = offset.unwrap_or(0);
                self.access(access, site, &base, start);
                match table.filter(Value::has_table) {
                    Some(table) => self.access(access, site, &table, 0),
                    None if base.has_table() => {}
                    None => self.lose(access, site, &base),
                }
                self.escape_all(site, stored, state);
            }
            Effect::SystemCall => self.escape_all(site, instruction.reads, state),
            Effect::Coprocessor => self.use_all(instruction.reads, state),
            _ => {}
        }
    }

    fn visit_flow(
        &mut self,
        image: &Image<'_>,
        site: u32,
        instruction: &Instruction,
        state: &State,
    ) {
        let register = match instruction.flow {
            Flow::Call { target, mode } => {
                self.call(site, target, mode);
                return self.escape_arguments(site, state);
            }
            Flow::Jump { target } if self.body.leaves.contains(&(site, target)) => {
                let reference = Reference {
                    site,
                    address: target,
                };
                self.found.jumps.insert((reference, self.body.mode));
                return self.escape_arguments(site, state);
            }
            Flow::JumpRegister { register } | Flow::CallRegister { register } => register,
            Flow::JumpLoaded => PROGRAM,
            Flow::Return if self.needs.result => {
                return self.escape(site, &get(state, RESULT));
            }
            _ => return,
        };
        self.escape_arguments(site, state);
        match self.destination(image, site, instruction, register, state) {
            Some((target, mode)) => self.call(site, target, mode),
            None => {
                self.found.indirect.insert(site);
            }
        }
    }

    fn destination(
        &mut self,
        image: &Image<'_>,
        site: u32,
        instruction: &Instruction,
        register: u8,
        state: &State,
    ) -> Option<(u32, Mode)> {
        if let Effect::Literal { address, .. } = instruction.effect {
            let target = image.word(address)?;
            self.used.insert(target);
            return Some(Mode::of_pointer(target));
        }
        if register == PROGRAM {
            let switches = self.body.mode == Mode::Thumb && instruction.effect == Effect::None;
            return switches.then_some(((site + 4) & !3, Mode::Arm));
        }
        let value = get(state, register);
        let target = value.exact()?;
        self.used.extend(value.tables().map(|(table, _)| table));
        Some(Mode::of_pointer(target))
    }

    fn call(&mut self, site: u32, address: u32, mode: Mode) {
        self.found.calls.insert((Reference { site, address }, mode));
    }

    fn lose(&mut self, access: Access, site: u32, base: &Value) {
        let origins = Origin::UNFOLLOWED.into_iter();
        let origins = origins.filter(|origin| base.origins().holds(*origin));
        let lost = origins.map(|origin| (access, origin, site));
        self.found.unfollowed.extend(lost);
    }

    fn access(&mut self, access: Access, site: u32, base: &Value, offset: i32) {
        for (table, exact) in base.tables() {
            self.used.insert(table);
            let address = exact.map_or(table, |exact| exact.wrapping_add_signed(offset));
            let reference = Reference { site, address };
            match access {
                Access::Load => self.found.reads.insert(reference),
                Access::Store => self.found.writes.insert(reference),
            };
        }
    }

    fn escape_arguments(&mut self, site: u32, state: &State) {
        self.escape_all(site, self.needs.at(site) & ARGUMENTS, state);
    }

    fn escape_all(&mut self, site: u32, registers: u16, state: &State) {
        for (register, value) in (0_u8..).zip(state) {
            if registers & bit(register) != 0 {
                self.escape(site, value);
            }
        }
    }

    fn use_all(&mut self, registers: u16, state: &State) {
        for (register, value) in (0_u8..).zip(state) {
            if registers & bit(register) != 0 {
                self.used.extend(value.tables().map(|(table, _)| table));
            }
        }
    }

    fn escape(&mut self, site: u32, value: &Value) {
        for (table, exact) in value.tables() {
            self.used.insert(table);
            let address = exact.unwrap_or(table);
            self.found.pointers.insert(Reference { site, address });
        }
    }

    fn finish(mut self) -> References {
        let unused = self.literals.into_iter();
        let unused = unused.filter(|literal| !self.used.contains(&literal.address));
        self.found.pointers.extend(unused);
        self.found
    }
}
