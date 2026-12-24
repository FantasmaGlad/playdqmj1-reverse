use std::collections::BTreeMap;
use std::rc::Rc;

use super::flags::EVERY;
use super::form::{Form, LAST_REGISTER, Outcome, Root, Word};
use super::frame::Frame;
use super::value::Value;
use crate::decode::{PROGRAM, STACK};

const TRACKED: usize = PROGRAM as usize;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct State {
    registers: [Rc<Value>; TRACKED],
    frame: Rc<Frame>,
}

impl State {
    pub fn at_entry() -> Self {
        let mut register = 0;
        let registers = std::array::from_fn(|_| {
            let form = match register {
                0..=LAST_REGISTER => Form::at(argument(register), 0),
                STACK => Form::at(Root::Frame, 0),
                _ => Form::unknown(super::Kind::Word),
            };
            register += 1;
            Rc::new(Value::of(form))
        });
        Self {
            registers,
            frame: Rc::default(),
        }
    }

    pub fn frame(&self) -> &Frame {
        &self.frame
    }

    pub fn frame_mut(&mut self) -> &mut Frame {
        Rc::make_mut(&mut self.frame)
    }

    pub fn get(&self, register: u8) -> Value {
        let known = self.registers.get(usize::from(register));
        known.map_or_else(Value::unknown, |value| Value::clone(value))
    }

    pub fn passed(&self) -> BTreeMap<u8, Value> {
        let registers = 0..=LAST_REGISTER;
        registers
            .map(|register| (register, self.get(register)))
            .collect()
    }

    pub fn set(&mut self, register: u8, value: Value) {
        if let Some(slot) = self.registers.get_mut(usize::from(register)) {
            *slot = Rc::new(value);
        }
    }

    pub fn flags(&self) -> u16 {
        let stack = self.registers.get(usize::from(STACK));
        stack.map_or(EVERY, |value| value.flags())
    }

    pub fn under(&self, flags: u16) -> Option<Self> {
        if flags == EVERY {
            return Some(self.clone());
        }
        let kept = Self {
            registers: self
                .registers
                .each_ref()
                .map(|value| Rc::new(value.under(flags))),
            frame: Rc::new(self.frame.under(flags)),
        };
        (kept.flags() != 0).then_some(kept)
    }

    pub fn forget_flags(&mut self) {
        let partial = self.registers.iter_mut().filter(|value| value.is_partial());
        partial.for_each(|value| Rc::make_mut(value).forget_flags());
        if self.frame.is_partial() {
            self.frame_mut().each(Value::forget_flags);
        }
    }

    pub fn join(&mut self, other: &Self, widens: bool) -> bool {
        let flags = (self.flags(), other.flags());
        let mut changed = false;
        if !Rc::ptr_eq(&self.frame, &other.frame) {
            changed |= self.frame_mut().join(&other.frame, flags, widens);
        }
        for (ours, theirs) in self.registers.iter_mut().zip(&other.registers) {
            if !Rc::ptr_eq(ours, theirs) && ours != theirs {
                changed |= Rc::make_mut(ours).meet(theirs, widens);
            }
        }
        changed
    }

    pub fn stack(&self) -> Option<i32> {
        let stack = self.registers.get(usize::from(STACK))?;
        stack.single().and_then(Form::frame_offset)
    }

    pub fn after_call(&mut self, site: u32) {
        let outcome = |high| {
            let of = Outcome { site, high };
            Value::of(Form::at(Root::Outcome { of, sure: true }, 0))
        };
        self.set(0, outcome(false));
        self.set(1, outcome(true));
        for register in [2, 3, 12, 14] {
            self.set(register, Value::unknown());
        }
    }
}

const fn argument(register: u8) -> Root {
    Root::Argument {
        word: Word::Register(register),
        sure: true,
    }
}
