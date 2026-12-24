use super::super::{Access, Effect, Flow, Instruction, STACK, Writeback, bit};
use super::{ALWAYS, Action, Combination, Operand, Semantics, Shift, Start, Transfer};

const STACK_WORD: i32 = 4;

pub fn semantics(half: u16, instruction: &Instruction) -> Semantics {
    Semantics {
        condition: ALWAYS,
        changes_flags: !matches!(instruction.flow, Flow::Jump { .. }),
        action: action(half, instruction),
    }
}

fn action(half: u16, instruction: &Instruction) -> Action {
    let amount = u32::from(half >> 6 & 0x1F);
    let shifted = |shift| {
        Action::Move(Operand::Register {
            register: (half >> 3 & 7) as u8,
            shift,
        })
    };
    let words = i32::from(half & 0x7F) * STACK_WORD;
    match half >> 8 {
        0x00..=0x07 if amount != 0 => shifted(Shift::Left(amount)),
        0x08..=0x0F => shifted(Shift::Right(if amount == 0 { 32 } else { amount })),
        0x10..=0x17 => shifted(Shift::Arithmetic(if amount == 0 { 32 } else { amount })),
        0xB0 => moved_by(STACK, if half & 0x80 == 0 { words } else { -words }),
        _ => effect(half, instruction),
    }
}

const fn moved_by(base: u8, amount: i32) -> Action {
    Action::Combine {
        kind: Combination::Add,
        left: Operand::plain(base),
        right: Operand::Constant(amount.cast_unsigned()),
    }
}

fn effect(half: u16, instruction: &Instruction) -> Action {
    let combined = |kind, left, right| Action::Combine {
        kind,
        left: Operand::plain(left),
        right: Operand::plain(right),
    };
    match instruction.effect {
        Effect::Constant { value, .. } => Action::Move(Operand::Constant(value)),
        Effect::Copy { source, .. } => Action::Move(Operand::plain(source)),
        Effect::Offset { base, amount, .. } => moved_by(base, amount),
        Effect::Sum { left, right, .. } => combined(Combination::Add, left, right),
        Effect::Difference { base, less, .. } => combined(Combination::Subtract, base, less),
        Effect::Memory { .. } => transfer(half, instruction),
        _ => Action::Unknown,
    }
}

fn transfer(half: u16, instruction: &Instruction) -> Action {
    let Effect::Memory {
        access,
        base,
        offset,
        index,
        stored,
        width,
        writeback,
    } = instruction.effect
    else {
        return Action::Unknown;
    };
    let on_stack = half >> 12 == 11;
    let moved = match writeback {
        Writeback::By(_) => bit(base),
        _ if on_stack => bit(STACK),
        _ => 0,
    };
    let registers = match access {
        Access::Load => instruction.writes & !moved,
        Access::Store => stored,
    };
    let bytes = registers.count_ones().cast_signed() * STACK_WORD;
    let pushed = on_stack && access == Access::Store;
    let start = match (offset, index) {
        (_, Some(register)) => Start::Index {
            register,
            shift: Shift::None,
            down: false,
        },
        (Some(offset), None) => Start::Offset(offset),
        (None, None) => Start::Offset(-bytes),
    };
    Action::Transfer(Transfer {
        access,
        swaps: false,
        base,
        start,
        registers,
        width,
        signed: half >> 12 == 5 && matches!(half >> 9 & 7, 3 | 7),
        writes_back: match writeback {
            Writeback::By(amount) => Some(Start::Offset(amount)),
            _ if on_stack => Some(Start::Offset(if pushed { -bytes } else { bytes })),
            _ => None,
        },
        block: on_stack || half >> 12 == 12,
    })
}
