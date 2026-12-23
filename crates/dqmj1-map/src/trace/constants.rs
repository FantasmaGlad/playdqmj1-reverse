use std::collections::BTreeMap;
use std::collections::btree_map::Entry;

use super::body::Body;
use super::liveness::{ARGUMENTS, RESULT};
use super::value::{Origin, Value};
use crate::decode::{Effect, Flow, Instruction, PROGRAM, STACK, Writeback, bit};
use crate::image::Image;

const TRACKED: usize = 15;
const CLOBBERED_BY_CALL: u16 = 0b0101_0000_0000_1111;

pub type State = [Value; TRACKED];

pub fn settle(image: &Image<'_>, body: &Body) -> BTreeMap<u32, State> {
    let mut states = BTreeMap::from([(body.entry, at_entry())]);
    let mut pending = vec![body.entry];
    while let Some(address) = pending.pop() {
        let (Some(step), Some(state)) = (body.steps.get(&address), states.get(&address)) else {
            continue;
        };
        let after = apply(image, &step.instruction, state);
        let following = step.next.then(|| address + step.instruction.size);
        for &successor in following.iter().chain(&step.jumps) {
            let changed = match states.entry(successor) {
                Entry::Vacant(free) => {
                    free.insert(after.clone());
                    true
                }
                Entry::Occupied(mut known) => join(known.get_mut(), &after),
            };
            if changed {
                pending.push(successor);
            }
        }
    }
    states
}

fn at_entry() -> State {
    let mut register = 0;
    std::array::from_fn(|_| {
        let origin = match register {
            STACK => Origin::Frame,
            _ if bit(register) & ARGUMENTS != 0 => Origin::Argument,
            _ => Origin::Other,
        };
        register += 1;
        Value::from(origin)
    })
}

fn join(known: &mut State, other: &State) -> bool {
    let pairs = known.iter_mut().zip(other);
    pairs.fold(false, |changed, (value, other)| {
        value.join(other) || changed
    })
}

pub fn get(state: &State, register: u8) -> Value {
    let known = state.get(usize::from(register)).cloned();
    known.unwrap_or_else(|| Value::from(Origin::Other))
}

fn apply(image: &Image<'_>, instruction: &Instruction, before: &State) -> State {
    let leaves = !instruction.is_call() && instruction.flow != Flow::Next;
    if instruction.conditional && leaves {
        return before.clone();
    }
    let mut written = instruction.writes;
    if instruction.is_call() {
        written |= CLOBBERED_BY_CALL;
    }
    let mut after = before.clone();
    for (register, value) in (0_u8..).zip(&mut after) {
        if written & bit(register) != 0 {
            *value = Value::from(lost(register, instruction, before));
        }
    }
    if let Some((register, value)) = produce(image, instruction, before)
        && let Some(slot) = after.get_mut(usize::from(register))
    {
        *slot = value;
    }
    if instruction.conditional {
        join(&mut after, before);
    }
    after
}

fn lost(register: u8, instruction: &Instruction, before: &State) -> Origin {
    match instruction.effect {
        _ if register == STACK => Origin::Frame,
        _ if instruction.is_call() && register == RESULT => Origin::Result,
        Effect::Memory { base, .. } if get(before, base).is_in_frame() => Origin::Stack,
        Effect::Memory { .. } => Origin::Memory,
        _ => Origin::Other,
    }
}

fn produce(image: &Image<'_>, instruction: &Instruction, before: &State) -> Option<(u8, Value)> {
    let known = |register| get(before, register);
    match instruction.effect {
        Effect::Constant { register, value } if instruction.reads & bit(PROGRAM) != 0 => {
            Some((register, Value::address(value)))
        }
        Effect::Constant { register, value } => Some((register, Value::number(value))),
        Effect::Copy { register, source } => Some((register, known(source))),
        Effect::Offset {
            register,
            base,
            amount,
        } => Some((register, known(base).moved_by(amount))),
        Effect::Sum {
            register,
            left,
            right,
        } => Some((register, known(left).sum(known(right)))),
        Effect::Difference {
            register,
            base,
            less,
        } => Some((register, known(base).difference(&known(less)))),
        Effect::Within {
            register,
            base,
            other,
        } => {
            let base = known(base);
            let other = other.map(known);
            Some((register, base.within(other.unwrap_or_default())))
        }
        Effect::Literal {
            register,
            address,
            width: 4,
        } => image
            .word(address)
            .map(|value| (register, Value::address(value))),
        Effect::Memory {
            base, writeback, ..
        } => written_back(known(base), writeback).map(|value| (base, value)),
        _ => None,
    }
}

fn written_back(base: Value, writeback: Writeback) -> Option<Value> {
    match writeback {
        Writeback::None => None,
        Writeback::By(amount) => Some(base.moved_by(amount)),
        Writeback::Unknown => Some(base.moved()),
    }
}
