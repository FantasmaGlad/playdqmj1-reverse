use dqmj1_map::decode::Mode;

const PIPELINE: u32 = 8;
const REACH: i32 = 1 << 25;
const JUMP: u32 = 0xEA00_0000;
const LINKED: u32 = 0x0100_0000;
const EXCHANGE: u32 = 0xFA00_0000;
const LOAD_PROGRAM: u32 = 0xE51F_F004;
const THUMB_NOTHING: [u8; 2] = 0x46C0_u16.to_le_bytes();
const THUMB_TO_ARM: [u8; 2] = 0x4778_u16.to_le_bytes();

const fn distance(from: u32, to: u32) -> Option<u32> {
    let distance = to.wrapping_sub(from).wrapping_sub(PIPELINE);
    let signed = distance.cast_signed();
    if signed < -REACH || signed >= REACH {
        return None;
    }
    Some(distance)
}

pub fn retarget(word: u32, from: u32, pointer: u32) -> Option<u32> {
    let (to, mode) = Mode::of_pointer(pointer);
    let distance = distance(from, to)?;
    let condition = word & 0xF000_0000;
    let offset = distance >> 2 & 0x00FF_FFFF;
    let links = condition == 0xF000_0000 || word & LINKED != 0;
    match mode {
        Mode::Arm if to % 4 != 0 => None,
        Mode::Arm if condition == 0xF000_0000 => Some(JUMP | LINKED | offset),
        Mode::Arm => Some(word & 0xFF00_0000 | offset),
        Mode::Thumb if links && condition >= 0xE000_0000 => {
            Some(EXCHANGE | (distance & 2) << 23 | offset)
        }
        Mode::Thumb => None,
    }
}

pub fn arm_jump(from: u32, pointer: u32) -> Vec<u8> {
    if let Some(word) = retarget(JUMP, from, pointer) {
        return word.to_le_bytes().to_vec();
    }
    let words = [LOAD_PROGRAM, pointer];
    words.into_iter().flat_map(u32::to_le_bytes).collect()
}

pub fn hook(mode: Mode, address: u32, pointer: u32) -> Option<Vec<u8>> {
    if mode == Mode::Arm {
        return Some(arm_jump(address, pointer));
    }
    let mut code = Vec::new();
    if !address.is_multiple_of(4) {
        code.extend(THUMB_NOTHING);
    }
    code.extend(THUMB_TO_ARM);
    code.extend(THUMB_NOTHING);
    let from = address + u32::try_from(code.len()).ok()?;
    code.extend(arm_jump(from, pointer));
    Some(code)
}
