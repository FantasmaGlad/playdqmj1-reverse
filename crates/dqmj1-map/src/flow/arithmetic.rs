use super::form::{Form, Root};
use super::kind::Kind;
use super::machine::Context;
use super::state::State;
use super::value::Value;
use crate::decode::{Action, Combination, Effect, Operand, PROGRAM, Shift, bit};

pub fn compute(context: &Context<'_>, state: &mut State) {
    let instruction = context.instruction;
    if matches!(context.meaning.action, Action::Transfer(_)) {
        return;
    }
    let value = result(context, state);
    for register in (0..PROGRAM).filter(|register| instruction.writes & bit(*register) != 0) {
        state.set(register, value.clone());
    }
}

fn result(context: &Context<'_>, state: &State) -> Value {
    if let Effect::Literal { address, width, .. } = context.instruction.effect {
        let word = context.image.word(address).filter(|_| width == 4);
        let form = word.map_or(Form::unknown(Kind::Word), Form::literal);
        return Value::of(form);
    }
    let known = |operand| read(context, state, operand);
    match context.meaning.action {
        Action::Move(operand) => known(operand),
        Action::Invert(operand) => known(operand).map(|form| {
            let number = form.as_number().map(|number| Form::number(!number));
            number.unwrap_or(Form::unknown(Kind::Word))
        }),
        Action::Combine { kind, left, right } => {
            known(left).with(&known(right), |left, right| combined(kind, left, right))
        }
        Action::Multiply {
            left,
            right,
            plus,
            halves,
        } => {
            let factor = |register| {
                let value = known(Operand::plain(register));
                if halves { value.map(halved) } else { value }
            };
            let product = factor(left).with(&factor(right), multiplied);
            match plus {
                Some(plus) => known(Operand::plain(plus)).with(&product, Form::plus),
                None => product,
            }
        }
        Action::CountZeros => Value::of(Form::unknown(Kind::U8)),
        Action::Unknown | Action::Transfer(_) => Value::unknown(),
    }
}

pub fn read(context: &Context<'_>, state: &State, operand: Operand) -> Value {
    match operand {
        Operand::Constant(value) => Value::of(Form::number(value)),
        Operand::Register { register, shift } => {
            let value = context.get(state, register);
            match shift {
                Shift::None => value,
                _ => value.map(|form| shifted(form, shift)),
            }
        }
    }
}

fn shifted(form: Form, shift: Shift) -> Form {
    let number = form.as_number();
    match shift {
        Shift::None => form,
        Shift::Left(amount) => form.times(1_u32.checked_shl(amount).unwrap_or(0)),
        Shift::Right(amount) => match number {
            Some(number) => Form::number(number.checked_shr(amount).unwrap_or(0)),
            None => Form::unknown(form.kind.shifted_right(amount)),
        },
        Shift::Arithmetic(amount) => match number {
            Some(number) => {
                let moved = number.cast_signed() >> amount.min(31);
                Form::number(moved.cast_unsigned())
            }
            None => Form::unknown(form.kind.shifted_arithmetic(amount)),
        },
        Shift::Unknown => Form::unknown(Kind::Word),
    }
}

fn halved(form: Form) -> Form {
    if let Some(number) = form.as_number() {
        let [low, high, ..] = number.to_le_bytes();
        let half = i32::from(i16::from_le_bytes([low, high]));
        return Form::number(half.cast_unsigned());
    }
    match form.kind {
        Kind::U16 | Kind::Word => Form::unknown(Kind::S16),
        kind => Form::unknown(kind),
    }
}

fn multiplied(left: Form, right: Form) -> Form {
    match (left.as_number(), right.as_number()) {
        (Some(factor), _) => right.times(factor),
        (_, Some(factor)) => left.times(factor),
        _ => Form::unknown(Kind::Word),
    }
}

fn combined(kind: Combination, left: Form, right: Form) -> Form {
    match kind {
        Combination::Add => left.plus(right),
        Combination::Subtract => left.minus(right),
        Combination::And => masked(left, right),
        Combination::Clear => match right.as_number() {
            Some(cleared) => masked(left, Form::number(!cleared)),
            None if left.kind.is_unsigned() => Form::unknown(left.kind),
            None => near_pointer(left, right),
        },
        Combination::Or | Combination::ExclusiveOr => {
            let numbers = (left.as_number(), right.as_number());
            match numbers {
                (Some(left), Some(right)) if kind == Combination::Or => Form::number(left | right),
                (Some(left), Some(right)) => Form::number(left ^ right),
                _ if left.kind.is_unsigned() && right.kind.is_unsigned() => {
                    Form::unknown(left.kind.covering(right.kind))
                }
                _ => near_pointer(left, right),
            }
        }
    }
}

fn masked(left: Form, right: Form) -> Form {
    match (left.as_number(), right.as_number()) {
        (Some(left), Some(right)) => Form::number(left & right),
        (Some(mask), None) => masked_by(right, mask),
        (None, Some(mask)) => masked_by(left, mask),
        _ if left.kind.is_unsigned() => masked_by(right, high_bits(left.kind)),
        _ if right.kind.is_unsigned() => masked_by(left, high_bits(right.kind)),
        _ => near_pointer(left, right),
    }
}

fn high_bits(kind: Kind) -> u32 {
    u32::try_from(kind.range().1).unwrap_or(u32::MAX)
}

fn masked_by(form: Form, mask: u32) -> Form {
    let kind = form.kind.masked(mask);
    if kind == Kind::Word {
        return near_pointer(form, Form::unknown(Kind::Word));
    }
    Form::unknown(kind)
}

fn near_pointer(left: Form, right: Form) -> Form {
    let known = |form: &Form| matches!(form.root, Root::Fixed(_) | Root::Frame);
    match (known(&left), known(&right)) {
        (true, false) => left.plus(Form::unknown(Kind::Word)),
        (false, true) => right.plus(Form::unknown(Kind::Word)),
        _ => Form::unknown(Kind::Word),
    }
}
