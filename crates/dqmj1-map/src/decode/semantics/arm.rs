use super::super::{Access, Effect, Instruction, Writeback, field};
use super::{ALWAYS, Action, Combination, Operand, Semantics, Shift, Start, Transfer};

const UNCONDITIONAL: u32 = 15;

const fn flag(word: u32, position: u32) -> bool {
    word >> position & 1 == 1
}

pub fn semantics(word: u32, instruction: &Instruction) -> Semantics {
    let condition = word >> 28;
    if condition == UNCONDITIONAL {
        return Semantics {
            condition: ALWAYS,
            changes_flags: instruction.is_call(),
            action: Action::Unknown,
        };
    }
    let (changes_flags, action) = match word >> 25 & 7 {
        0 if word & 0x90 == 0x90 && word & 0x60 != 0 => (false, transfer(word, instruction)),
        0 if word & 0x0FB0_00F0 == 0x0100_0090 => (false, swap(word)),
        0 if word & 0x90 == 0x90 => (flag(word, 20), multiply(word)),
        0 if word & 0x0190_0000 == 0x0100_0000 => miscellaneous(word),
        1 if word & 0x0190_0000 == 0x0100_0000 => (true, Action::Unknown),
        0 | 1 => (flag(word, 20), arithmetic(word)),
        2..=4 => (false, transfer(word, instruction)),
        5 => (false, Action::Unknown),
        _ => (true, Action::Unknown),
    };
    Semantics {
        condition: field(word, 28),
        changes_flags: changes_flags || instruction.is_call(),
        action,
    }
}

fn operand(word: u32) -> Operand {
    if flag(word, 25) {
        return Operand::Constant((word & 0xFF).rotate_right((word >> 8 & 0xF) * 2));
    }
    Operand::Register {
        register: field(word, 0),
        shift: shift(word),
    }
}

const fn shift(word: u32) -> Shift {
    if flag(word, 4) {
        return Shift::Unknown;
    }
    let amount = word >> 7 & 0x1F;
    match (word >> 5 & 3, amount) {
        (0, 0) => Shift::None,
        (0, _) => Shift::Left(amount),
        (1, 0) => Shift::Right(32),
        (1, _) => Shift::Right(amount),
        (2, 0) => Shift::Arithmetic(32),
        (2, _) => Shift::Arithmetic(amount),
        _ => Shift::Unknown,
    }
}

fn arithmetic(word: u32) -> Action {
    let (left, right) = (Operand::plain(field(word, 16)), operand(word));
    let (kind, left, right) = match word >> 21 & 0xF {
        0 => (Combination::And, left, right),
        1 => (Combination::ExclusiveOr, left, right),
        2 => (Combination::Subtract, left, right),
        3 => (Combination::Subtract, right, left),
        4 => (Combination::Add, left, right),
        12 => (Combination::Or, left, right),
        13 => return Action::Move(right),
        14 => (Combination::Clear, left, right),
        15 => return Action::Invert(right),
        _ => return Action::Unknown,
    };
    Action::Combine { kind, left, right }
}

fn multiply(word: u32) -> Action {
    let factors = |plus| Action::Multiply {
        left: field(word, 0),
        right: field(word, 8),
        plus,
        halves: false,
    };
    match word >> 21 & 7 {
        0 => factors(None),
        1 => factors(Some(field(word, 12))),
        _ => Action::Unknown,
    }
}

fn miscellaneous(word: u32) -> (bool, Action) {
    let low_halves = !flag(word, 5) && !flag(word, 6);
    match (word >> 4 & 0xF, word >> 21 & 3) {
        (0, 1 | 3) => (true, Action::Unknown),
        (1, 3) => (false, Action::CountZeros),
        (8, kind @ (0 | 3)) if low_halves => {
            let action = Action::Multiply {
                left: field(word, 0),
                right: field(word, 8),
                plus: (kind == 0).then(|| field(word, 12)),
                halves: true,
            };
            (false, action)
        }
        _ => (false, Action::Unknown),
    }
}

fn swap(word: u32) -> Action {
    Action::Transfer(Transfer {
        access: Access::Load,
        swaps: true,
        base: field(word, 16),
        start: Start::Offset(0),
        registers: 1 << field(word, 12),
        width: if flag(word, 22) { 1 } else { 4 },
        signed: false,
        writes_back: None,
        block: false,
    })
}

fn transfer(word: u32, instruction: &Instruction) -> Action {
    let Effect::Memory {
        access,
        base,
        offset,
        index,
        width,
        writeback,
        ..
    } = instruction.effect
    else {
        return Action::Unknown;
    };
    let group = word >> 25 & 7;
    let (block, small) = (group == 4, group == 0);
    let moved = index.map(|register| Start::Index {
        register,
        shift: if small { Shift::None } else { shift(word) },
        down: !flag(word, 23),
    });
    let start = match offset {
        Some(offset) => Start::Offset(offset),
        None => moved.unwrap_or(Start::Offset(0)),
    };
    let [low, high, ..] = word.to_le_bytes();
    let single = 1 << field(word, 12);
    Action::Transfer(Transfer {
        access,
        swaps: false,
        base,
        start,
        registers: match (block, width) {
            (true, _) => u16::from_le_bytes([low, high]),
            (false, 8) => single | single << 1,
            _ => single,
        },
        width,
        signed: small && flag(word, 20) && flag(word, 6),
        writes_back: match writeback {
            Writeback::None => None,
            Writeback::By(amount) => Some(Start::Offset(amount)),
            Writeback::Unknown => moved,
        },
        block,
    })
}
