use super::{
    Access, Effect, Flow, Instruction, LINK, Mode, PROGRAM, STACK, SYSTEM_CALL_READS,
    SYSTEM_CALL_WRITES, Writeback, bit, signed, stored,
};

const SIZE: u32 = 2;
const PAIR: u32 = 4;
const PIPELINE: u32 = 4;

const fn plain() -> Instruction {
    Instruction::plain(SIZE)
}

const fn invalid() -> Instruction {
    Instruction::invalid(SIZE)
}

const fn low(half: u16, shift: u32) -> u8 {
    (half >> shift & 7) as u8
}

const fn byte(half: u16) -> u32 {
    (half & 0xFF) as u32
}

const fn flag(half: u16, position: u32) -> bool {
    half >> position & 1 == 1
}

pub fn decode(half: u16, next: Option<u16>, address: u32) -> Instruction {
    match half >> 12 {
        0 | 1 => shift_or_add(half),
        2 | 3 => immediate(half),
        4 if half >> 10 == 0b01_0000 => arithmetic(half),
        4 if half >> 10 == 0b01_0001 => high_registers(half),
        4 => literal(half, address),
        5 => register_transfer(half),
        6..=8 => offset_transfer(half),
        9 => stack_transfer(half),
        10 => relative_address(half, address),
        11 => stack_group(half),
        12 => block_transfer(half),
        13 => conditional_branch(half, address),
        14 if !flag(half, 11) => {
            let distance = signed(u32::from(half & 0x7FF), 11) << 1;
            let target = address.wrapping_add(PIPELINE).wrapping_add_signed(distance);
            Instruction::with_flow(SIZE, Flow::Jump { target })
        }
        15 if !flag(half, 11) => long_call(half, next, address),
        _ => invalid(),
    }
}

fn shift_or_add(half: u16) -> Instruction {
    let (register, source) = (low(half, 0), low(half, 3));
    if half >> 11 != 3 {
        let effect = if half >> 6 == 0 {
            Effect::Copy { register, source }
        } else {
            Effect::None
        };
        return plain().touching(bit(source), bit(register)).causing(effect);
    }
    let operand = low(half, 6);
    if !flag(half, 10) {
        let effect = if flag(half, 9) {
            Effect::Difference {
                register,
                base: source,
                less: operand,
            }
        } else {
            Effect::Sum {
                register,
                left: source,
                right: operand,
            }
        };
        let reads = bit(source) | bit(operand);
        return plain().touching(reads, bit(register)).causing(effect);
    }
    let amount = i32::from(operand);
    let effect = Effect::Offset {
        register,
        base: source,
        amount: if flag(half, 9) { -amount } else { amount },
    };
    plain().touching(bit(source), bit(register)).causing(effect)
}

fn immediate(half: u16) -> Instruction {
    let register = low(half, 8);
    let value = byte(half);
    let mask = bit(register);
    match half >> 11 & 3 {
        0 => plain()
            .touching(0, mask)
            .causing(Effect::Constant { register, value }),
        1 => plain()
            .touching(mask, 0)
            .causing(Effect::Compare { register, value }),
        operation => {
            let amount = value.cast_signed();
            plain().touching(mask, mask).causing(Effect::Offset {
                register,
                base: register,
                amount: if operation == 2 { amount } else { -amount },
            })
        }
    }
}

fn arithmetic(half: u16) -> Instruction {
    let (register, source) = (low(half, 0), low(half, 3));
    let both = bit(register) | bit(source);
    match half >> 6 & 0xF {
        8 | 10 | 11 => plain().touching(both, 0),
        9 | 15 => plain().touching(bit(source), bit(register)),
        operation => {
            let effect = match operation {
                12 => Some(source),
                14 => None,
                _ => return plain().touching(both, bit(register)),
            };
            plain()
                .touching(both, bit(register))
                .causing(Effect::Within {
                    register,
                    base: register,
                    other: effect,
                })
        }
    }
}

fn high_registers(half: u16) -> Instruction {
    let register = low(half, 0) | u8::from(flag(half, 7)) << 3;
    let source = low(half, 3) | u8::from(flag(half, 6)) << 3;
    match half >> 8 & 3 {
        0 if register == PROGRAM => {
            Instruction::with_flow(SIZE, Flow::Table { index: source }).touching(bit(source), 0)
        }
        0 => plain()
            .touching(bit(register) | bit(source), bit(register))
            .causing(Effect::Sum {
                register,
                left: register,
                right: source,
            }),
        1 => plain().touching(bit(register) | bit(source), 0),
        2 if register == PROGRAM && source == LINK => {
            Instruction::with_flow(SIZE, Flow::Return).touching(bit(source), 0)
        }
        2 if register == PROGRAM => {
            Instruction::with_flow(SIZE, Flow::JumpRegister { register: source })
                .touching(bit(source), 0)
        }
        2 => plain()
            .touching(bit(source), bit(register))
            .causing(Effect::Copy { register, source }),
        _ => exchange(half, source),
    }
}

fn exchange(half: u16, register: u8) -> Instruction {
    if half & 7 != 0 {
        return invalid();
    }
    let read = bit(register);
    if flag(half, 7) {
        return Instruction::with_flow(SIZE, Flow::CallRegister { register })
            .touching(read, bit(LINK));
    }
    let flow = if register == LINK {
        Flow::Return
    } else {
        Flow::JumpRegister { register }
    };
    Instruction::with_flow(SIZE, flow).touching(read, 0)
}

fn literal(half: u16, address: u32) -> Instruction {
    let register = low(half, 8);
    let here = address.wrapping_add(PIPELINE) & !3;
    plain()
        .touching(bit(PROGRAM), bit(register))
        .causing(Effect::Literal {
            register,
            address: here.wrapping_add(byte(half) << 2),
            width: 4,
        })
}

fn transfer(access: Access, base: u8, offset: Option<i32>, width: u8, data: u16) -> Instruction {
    let instruction = match access {
        Access::Load => plain().touching(bit(base), data),
        Access::Store => plain().touching(bit(base) | data, 0),
    };
    instruction.causing(Effect::Memory {
        access,
        base,
        offset,
        index: None,
        stored: stored(access, data),
        width,
        writeback: Writeback::None,
    })
}

fn register_transfer(half: u16) -> Instruction {
    let (access, width) = match half >> 9 & 7 {
        0 => (Access::Store, 4),
        1 => (Access::Store, 2),
        2 => (Access::Store, 1),
        4 => (Access::Load, 4),
        5 | 7 => (Access::Load, 2),
        _ => (Access::Load, 1),
    };
    let (base, index, data) = (low(half, 3), low(half, 6), bit(low(half, 0)));
    let mut instruction = transfer(access, base, None, width, data);
    instruction.reads |= bit(index);
    instruction.causing(Effect::Memory {
        access,
        base,
        offset: None,
        index: Some(index),
        stored: stored(access, data),
        width,
        writeback: Writeback::None,
    })
}

const fn direction(half: u16) -> Access {
    if flag(half, 11) {
        Access::Load
    } else {
        Access::Store
    }
}

fn offset_transfer(half: u16) -> Instruction {
    let width: u8 = match half >> 12 {
        6 => 4,
        7 => 1,
        _ => 2,
    };
    let offset = i32::from(half >> 6 & 0x1F) * i32::from(width);
    transfer(
        direction(half),
        low(half, 3),
        Some(offset),
        width,
        bit(low(half, 0)),
    )
}

fn stack_transfer(half: u16) -> Instruction {
    let offset = i32::from(half & 0xFF) << 2;
    transfer(direction(half), STACK, Some(offset), 4, bit(low(half, 8)))
}

fn relative_address(half: u16, address: u32) -> Instruction {
    let register = low(half, 8);
    let amount = byte(half) << 2;
    if flag(half, 11) {
        return plain()
            .touching(bit(STACK), bit(register))
            .causing(Effect::Offset {
                register,
                base: STACK,
                amount: amount.cast_signed(),
            });
    }
    let here = address.wrapping_add(PIPELINE) & !3;
    plain()
        .touching(bit(PROGRAM), bit(register))
        .causing(Effect::Constant {
            register,
            value: here.wrapping_add(amount),
        })
}

fn stack_group(half: u16) -> Instruction {
    let stack = bit(STACK);
    let list = half & 0xFF;
    let extra = flag(half, 8);
    match half >> 8 & 0xF {
        0 => plain().touching(stack, stack),
        4 | 5 if list != 0 || extra => {
            let saved = if extra { bit(LINK) } else { 0 };
            transfer(Access::Store, STACK, None, 4, list | saved)
                .touching(stack | list | saved, stack)
        }
        12 | 13 if list != 0 || extra => {
            let (flow, loaded) = if extra {
                (Flow::Return, bit(PROGRAM))
            } else {
                (Flow::Next, 0)
            };
            let mut instruction = transfer(Access::Load, STACK, Some(0), 4, stack | list | loaded);
            instruction.flow = flow;
            instruction
        }
        14 => plain(),
        _ => invalid(),
    }
}

fn block_transfer(half: u16) -> Instruction {
    let (base, list) = (low(half, 8), half & 0xFF);
    if list == 0 {
        return invalid();
    }
    let access = direction(half);
    let mut instruction = transfer(access, base, Some(0), 4, list);
    instruction.writes |= bit(base);
    let is_loaded = matches!(access, Access::Load) && list & bit(base) != 0;
    if let Effect::Memory { writeback, .. } = &mut instruction.effect
        && !is_loaded
    {
        *writeback = Writeback::By(list.count_ones().cast_signed() * 4);
    }
    instruction
}

fn conditional_branch(half: u16, address: u32) -> Instruction {
    match half >> 8 & 0xF {
        14 => invalid(),
        15 => plain()
            .touching(SYSTEM_CALL_READS, SYSTEM_CALL_WRITES)
            .causing(Effect::SystemCall),
        _ => {
            let distance = signed(byte(half), 8) << 1;
            let target = address.wrapping_add(PIPELINE).wrapping_add_signed(distance);
            let mut instruction = Instruction::with_flow(SIZE, Flow::Jump { target });
            instruction.conditional = true;
            instruction
        }
    }
}

fn long_call(half: u16, next: Option<u16>, address: u32) -> Instruction {
    let Some(second) = next.filter(|second| second & 0xE800 == 0xE800) else {
        return invalid();
    };
    let high = signed(u32::from(half & 0x7FF), 11) << 12;
    let target = address
        .wrapping_add(PIPELINE)
        .wrapping_add_signed(high)
        .wrapping_add(u32::from(second & 0x7FF) << 1);
    let flow = if flag(second, 12) {
        Flow::Call {
            target,
            mode: Mode::Thumb,
        }
    } else if second & 1 == 0 {
        Flow::Call {
            target: target & !3,
            mode: Mode::Arm,
        }
    } else {
        return invalid();
    };
    Instruction::with_flow(PAIR, flow).touching(0, bit(LINK))
}
