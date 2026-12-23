use std::collections::{BTreeMap, BTreeSet};

use super::body::{Body, Step};
use super::liveness::{ARGUMENTS, Needs, RESULT};
use crate::decode::{Access, Effect, Flow, Instruction, Mode, PROGRAM, bit};
use crate::image::Image;

const REGISTERS: usize = 16;
const CLOBBERED_BY_CALL: u16 = 0b0101_0000_0000_1111;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Value {
    Unset,
    Known { value: u32, source: Option<u32> },
    Unknown,
}

impl Value {
    fn meet(self, other: Self) -> Self {
        match (self, other) {
            (Self::Unset, value) | (value, Self::Unset) => value,
            (left, right) if left == right => left,
            _ => Self::Unknown,
        }
    }

    const fn known(self) -> Option<u32> {
        match self {
            Self::Known { value, .. } => Some(value),
            _ => None,
        }
    }
}

impl Value {
    const fn is_pointer(self) -> bool {
        matches!(
            self,
            Self::Known {
                source: Some(_),
                ..
            }
        )
    }
}

type State = [Value; REGISTERS];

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
}

pub fn references(image: &Image<'_>, body: &Body, needs: &Needs) -> References {
    let states = settle(image, body);
    let mut collector = Collector {
        found: References::default(),
        body,
        needs,
        sources: BTreeMap::new(),
        used: BTreeSet::new(),
    };
    for (address, state) in &states {
        if let Some(step) = body.steps.get(address) {
            collector.visit(image, *address, step, state);
        }
    }
    collector.finish()
}

fn settle(image: &Image<'_>, body: &Body) -> BTreeMap<u32, State> {
    let mut states = BTreeMap::from([(body.entry, [Value::Unknown; REGISTERS])]);
    let mut pending = vec![body.entry];
    while let Some(address) = pending.pop() {
        let (Some(step), Some(state)) = (body.steps.get(&address), states.get(&address)) else {
            continue;
        };
        let after = apply(image, address, &step.instruction, state);
        let following = step.next.then(|| address + step.instruction.size);
        for &successor in following.iter().chain(&step.jumps) {
            let known = states.entry(successor).or_insert([Value::Unset; REGISTERS]);
            let merged = std::array::from_fn(|index| known[index].meet(after[index]));
            if merged != *known {
                *known = merged;
                pending.push(successor);
            }
        }
    }
    states
}

fn get(state: &State, register: u8) -> Value {
    state
        .get(usize::from(register))
        .copied()
        .unwrap_or(Value::Unknown)
}

fn apply(image: &Image<'_>, address: u32, instruction: &Instruction, before: &State) -> State {
    let mut written = instruction.writes;
    if instruction.is_call() {
        written |= CLOBBERED_BY_CALL;
    }
    let mut after = *before;
    for (register, value) in (0_u8..).zip(&mut after) {
        if written & bit(register) != 0 {
            *value = Value::Unknown;
        }
    }
    if let Some((register, value)) = produce(image, address, instruction, before)
        && let Some(slot) = after.get_mut(usize::from(register))
    {
        *slot = if instruction.conditional {
            Value::Unknown
        } else {
            value
        };
    }
    after
}

fn produce(
    image: &Image<'_>,
    address: u32,
    instruction: &Instruction,
    before: &State,
) -> Option<(u8, Value)> {
    match instruction.effect {
        Effect::Constant { register, value } => {
            let source = None;
            Some((register, Value::Known { value, source }))
        }
        Effect::Copy { register, source } => Some((register, get(before, source))),
        Effect::Offset {
            register,
            base,
            amount,
        } => {
            let Value::Known { value, source } = get(before, base) else {
                return None;
            };
            let value = value.wrapping_add_signed(amount);
            Some((register, Value::Known { value, source }))
        }
        Effect::Literal {
            register,
            address: literal,
            width: 4,
        } => {
            let source = Some(address);
            let value = image.word(literal)?;
            Some((register, Value::Known { value, source }))
        }
        _ => None,
    }
}

struct Collector<'a> {
    found: References,
    body: &'a Body,
    needs: &'a Needs,
    sources: BTreeMap<u32, u32>,
    used: BTreeSet<u32>,
}

impl Collector<'_> {
    fn visit(&mut self, image: &Image<'_>, site: u32, step: &Step, state: &State) {
        let instruction = &step.instruction;
        if let Effect::Literal {
            address, width: 4, ..
        } = instruction.effect
            && let Some(value) = image.word(address)
        {
            self.sources.insert(site, value);
        }
        if self.visit_flow(image, site, instruction, state) {
            return;
        }
        match instruction.effect {
            Effect::Memory {
                access,
                base,
                offset,
                index,
                stored,
                ..
            } => {
                let start = offset.unwrap_or(0);
                self.access(access, site, get(state, base), start);
                let table = index.map(|index| get(state, index));
                if let Some(table) = table.filter(|value| value.is_pointer()) {
                    self.access(access, site, table, 0);
                }
                self.escape_all(site, stored, state);
            }
            Effect::Copy { .. } | Effect::Literal { .. } => {}
            Effect::Coprocessor => self.use_all(instruction.reads, state),
            Effect::Offset { .. } if !instruction.conditional => {}
            _ => self.escape_all(site, instruction.reads, state),
        }
    }

    fn visit_flow(
        &mut self,
        image: &Image<'_>,
        site: u32,
        instruction: &Instruction,
        state: &State,
    ) -> bool {
        let register = match instruction.flow {
            Flow::Call { target, mode } => {
                self.call(site, target, mode);
                self.escape_arguments(site, state);
                return true;
            }
            Flow::Jump { target } if self.body.leaves.contains(&(site, target)) => {
                let reference = Reference {
                    site,
                    address: target,
                };
                self.found.jumps.insert((reference, self.body.mode));
                self.escape_arguments(site, state);
                return true;
            }
            Flow::JumpRegister { register } | Flow::CallRegister { register } => register,
            Flow::JumpLoaded => PROGRAM,
            Flow::Return => {
                if self.needs.result {
                    self.escape(site, get(state, RESULT));
                }
                return true;
            }
            _ => return false,
        };
        self.escape_arguments(site, state);
        match self.destination(image, site, instruction, register, state) {
            Some((target, mode)) => self.call(site, target, mode),
            None => {
                self.found.indirect.insert(site);
            }
        }
        true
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
            self.used.insert(site);
            return image.word(address).map(Mode::of_pointer);
        }
        if register == PROGRAM {
            let switches = self.body.mode == Mode::Thumb && instruction.effect == Effect::None;
            return switches.then_some(((site + 4) & !3, Mode::Arm));
        }
        match get(state, register) {
            Value::Known { value, source } => {
                self.used.extend(source);
                Some(Mode::of_pointer(value))
            }
            _ => None,
        }
    }

    fn call(&mut self, site: u32, address: u32, mode: Mode) {
        self.found.calls.insert((Reference { site, address }, mode));
    }

    fn access(&mut self, access: Access, site: u32, base: Value, offset: i32) {
        let Value::Known { value, source } = base else {
            return;
        };
        self.used.extend(source);
        let address = value.wrapping_add_signed(offset);
        let reference = Reference { site, address };
        match access {
            Access::Load => self.found.reads.insert(reference),
            Access::Store => self.found.writes.insert(reference),
        };
    }

    fn escape_arguments(&mut self, site: u32, state: &State) {
        self.escape_all(site, self.needs.at(site) & ARGUMENTS, state);
    }

    fn escape_all(&mut self, site: u32, registers: u16, state: &State) {
        for (register, &value) in (0_u8..).zip(state) {
            if registers & bit(register) != 0 {
                self.escape(site, value);
            }
        }
    }

    fn use_all(&mut self, registers: u16, state: &State) {
        for (register, &value) in (0_u8..).zip(state) {
            if registers & bit(register) != 0
                && let Value::Known { source, .. } = value
            {
                self.used.extend(source);
            }
        }
    }

    fn escape(&mut self, site: u32, value: Value) {
        if let Value::Known {
            source: Some(source),
            ..
        } = value
            && let Some(address) = value.known()
        {
            self.used.insert(source);
            self.found.pointers.insert(Reference { site, address });
        }
    }

    fn finish(mut self) -> References {
        for (site, address) in self.sources {
            if !self.used.contains(&site) {
                self.found.pointers.insert(Reference { site, address });
            }
        }
        self.found
    }
}
