use playdqmj1_core::nds::nds_crc16;

use crate::support::{TestResult, bytes};

pub const ARM9: u32 = 0x0200_0000;
pub const ENTRY: u32 = ARM9 + 0x800;
pub const OVERLAY: u32 = 0x0210_0000;
pub const ITCM: u32 = 0x01FF_8000;
pub const DTCM: u32 = 0x027E_0000;
const ARM7: u32 = 0x0238_0000;
const WRAM: u32 = 0x037F_8000;
const HEADER_BYTES: usize = 0x4000;
const BANNER_BYTES: usize = 0x840;
const CAPACITY: usize = 0x20000;

pub const PUSH: u32 = 0xE92D_4008;
pub const POP: u32 = 0xE8BD_8008;
pub const RETURN: u32 = 0xE12F_FF1E;
pub const LOAD_R0_FROM_R0: u32 = 0xE590_0000;
pub const CLEAR_R0: u32 = 0xE3A0_0000;
pub const NOTHING: u32 = 0xE1A0_0000;
pub const COMPARE_R0: u32 = 0xE350_0000;

fn distance(from: u32, to: u32) -> u32 {
    (to.wrapping_sub(from).wrapping_sub(8) >> 2) & 0x00FF_FFFF
}

pub fn call(from: u32, to: u32) -> u32 {
    0xEB00_0000 | distance(from, to)
}

pub fn jump(from: u32, to: u32) -> u32 {
    0xEA00_0000 | distance(from, to)
}

pub fn jump_if_equal(from: u32, to: u32) -> u32 {
    0x0A00_0000 | distance(from, to)
}

pub fn literal(from: u32, at: u32) -> u32 {
    let here = from + 8;
    if at < here {
        0xE51F_0000 | (here - at)
    } else {
        0xE59F_0000 | (at - here)
    }
}

pub struct Rom {
    pub arm9: Vec<u32>,
    pub overlays: [Vec<u32>; 3],
    pub initializers: [(u32, u32); 3],
    pub itcm: Vec<u32>,
    pub filler: u8,
    pub footer: u32,
}

fn program(base: u32, resident: &[u32], copies: &[(u32, &[u32])]) -> TestResult<(Vec<u8>, u32)> {
    let parameters = u32::try_from(resident.len() * 4)?;
    let start = base + parameters + 24;
    let held: usize = copies.iter().map(|(_, words)| words.len()).sum();
    let list = start + u32::try_from(held * 4)?;
    let end = list + u32::try_from(copies.len() * 12)?;
    let mut words = resident.to_vec();
    words.extend([list, end, start, start, start + 0x100, 0]);
    words.extend(copies.iter().flat_map(|(_, words)| words.to_vec()));
    for (address, copy) in copies {
        words.extend([*address, u32::try_from(copy.len() * 4)?, 0]);
    }
    Ok((bytes(&words), parameters))
}

struct Image(Vec<u8>);

impl Image {
    fn set(&mut self, field: usize, value: u32) {
        self.0[field..field + 4].copy_from_slice(&value.to_le_bytes());
    }

    fn put(&mut self, data: &[u8], filler: u8) -> TestResult<u32> {
        self.0.resize(self.0.len().next_multiple_of(0x200), filler);
        let start = u32::try_from(self.0.len())?;
        self.0.extend_from_slice(data);
        Ok(start)
    }

    fn section(&mut self, field: usize, data: &[u8], filler: u8) -> TestResult {
        let start = self.put(data, filler)?;
        self.set(field, start);
        Ok(())
    }
}

impl Rom {
    pub fn build(&self) -> TestResult<Vec<u8>> {
        let copies = [(ITCM, self.itcm.as_slice()), (DTCM, &[7, 8])];
        let (arm9, parameters) = program(ARM9, &self.arm9, &copies)?;
        let small = [PUSH, call(ARM7 + 4, WRAM), POP];
        let (arm7, _) = program(ARM7, &small, &[(WRAM, &[RETURN]), (DTCM, &[RETURN])])?;
        let mut rom = Image(vec![0; HEADER_BYTES]);
        rom.0[..9].copy_from_slice(b"DQM:JOKER");
        rom.0[0x0C..0x12].copy_from_slice(b"AJRPGD");
        for (field, value) in [
            (0x24, ENTRY),
            (0x70, ENTRY + 0x24),
            (0x28, ARM9),
            (0x2C, u32::try_from(arm9.len())?),
            (0x34, ARM7),
            (0x38, ARM7),
            (0x3C, u32::try_from(arm7.len())?),
            (0x84, u32::try_from(HEADER_BYTES)?),
        ] {
            rom.set(field, value);
        }
        let footer = bytes(&[self.footer, parameters, 0]);
        rom.section(0x20, &[arm9, footer].concat(), self.filler)?;
        let table = self.table()?;
        rom.section(0x50, &table, self.filler)?;
        rom.set(0x54, u32::try_from(table.len())?);
        rom.section(0x30, &arm7, self.filler)?;
        let names = [8, 0, 0, 0, 3, 0, 1, 0, 3, b'a', b'.', b'b', 0];
        rom.section(0x40, &names, self.filler)?;
        rom.set(0x44, u32::try_from(names.len())?);
        rom.section(0x48, &[0; 32], self.filler)?;
        rom.set(0x4C, 32);
        let allocations = rom.0.len() - 32;
        rom.section(0x68, &[0x5A; BANNER_BYTES], self.filler)?;
        let file = vec![0xA5; 0x333];
        let files = self.overlays.iter().map(|code| bytes(code)).chain([file]);
        for (index, file) in files.enumerate() {
            let start = rom.put(&file, self.filler)?;
            rom.set(allocations + index * 8, start);
            rom.set(
                allocations + index * 8 + 4,
                start + u32::try_from(file.len())?,
            );
        }
        rom.set(0x80, u32::try_from(rom.0.len())?);
        rom.0.resize(CAPACITY, 0xFF);
        for (start, end) in [(0x0C0, 0x15C), (0x000, 0x15E)] {
            let sum = nds_crc16(&rom.0[start..end]);
            rom.0[end..end + 2].copy_from_slice(&sum.to_le_bytes());
        }
        Ok(rom.0)
    }

    fn table(&self) -> TestResult<Vec<u8>> {
        let mut table = Vec::new();
        for ((index, code), (start, end)) in (0..).zip(&self.overlays).zip(self.initializers) {
            let size = u32::try_from(code.len() * 4)?;
            table.extend([index, OVERLAY, size, 16, start, end, index, 0]);
        }
        Ok(bytes(&table))
    }
}
