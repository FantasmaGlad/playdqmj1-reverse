mod arm;
mod thumb;

use super::{Access, Instruction, Mode};

pub const ALWAYS: u8 = 14;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Shift {
    None,
    Left(u32),
    Right(u32),
    Arithmetic(u32),
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Operand {
    Constant(u32),
    Register { register: u8, shift: Shift },
}

impl Operand {
    pub const fn plain(register: u8) -> Self {
        Self::Register {
            register,
            shift: Shift::None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Combination {
    Add,
    Subtract,
    And,
    Or,
    ExclusiveOr,
    Clear,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Start {
    Offset(i32),
    Index {
        register: u8,
        shift: Shift,
        down: bool,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Transfer {
    pub access: Access,
    pub swaps: bool,
    pub base: u8,
    pub start: Start,
    pub registers: u16,
    pub width: u8,
    pub signed: bool,
    pub writes_back: Option<Start>,
    pub block: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    Unknown,
    Move(Operand),
    Invert(Operand),
    Combine {
        kind: Combination,
        left: Operand,
        right: Operand,
    },
    Multiply {
        left: u8,
        right: u8,
        plus: Option<u8>,
        halves: bool,
    },
    CountZeros,
    Transfer(Transfer),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Semantics {
    pub condition: u8,
    pub changes_flags: bool,
    pub action: Action,
}

pub fn semantics(mode: Mode, bytes: &[u8], instruction: &Instruction) -> Semantics {
    match (mode, bytes) {
        (Mode::Arm, &[a, b, c, d, ..]) => {
            arm::semantics(u32::from_le_bytes([a, b, c, d]), instruction)
        }
        (Mode::Thumb, &[a, b, ..]) => thumb::semantics(u16::from_le_bytes([a, b]), instruction),
        _ => Semantics {
            condition: ALWAYS,
            changes_flags: true,
            action: Action::Unknown,
        },
    }
}
