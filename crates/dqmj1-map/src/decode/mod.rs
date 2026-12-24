mod arm;
mod semantics;
mod thumb;

pub use semantics::{
    ALWAYS, Action, Combination, Operand, Semantics, Shift, Start, Transfer, semantics,
};

pub const STACK: u8 = 13;
pub const LINK: u8 = 14;
pub const PROGRAM: u8 = 15;
const SYSTEM_CALL_READS: u16 = 0b1111;
const SYSTEM_CALL_WRITES: u16 = 0b1011;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Mode {
    Arm,
    Thumb,
}

impl Mode {
    pub const fn name(self) -> &'static str {
        match self {
            Self::Arm => "arm",
            Self::Thumb => "thumb",
        }
    }

    pub const fn alignment(self) -> u32 {
        match self {
            Self::Arm => 4,
            Self::Thumb => 2,
        }
    }

    pub const fn of_pointer(pointer: u32) -> (u32, Self) {
        if pointer & 1 == 0 {
            (pointer, Self::Arm)
        } else {
            (pointer & !1, Self::Thumb)
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flow {
    Next,
    Jump { target: u32 },
    Call { target: u32, mode: Mode },
    JumpRegister { register: u8 },
    CallRegister { register: u8 },
    JumpLoaded,
    Table { index: u8 },
    Return,
    Invalid,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Access {
    Load,
    Store,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Writeback {
    None,
    By(i32),
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Effect {
    None,
    Coprocessor,
    SystemCall,
    Constant {
        register: u8,
        value: u32,
    },
    Copy {
        register: u8,
        source: u8,
    },
    Offset {
        register: u8,
        base: u8,
        amount: i32,
    },
    Sum {
        register: u8,
        left: u8,
        right: u8,
    },
    Difference {
        register: u8,
        base: u8,
        less: u8,
    },
    Within {
        register: u8,
        base: u8,
        other: Option<u8>,
    },
    Compare {
        register: u8,
        value: u32,
    },
    Literal {
        register: u8,
        address: u32,
        width: u8,
    },
    Memory {
        access: Access,
        base: u8,
        offset: Option<i32>,
        index: Option<u8>,
        stored: u16,
        width: u8,
        writeback: Writeback,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Instruction {
    pub size: u32,
    pub conditional: bool,
    pub flow: Flow,
    pub effect: Effect,
    pub reads: u16,
    pub writes: u16,
}

impl Instruction {
    const fn plain(size: u32) -> Self {
        Self {
            size,
            conditional: false,
            flow: Flow::Next,
            effect: Effect::None,
            reads: 0,
            writes: 0,
        }
    }

    const fn invalid(size: u32) -> Self {
        Self {
            flow: Flow::Invalid,
            ..Self::plain(size)
        }
    }

    const fn with_flow(size: u32, flow: Flow) -> Self {
        Self {
            flow,
            ..Self::plain(size)
        }
    }

    const fn touching(mut self, reads: u16, writes: u16) -> Self {
        self.reads = reads;
        self.writes = writes;
        self
    }

    const fn causing(mut self, effect: Effect) -> Self {
        self.effect = effect;
        self
    }

    pub const fn is_valid(&self) -> bool {
        !matches!(self.flow, Flow::Invalid)
    }

    pub const fn is_call(&self) -> bool {
        matches!(self.flow, Flow::Call { .. } | Flow::CallRegister { .. })
    }

    pub const fn stores_on_stack(&self) -> bool {
        matches!(
            self.effect,
            Effect::Memory {
                access: Access::Store,
                base: STACK,
                ..
            }
        )
    }

    pub const fn lowers_stack(&self) -> bool {
        matches!(
            self.effect,
            Effect::Offset {
                register: STACK,
                amount: ..0,
                ..
            }
        )
    }

    pub const fn unstacks(&self) -> bool {
        let raises = matches!(
            self.effect,
            Effect::Offset {
                register: STACK,
                amount: 1..,
                ..
            }
        );
        let loads = matches!(
            self.effect,
            Effect::Memory {
                access: Access::Load,
                base: STACK,
                ..
            }
        );
        raises || (loads && self.writes & bit(STACK) != 0)
    }

    pub const fn stacks_link(&self) -> bool {
        self.stores_on_stack() && self.reads & bit(LINK) != 0
    }

    pub const fn continues(&self) -> bool {
        self.conditional
            || matches!(
                self.flow,
                Flow::Next | Flow::Call { .. } | Flow::CallRegister { .. }
            )
    }
}

pub const fn bit(register: u8) -> u16 {
    1 << register
}

const fn field(word: u32, shift: u32) -> u8 {
    (word >> shift & 0xF) as u8
}

const fn signed(value: u32, bits: u32) -> i32 {
    let unused = u32::BITS - bits;
    (value << unused).cast_signed() >> unused
}

const fn stored(access: Access, data: u16) -> u16 {
    match access {
        Access::Load => 0,
        Access::Store => data,
    }
}

const fn moved(amount: u32, up: bool) -> i32 {
    let amount = amount.cast_signed();
    if up { amount } else { -amount }
}

pub fn decode(mode: Mode, bytes: &[u8], address: u32) -> Instruction {
    match (mode, bytes) {
        (Mode::Arm, &[a, b, c, d, ..]) => arm::decode(u32::from_le_bytes([a, b, c, d]), address),
        (Mode::Thumb, &[a, b, ref rest @ ..]) => {
            let next = match *rest {
                [c, d, ..] => Some(u16::from_le_bytes([c, d])),
                _ => None,
            };
            thumb::decode(u16::from_le_bytes([a, b]), next, address)
        }
        _ => Instruction::invalid(mode.alignment()),
    }
}
