use super::super::{
    Access, Effect, Flow, Instruction, LINK, PROGRAM, STACK, Writeback, bit, field, moved, stored,
};
use super::{PIPELINE, SIZE, flag, invalid, plain};

pub fn transfer(word: u32, address: u32) -> Instruction {
    let by_register = flag(word, 25);
    let amount = (!by_register).then_some(word & 0xFFF);
    let access = if flag(word, 20) {
        Access::Load
    } else {
        Access::Store
    };
    let width = if flag(word, 22) { 1 } else { 4 };
    let index = by_register.then(|| field(word, 0));
    memory(word, address, access, width, amount, index)
}

pub fn small_transfer(word: u32, address: u32) -> Instruction {
    let immediate = flag(word, 22);
    let amount = immediate.then_some((word >> 4 & 0xF0) | (word & 0xF));
    if !immediate && word & 0xF00 != 0 {
        return invalid();
    }
    let index = (!immediate).then(|| field(word, 0));
    let (access, width) = match (flag(word, 20), word >> 5 & 3) {
        (true, 2) => (Access::Load, 1),
        (true, _) => (Access::Load, 2),
        (false, 1) => (Access::Store, 2),
        (false, kind) => {
            if flag(word, 12) || field(word, 12) == LINK {
                return invalid();
            }
            let access = if kind == 2 {
                Access::Load
            } else {
                Access::Store
            };
            (access, 8)
        }
    };
    if !flag(word, 24) && flag(word, 21) {
        return invalid();
    }
    memory(word, address, access, width, amount, index)
}

fn memory(
    word: u32,
    address: u32,
    access: Access,
    width: u8,
    amount: Option<u32>,
    index: Option<u8>,
) -> Instruction {
    let (base, register) = (field(word, 16), field(word, 12));
    let (before, up) = (flag(word, 24), flag(word, 23));
    let written_back = !before || flag(word, 21);
    let data = bit(register) | if width == 8 { bit(register + 1) } else { 0 };
    let jumps = matches!(access, Access::Load) && register == PROGRAM;
    if (written_back && base == PROGRAM) || (jumps && width != 4) {
        return invalid();
    }
    let moved = amount.map(|amount| moved(amount, up));
    let offset = if before { moved } else { Some(0) };
    let kept = if written_back { bit(base) } else { 0 };
    let place = bit(base) | index.map_or(0, bit);
    let (stored, loaded) = (stored(access, data), loaded(access, data));
    let effect = if let (PROGRAM, Some(offset), Access::Load) = (base, offset, access) {
        let address = address.wrapping_add(PIPELINE).wrapping_add_signed(offset);
        Effect::Literal {
            register,
            address,
            width,
        }
    } else {
        Effect::Memory {
            access,
            base,
            offset,
            index,
            stored,
            width,
            writeback: writeback(kept & !loaded, moved),
        }
    };
    let flow = match base {
        _ if !jumps => Flow::Next,
        STACK => Flow::Return,
        _ => Flow::JumpLoaded,
    };
    Instruction::with_flow(SIZE, flow)
        .touching(place | stored, kept | loaded)
        .causing(effect)
}

const fn loaded(access: Access, data: u16) -> u16 {
    match access {
        Access::Load => data,
        Access::Store => 0,
    }
}

fn writeback(kept: u16, moved: Option<i32>) -> Writeback {
    match moved {
        _ if kept == 0 => Writeback::None,
        Some(amount) => Writeback::By(amount),
        None => Writeback::Unknown,
    }
}

pub fn block_transfer(word: u32) -> Instruction {
    let base = field(word, 16);
    let [low, high, ..] = word.to_le_bytes();
    let list = u16::from_le_bytes([low, high]);
    if list == 0 || base == PROGRAM {
        return invalid();
    }
    let bytes = list.count_ones() * 4;
    let offset = match (flag(word, 24), flag(word, 23)) {
        (false, true) => 0,
        (true, true) => 4,
        (false, false) => 4 - bytes.cast_signed(),
        (true, false) => -bytes.cast_signed(),
    };
    let kept = if flag(word, 21) { bit(base) } else { 0 };
    let loads = flag(word, 20);
    let up = flag(word, 23);
    let (access, reads, writes) = if loads {
        (Access::Load, bit(base), list | kept)
    } else {
        (Access::Store, bit(base) | list, kept)
    };
    let flow = if loads && list & bit(PROGRAM) != 0 {
        Flow::Return
    } else {
        Flow::Next
    };
    let effect = Effect::Memory {
        access,
        base,
        offset: Some(offset),
        index: None,
        stored: stored(access, list),
        width: 4,
        writeback: writeback(kept & !loaded(access, list), Some(moved(bytes, up))),
    };
    Instruction::with_flow(SIZE, flow)
        .touching(reads, writes)
        .causing(effect)
}

pub fn coprocessor_transfer(word: u32) -> Instruction {
    let base = field(word, 16);
    if word & 0x01E0_0000 == 0x0040_0000 {
        let pair = bit(field(word, 12)) | bit(base);
        return if flag(word, 20) {
            plain().touching(0, pair)
        } else {
            plain().touching(pair, 0)
        };
    }
    if word & 0x01E0_0000 == 0 {
        return invalid();
    }
    let kept = if flag(word, 21) { bit(base) } else { 0 };
    plain().touching(bit(base), kept)
}
