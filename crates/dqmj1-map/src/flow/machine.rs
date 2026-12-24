use std::collections::{BTreeMap, BTreeSet};

use super::flags::{EVERY, passing};
use super::form::{Form, LAST_ARGUMENT, Root, Word};
use super::local::{Demand, Local, Passage};
use super::state::State;
use super::value::Value;
use super::{arithmetic, memory};
use crate::decode::{
    Access, Action, Effect, Flow, Instruction, Mode, Operand, PROGRAM, STACK, Semantics, Shift,
    bit, semantics,
};
use crate::image::Image;
use crate::trace::{ARGUMENTS, Body, Step};

const SETTLED_VISITS: u32 = 48;

pub fn run(image: &Image<'_>, body: &Body, entry: u32) -> Local {
    let machine = Machine { image, body };
    let states = machine.settle(entry);
    let mut local = Local::default();
    for (&address, state) in &states {
        if let Some(step) = body.steps.get(&address) {
            machine.execute(address, step, state, &mut local);
        }
    }
    local
}

struct Machine<'a> {
    image: &'a Image<'a>,
    body: &'a Body,
}

pub struct Context<'a> {
    pub mode: Mode,
    pub address: u32,
    pub image: &'a Image<'a>,
    pub instruction: &'a Instruction,
    pub meaning: Semantics,
}

impl Context<'_> {
    pub fn get(&self, state: &State, register: u8) -> Value {
        if register == PROGRAM {
            let ahead = 2 * self.mode.alignment();
            return Value::of(Form::literal(self.address.wrapping_add(ahead) & !3));
        }
        state.get(register)
    }
}

impl Machine<'_> {
    fn settle(&self, entry: u32) -> BTreeMap<u32, State> {
        let mut states = BTreeMap::from([(entry, State::at_entry())]);
        let mut pending = BTreeSet::from([entry]);
        let mut visits: BTreeMap<u32, u32> = BTreeMap::new();
        while let Some(address) = pending.pop_first() {
            let (Some(step), Some(state)) = (self.body.steps.get(&address), states.get(&address))
            else {
                continue;
            };
            for (next, after) in self.execute(address, step, state, &mut Local::default()) {
                let Some(known) = states.get_mut(&next) else {
                    states.insert(next, after);
                    pending.insert(next);
                    continue;
                };
                let seen = visits.entry(next).or_default();
                if known.join(&after, *seen > SETTLED_VISITS) {
                    *seen += 1;
                    pending.insert(next);
                }
            }
        }
        states
    }

    fn execute(
        &self,
        address: u32,
        step: &Step,
        state: &State,
        local: &mut Local,
    ) -> Vec<(u32, State)> {
        let instruction = &step.instruction;
        let context = Context {
            mode: self.body.mode,
            address,
            image: self.image,
            instruction,
            meaning: semantics(self.body.mode, self.image.from(address), instruction),
        };
        let taken = passing(context.meaning.condition);
        let following = address + instruction.size;
        let mut found = Vec::new();
        if let Some(state) = state.under(taken) {
            let after = take(&context, step, state, local);
            let goes_on = matches!(
                instruction.flow,
                Flow::Next | Flow::Call { .. } | Flow::CallRegister { .. }
            );
            let next = (goes_on && step.next).then_some(following);
            let targets = step.jumps.iter().chain(&next);
            found.extend(targets.map(|&to| (to, after.clone())));
        }
        if instruction.conditional && step.next {
            let skipped = if taken == EVERY { EVERY } else { !taken };
            found.extend(state.under(skipped).map(|state| (following, state)));
        }
        for (next, after) in found.iter().filter(|(next, _)| !self.body.runs(*next)) {
            local
                .passages
                .push(passage(address, Some(*next), true, after));
        }
        found.retain(|(next, _)| self.body.runs(*next));
        found
    }
}

fn take(context: &Context<'_>, step: &Step, mut state: State, local: &mut Local) -> State {
    note_uses(context, &state, local);
    memory::transfer(context, &mut state, local);
    arithmetic::compute(context, &mut state);
    leave(context.address, step, &mut state, local);
    if context.meaning.changes_flags {
        state.forget_flags();
    }
    if let Some(stack) = state.stack()
        && state.frame().is_below(stack)
    {
        state.frame_mut().release(stack);
    }
    state
}

fn leave(address: u32, step: &Step, state: &mut State, local: &mut Local) {
    let ends = match step.instruction.flow {
        Flow::Call { .. } | Flow::CallRegister { .. } => false,
        Flow::Jump { .. } if step.jumps.is_empty() => true,
        Flow::JumpRegister { .. } | Flow::JumpLoaded => true,
        Flow::Return => {
            local.returned.push((state.get(0), state.get(1)));
            return;
        }
        _ => return,
    };
    local.passages.push(passage(address, None, ends, state));
    if let Some(published) = state.frame().published {
        let hidden = state.frame().received_from(published);
        local.need_all(hidden, Demand::STACK);
    }
    if ends {
        return;
    }
    let passed = (0..=LAST_ARGUMENT).filter_map(|register| lowest_place(&state.get(register)));
    let kept = state.stack().and_then(|stack| {
        let words = state.frame().words_from(stack);
        words.filter_map(|(_, value)| lowest_place(value)).min()
    });
    let lowest = passed.chain(kept).chain(state.frame().exposed).min();
    if let Some(lowest) = lowest {
        let frame = state.frame_mut();
        frame.exposed = Some(lowest);
        frame.blur(lowest);
    }
    state.after_call(address);
}

pub fn lowest_place(value: &Value) -> Option<i32> {
    let places = value.forms().filter(|form| form.root == Root::Frame);
    places.map(Form::lowest).min()
}

fn passage(site: u32, falls: Option<u32>, ends: bool, state: &State) -> Passage {
    let registers = state.passed();
    let stack_at = state.stack();
    let words = stack_at.map(|stack| state.frame().words_from(stack));
    let words = words.into_iter().flatten();
    let stack: BTreeMap<u32, Value> = words.map(|(word, value)| (word, value.clone())).collect();
    let lost = match stack_at {
        Some(_) => BTreeSet::new(),
        None => state.frame().received_from(i32::MIN),
    };
    let mut behind = BTreeMap::new();
    let passed = registers.iter();
    let passed = passed.map(|(register, value)| (Word::Register(*register), value));
    let passed = passed.filter(|(word, _)| *word <= Word::Register(LAST_ARGUMENT));
    for (word, value) in passed.chain(
        stack
            .iter()
            .map(|(word, value)| (Word::Stack(*word), value)),
    ) {
        if let Some(lowest) = lowest_place(value) {
            behind.insert(word, state.frame().received_from(lowest));
        }
    }
    Passage {
        site,
        falls,
        ends,
        registers,
        stack,
        stack_at,
        behind,
        lost,
    }
}

fn note_uses(context: &Context<'_>, state: &State, local: &mut Local) {
    let instruction = context.instruction;
    let system = instruction.effect == Effect::SystemCall;
    let demand = if system { Demand::SYSTEM } else { Demand::READ };
    let mut read = instruction.reads;
    let copies = matches!(
        context.meaning.action,
        Action::Move(Operand::Register {
            shift: Shift::None,
            ..
        })
    );
    let dumps = matches!(
        context.meaning.action,
        Action::Transfer(transfer) if transfer.block && transfer.registers & bit(STACK) != 0
    );
    if let Action::Transfer(transfer) = context.meaning.action
        && transfer.access == Access::Store
        && memory::is_exact(&transfer, state)
    {
        let kept = if memory::pushes(&transfer) {
            transfer.registers
        } else {
            transfer.registers & !ARGUMENTS
        };
        read &= !kept | bit(transfer.base);
    }
    for register in (0..PROGRAM).filter(|register| read & bit(*register) != 0) {
        let received: Vec<Root> = state.get(register).received().collect();
        let kept = |root: &Root| !(copies || dumps) || matches!(root, Root::Argument { .. });
        local.need_all(received.into_iter().filter(kept), demand);
    }
}
