use super::arithmetic::read;
use super::form::{Form, LAST_ARGUMENT, Root, Word};
use super::kind::Kind;
use super::local::{Demand, Local};
use super::machine::{Context, lowest_place};
use super::state::State;
use super::touch::note;
use super::value::Value;
use crate::decode::{Access, Action, LINK, Operand, PROGRAM, Start, Transfer, bit};
use crate::trace::{ARGUMENTS, KEPT_BY_CALLS};

const SAVED: u16 = KEPT_BY_CALLS | bit(LINK);
const WORD: u8 = 4;

#[derive(Debug, Clone, Copy)]
struct Unit {
    width: u8,
    kind: Kind,
    block: bool,
}

pub fn is_exact(transfer: &Transfer, state: &State) -> bool {
    let base = state.get(transfer.base);
    let exact = base.single().and_then(Form::frame_offset).is_some();
    exact && transfer.width >= WORD && matches!(transfer.start, Start::Offset(_))
}

pub const fn pushes(transfer: &Transfer) -> bool {
    transfer.block || transfer.writes_back.is_some()
}

pub fn transfer(context: &Context<'_>, state: &mut State, local: &mut Local) {
    let Action::Transfer(transfer) = context.meaning.action else {
        return;
    };
    let base = context.get(state, transfer.base);
    let places = moved(context, state, &base, transfer.start);
    note(context.address, &transfer, &places, &mut local.touches);
    let after = transfer
        .writes_back
        .map(|amount| moved(context, state, &base, amount));
    if let Some(after) = after {
        state.set(transfer.base, after);
    }
    let stored = transfer.swaps || transfer.access == Access::Store;
    let listed = (0..=PROGRAM).filter(|register| transfer.registers & bit(*register) != 0);
    let split = transfer.block || transfer.width > WORD;
    let width = transfer.width.min(WORD);
    let mut loaded = Vec::new();
    for (index, register) in (0..).zip(listed) {
        let place = places.map(|form| form.moved_by(if split { index * 4 } else { 0 }));
        if stored && !transfer.swaps {
            let value = saved(&transfer, context.get(state, register));
            store(state, &place, width, &value, local);
        } else {
            let kind = Kind::loaded(width, transfer.signed);
            let unit = Unit {
                width,
                kind,
                block: transfer.block,
            };
            loaded.push((register, load(state, &place, unit, local)));
        }
    }
    for (register, value) in loaded {
        state.set(register, value);
    }
}

fn saved(transfer: &Transfer, value: Value) -> Value {
    let aligns = transfer.registers & ARGUMENTS != 0 && transfer.registers & SAVED != 0;
    if transfer.block && aligns {
        value.map(|form| match form.root {
            Root::Argument {
                word: Word::Register(0..=LAST_ARGUMENT),
                ..
            } => form.doubted(),
            _ => form,
        })
    } else {
        value
    }
}

fn moved(context: &Context<'_>, state: &State, base: &Value, start: Start) -> Value {
    match start {
        Start::Offset(offset) => base.map(|form| form.moved_by(offset)),
        Start::Index {
            register,
            shift,
            down,
        } => {
            let index = read(context, state, Operand::Register { register, shift });
            let combine = if down { Form::minus } else { Form::plus };
            base.with(&index, combine)
        }
    }
}

fn store(state: &mut State, place: &Value, width: u8, value: &Value, local: &mut Local) {
    if let Some(offset) = place.single().and_then(Form::frame_offset) {
        state.frame_mut().store(offset, width, value.clone());
        return;
    }
    if let Some(lowest) = lowest_place(place) {
        state.frame_mut().blur(lowest);
    }
    let leaves = place.forms().any(|form| form.root != Root::Frame);
    let pointed = lowest_place(value).filter(|_| leaves);
    if pointed.is_some() {
        let lowest = |known: Option<i32>| known.into_iter().chain(pointed).min();
        let frame = state.frame_mut();
        frame.exposed = lowest(frame.exposed);
        frame.published = lowest(frame.published);
        let hidden = pointed.map(|lowest| state.frame().received_from(lowest));
        local.need_all(hidden.into_iter().flatten(), Demand::STACK);
    }
}

fn load(state: &State, place: &Value, unit: Unit, local: &mut Local) -> Value {
    let Unit { width, kind, block } = unit;
    let mut found = Value::default();
    for (form, flags) in place.flagged() {
        let value = match (form.frame_offset(), form.placed()) {
            (Some(offset), _) => {
                let read = state.frame().load(offset, width, kind);
                local.need_all(read.used, Demand::READ);
                let received = read.value.received();
                let arguments = received.filter(|root| match root {
                    Root::Argument {
                        word: Word::Register(0..=LAST_ARGUMENT),
                        ..
                    } => !block,
                    _ => false,
                });
                local.need_all(arguments.collect::<Vec<_>>(), Demand::READ);
                read.value
            }
            (None, based) if based.root == Root::Frame => {
                let hidden = state.frame().received_from(based.lowest());
                local.need_all(hidden, Demand::STACK);
                Value::of(Form::unknown(kind))
            }
            (None, based) => match (based.root, based.steps.is_empty(), width) {
                (Root::Fixed(address), true, WORD) => {
                    let address = address.wrapping_add_signed(based.offset);
                    Value::of(Form::at(Root::Loaded(address), 0))
                }
                _ => Value::of(Form::unknown(kind)),
            },
        };
        found.join(&value.under(flags));
    }
    found
}
