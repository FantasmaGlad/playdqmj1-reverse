pub const PUSH: u32 = 0xE92D_4008;
pub const POP: u32 = 0xE8BD_8008;
pub const RETURN: u32 = 0xE12F_FF1E;
pub const CLEAR_R0: u32 = 0xE3A0_0000;
pub const CLEAR_R4: u32 = 0xE3A0_4000;
pub const LOAD_R1_FROM_R0: u32 = 0xE590_1000;
pub const STORE_R1_AT_R0: u32 = 0xE580_1000;
pub const JUMP_R12: u32 = 0xE12F_FF1C;
pub const JUMP_R1: u32 = 0xE12F_FF11;
pub const CALL_R1: u32 = 0xE12F_FF31;
pub const LOAD_R0_FROM_R1: u32 = 0xE591_0000;
pub const STORE_R0_AT_R1: u32 = 0xE581_0000;
pub const STORE_R1_AT_R2: u32 = 0xE582_1000;
pub const LINK_HERE: u32 = 0xE1A0_E00F;
pub const TABLE_LOWER_OR_SAME: u32 = 0x908F_F100;
pub const TABLE_POSITIVE: u32 = 0x508F_F100;

fn distance(from: u32, to: u32) -> u32 {
    (to.wrapping_sub(from).wrapping_sub(8) >> 2) & 0x00FF_FFFF
}

pub fn call(from: u32, to: u32) -> u32 {
    0xEB00_0000 | distance(from, to)
}

pub fn call_thumb(from: u32, to: u32) -> u32 {
    0xFA00_0000 | distance(from, to) | (to & 2) << 23
}

pub fn jump(from: u32, to: u32) -> u32 {
    0xEA00_0000 | distance(from, to)
}

pub fn jump_if_equal(from: u32, to: u32) -> u32 {
    0x0A00_0000 | distance(from, to)
}

pub fn call_if_not_equal(from: u32, to: u32) -> u32 {
    0x1B00_0000 | distance(from, to)
}

pub fn jump_if_not_equal(from: u32, to: u32) -> u32 {
    0x1A00_0000 | distance(from, to)
}

pub fn literal_if_equal(register: u32, from: u32, at: u32) -> u32 {
    literal(register, from, at) & 0x0FFF_FFFF
}

pub fn literal(register: u32, from: u32, at: u32) -> u32 {
    0xE59F_0000 | register << 12 | (at - from - 8)
}

pub fn compare_r0(value: u32) -> u32 {
    0xE350_0000 | value
}

pub fn bytes(words: &[u32]) -> Vec<u8> {
    words.iter().flat_map(|word| word.to_le_bytes()).collect()
}

pub fn halves(halves: &[u16]) -> Vec<u8> {
    halves.iter().flat_map(|half| half.to_le_bytes()).collect()
}
