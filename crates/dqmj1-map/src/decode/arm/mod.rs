mod transfer;

use super::{
    Effect, Flow, Instruction, LINK, Mode, PROGRAM, SYSTEM_CALL_READS, SYSTEM_CALL_WRITES, bit,
    field, signed,
};
use transfer::{block_transfer, coprocessor_transfer, small_transfer, transfer};

const SIZE: u32 = 4;
const PIPELINE: u32 = 8;
const ALWAYS: u32 = 14;
const UNCONDITIONAL: u32 = 15;
const DEBUG_COPROCESSOR: u32 = 14;
const SYSTEM_COPROCESSOR: u32 = 15;

const fn plain() -> Instruction {
    Instruction::plain(SIZE)
}

const fn invalid() -> Instruction {
    Instruction::invalid(SIZE)
}

const fn flag(word: u32, position: u32) -> bool {
    word >> position & 1 == 1
}

const fn branch_target(word: u32, address: u32) -> u32 {
    address
        .wrapping_add(PIPELINE)
        .wrapping_add_signed(signed(word & 0x00FF_FFFF, 24) << 2)
}

pub fn decode(word: u32, address: u32) -> Instruction {
    let condition = word >> 28;
    if condition == UNCONDITIONAL {
        return unconditional(word, address);
    }
    let mut instruction = match word >> 25 & 7 {
        6 | 7 if !is_present(word) => invalid(),
        0 => register_group(word, address),
        1 => immediate_group(word, address),
        3 if flag(word, 4) => invalid(),
        2 | 3 => transfer(word, address),
        4 => block_transfer(word),
        5 => branch(word, address),
        6 => coprocessor_transfer(word),
        _ => coprocessor(word),
    };
    instruction.conditional = condition != ALWAYS && instruction.is_valid();
    instruction
}

fn unconditional(word: u32, address: u32) -> Instruction {
    match word >> 25 & 7 {
        5 => {
            let half = (word >> 24 & 1) << 1;
            let target = branch_target(word, address).wrapping_add(half);
            let flow = Flow::Call {
                target,
                mode: Mode::Thumb,
            };
            Instruction::with_flow(SIZE, flow).touching(0, bit(LINK))
        }
        2 | 3 if word & 0x0D70_F000 == 0x0550_F000 && word & 0x0200_0010 != 0x0200_0010 => {
            let mut reads = bit(field(word, 16));
            if flag(word, 25) {
                reads |= bit(field(word, 0));
            }
            plain().touching(reads, 0)
        }
        6 | 7 if !is_present(word) => invalid(),
        6 if word & 0x0FE0_0000 != 0x0C40_0000 && word & 0x0FE0_0000 != 0x0C00_0000 => {
            coprocessor_transfer(word)
        }
        7 if !flag(word, 24) => coprocessor(word),
        _ => invalid(),
    }
}

const fn is_present(word: u32) -> bool {
    let software_interrupt = word >> 24 & 0xF == 0xF;
    let coprocessor = word >> 8 & 0xF;
    software_interrupt || coprocessor == DEBUG_COPROCESSOR || coprocessor == SYSTEM_COPROCESSOR
}

fn branch(word: u32, address: u32) -> Instruction {
    let target = branch_target(word, address);
    if flag(word, 24) {
        let flow = Flow::Call {
            target,
            mode: Mode::Arm,
        };
        return Instruction::with_flow(SIZE, flow).touching(0, bit(LINK));
    }
    Instruction::with_flow(SIZE, Flow::Jump { target })
}

fn register_group(word: u32, address: u32) -> Instruction {
    if word & 0x90 == 0x90 {
        return if word & 0x60 == 0 {
            multiply(word)
        } else {
            small_transfer(word, address)
        };
    }
    if word & 0x0190_0000 == 0x0100_0000 {
        return miscellaneous(word);
    }
    let mut reads = bit(field(word, 0));
    if flag(word, 4) {
        reads |= bit(field(word, 8));
    }
    data_processing(word, address, reads, None)
}

fn immediate_group(word: u32, address: u32) -> Instruction {
    if word & 0x0190_0000 == 0x0100_0000 {
        let to_status = flag(word, 21) && word & 0xF000 == 0xF000;
        return if to_status { plain() } else { invalid() };
    }
    let value = (word & 0xFF).rotate_right((word >> 8 & 0xF) * 2);
    data_processing(word, address, 0, Some(value))
}

fn multiply(word: u32) -> Instruction {
    let (high, low, right, left) = (
        field(word, 16),
        field(word, 12),
        field(word, 8),
        field(word, 0),
    );
    let factors = bit(right) | bit(left);
    match word >> 20 & 0x1F {
        0x00 | 0x01 if low == 0 => plain().touching(factors, bit(high)),
        0x02 | 0x03 => accumulating(factors, high, low),
        0x08 | 0x09 | 0x0C | 0x0D => plain().touching(factors, bit(high) | bit(low)),
        0x0A | 0x0B | 0x0E | 0x0F => {
            let both = bit(high) | bit(low);
            plain().touching(factors | both, both)
        }
        0x10 | 0x14 if right == 0 => plain().touching(bit(high) | bit(left), bit(low)),
        _ => invalid(),
    }
}

fn accumulating(factors: u16, register: u8, base: u8) -> Instruction {
    let other = None;
    plain()
        .touching(factors | bit(base), bit(register))
        .causing(Effect::Within {
            register,
            base,
            other,
        })
}

fn miscellaneous(word: u32) -> Instruction {
    let register = field(word, 0);
    match (word >> 4 & 0xF, word >> 21 & 3) {
        (0, 0 | 2) if word & 0x000F_0FFF == 0x000F_0000 => {
            plain().touching(0, bit(field(word, 12)))
        }
        (0, 1 | 3) if word & 0xFFF0 == 0xF000 => plain().touching(bit(register), 0),
        (1, 1) if word & 0x000F_FF00 == 0x000F_FF00 => {
            let flow = if register == LINK {
                Flow::Return
            } else {
                Flow::JumpRegister { register }
            };
            Instruction::with_flow(SIZE, flow).touching(bit(register), 0)
        }
        (1, 3) if word & 0x000F_0F00 == 0x000F_0F00 => {
            plain().touching(bit(register), bit(field(word, 12)))
        }
        (3, 1) if word & 0x000F_FF00 == 0x000F_FF00 => {
            Instruction::with_flow(SIZE, Flow::CallRegister { register })
                .touching(bit(register), bit(LINK))
        }
        (5, _) if word & 0x0F00 == 0 => {
            let reads = bit(register) | bit(field(word, 16));
            plain().touching(reads, bit(field(word, 12)))
        }
        (7, 1) => plain(),
        (8 | 10 | 12 | 14, kind) => signed_multiply(word, kind),
        _ => invalid(),
    }
}

fn signed_multiply(word: u32, kind: u32) -> Instruction {
    let (high, low) = (field(word, 16), field(word, 12));
    let factors = bit(field(word, 8)) | bit(field(word, 0));
    match kind {
        0 => accumulating(factors, high, low),
        1 if !flag(word, 5) => accumulating(factors, high, low),
        1 | 3 if low == 0 => plain().touching(factors, bit(high)),
        2 => {
            let both = bit(high) | bit(low);
            plain().touching(factors | both, both)
        }
        _ => invalid(),
    }
}

fn data_processing(word: u32, address: u32, operand: u16, value: Option<u32>) -> Instruction {
    let operation = word >> 21 & 0xF;
    let (left, result) = (field(word, 16), field(word, 12));
    let compares = matches!(operation, 8..=11);
    let copies = matches!(operation, 13 | 15);
    if (compares && result != 0 && result != PROGRAM) || (copies && left != 0) {
        return invalid();
    }
    let reads = if copies { operand } else { operand | bit(left) };
    if compares {
        let effect = match (operation, value) {
            (10, Some(value)) => Effect::Compare {
                register: left,
                value,
            },
            _ => Effect::None,
        };
        return plain().touching(reads, 0).causing(effect);
    }
    if result == PROGRAM {
        return program_write(word, operation, left, value).touching(reads, bit(PROGRAM));
    }
    let effect = computed(word, operation, address, value);
    plain().touching(reads, bit(result)).causing(effect)
}

fn computed(word: u32, operation: u32, address: u32, value: Option<u32>) -> Effect {
    let (base, register) = (field(word, 16), field(word, 12));
    let here = address.wrapping_add(PIPELINE);
    match (operation, value) {
        (13, Some(value)) => Effect::Constant { register, value },
        (15, Some(value)) => Effect::Constant {
            register,
            value: !value,
        },
        (13, None) if word & 0xFF0 == 0 => Effect::Copy {
            register,
            source: field(word, 0),
        },
        (4, Some(value)) if base == PROGRAM => Effect::Constant {
            register,
            value: here.wrapping_add(value),
        },
        (2, Some(value)) if base == PROGRAM => Effect::Constant {
            register,
            value: here.wrapping_sub(value),
        },
        (4, Some(value)) => Effect::Offset {
            register,
            base,
            amount: value.cast_signed(),
        },
        (2, Some(value)) => Effect::Offset {
            register,
            base,
            amount: value.cast_signed().wrapping_neg(),
        },
        _ => derived(word, operation, register, base),
    }
}

fn derived(word: u32, operation: u32, register: u8, base: u8) -> Effect {
    let is_register = !flag(word, 25);
    let whole = (is_register && word & 0xFF0 == 0).then(|| field(word, 0));
    match (operation, whole) {
        (2, Some(less)) => Effect::Difference {
            register,
            base,
            less,
        },
        (3, Some(from)) => Effect::Difference {
            register,
            base: from,
            less: base,
        },
        (4, Some(right)) => Effect::Sum {
            register,
            left: base,
            right,
        },
        (12, other) => Effect::Within {
            register,
            base,
            other,
        },
        (2 | 4 | 14, _) => Effect::Within {
            register,
            base,
            other: None,
        },
        _ => Effect::None,
    }
}

fn program_write(word: u32, operation: u32, left: u8, value: Option<u32>) -> Instruction {
    let source = field(word, 0);
    let flow = match (operation, value) {
        (4, None) if left == PROGRAM && word & 0xFF0 == 0x100 && !flag(word, 20) => {
            Flow::Table { index: source }
        }
        (13, None) if word & 0xFF0 == 0 && source == LINK => Flow::Return,
        (13, None) if word & 0xFF0 == 0 => Flow::JumpRegister { register: source },
        (2, Some(_)) if left == LINK && flag(word, 20) => Flow::Return,
        _ => Flow::JumpLoaded,
    };
    Instruction::with_flow(SIZE, flow)
}

fn coprocessor(word: u32) -> Instruction {
    if flag(word, 24) {
        return plain()
            .touching(SYSTEM_CALL_READS, SYSTEM_CALL_WRITES)
            .causing(Effect::SystemCall);
    }
    if !flag(word, 4) {
        return plain();
    }
    let register = field(word, 12);
    if !flag(word, 20) {
        return plain()
            .touching(bit(register), 0)
            .causing(Effect::Coprocessor);
    }
    let written = if register == PROGRAM {
        0
    } else {
        bit(register)
    };
    plain().touching(0, written)
}
