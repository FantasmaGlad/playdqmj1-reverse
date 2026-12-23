use playdqmj1_core::nds::nds_crc16;

use crate::assembly::{POP, PUSH, RETURN, bytes, call, literal};
use crate::support::TestResult;

const HEADER_BYTES: usize = 0x4000;
pub const ARM9: u32 = 0x0200_0000;
pub const ARM9_ENTRY: u32 = ARM9 + 0x800;
pub const ARM7: u32 = 0x0238_0000;
pub const OVERLAY: u32 = 0x0210_0000;
pub const ITCM: u32 = 0x01FF_8000;
pub const DTCM: u32 = 0x027E_0000;
pub const WRAM: u32 = 0x037F_8000;

pub struct OverlaySample {
    pub zeroed: u32,
    pub id: u32,
    pub code: Vec<u32>,
    pub announced: usize,
    pub flags: u32,
    pub initializers: (u32, u32),
}

pub struct RomSample {
    pub game_code: [u8; 4],
    pub arm9: Vec<u8>,
    pub arm9_entry: u32,
    pub arm7: Vec<u8>,
    pub overlays: Vec<OverlaySample>,
    pub file: Option<&'static str>,
}

pub fn processor(base: u32, resident: &[u32], copies: &[(u32, Vec<u32>, u32)]) -> Vec<u8> {
    let start = base + u32::try_from(resident.len() + 6).unwrap_or(0) * 4;
    let data: Vec<u32> = copies
        .iter()
        .flat_map(|(_, words, _)| words.clone())
        .collect();
    let list = start + u32::try_from(data.len()).unwrap_or(0) * 4;
    let end = list + u32::try_from(copies.len()).unwrap_or(0) * 12;
    let mut words = resident.to_vec();
    words.extend([list, end, start, start, start + 0x100, 0]);
    words.extend(data);
    for (address, code, zeroed) in copies {
        let size = u32::try_from(code.len()).unwrap_or(0) * 4;
        words.extend([*address, size, *zeroed]);
    }
    bytes(&words)
}

impl RomSample {
    pub fn new() -> Self {
        let entry = ARM9_ENTRY;
        let mut resident = vec![0; 0x200];
        resident.extend([
            PUSH,
            call(entry + 4, ITCM),
            literal(0, entry + 8, entry + 16),
            POP,
            DTCM,
        ]);
        let copies = [(ITCM, vec![RETURN], 0), (DTCM, vec![7, 8], 8)];
        let small = [PUSH, call(ARM7 + 4, WRAM), POP];
        let overlays = (0..3).map(|id| OverlaySample {
            zeroed: 16,
            id,
            code: vec![PUSH, POP, OVERLAY],
            announced: 12,
            flags: 0,
            initializers: (OVERLAY + 8, OVERLAY + 12),
        });
        Self {
            game_code: *b"AJRP",
            arm9: processor(ARM9, &resident, &copies),
            arm9_entry: entry,
            arm7: processor(
                ARM7,
                &small,
                &[(WRAM, vec![RETURN], 0), (DTCM, vec![RETURN], 0)],
            ),
            overlays: overlays.collect(),
            file: None,
        }
    }

    pub fn build(&self) -> TestResult<Vec<u8>> {
        let mut rom = vec![0; HEADER_BYTES];
        rom[..9].copy_from_slice(b"DQM:JOKER");
        rom[0x0C..0x10].copy_from_slice(&self.game_code);
        rom[0x10..0x12].copy_from_slice(b"GD");
        put(&mut rom, (0x20, 0x2C), &self.arm9)?;
        set(&mut rom, 0x24, self.arm9_entry);
        set(&mut rom, 0x28, ARM9);
        put(&mut rom, (0x30, 0x3C), &self.arm7)?;
        set(&mut rom, 0x34, ARM7);
        set(&mut rom, 0x38, ARM7);
        put(&mut rom, (0x40, 0x44), &self.names()?)?;
        let mut allocations = Vec::new();
        let mut table = Vec::new();
        for (file, overlay) in (0..).zip(&self.overlays) {
            allocations.push(u32::try_from(rom.len())?);
            rom.extend(bytes(&overlay.code));
            allocations.push(u32::try_from(rom.len())?);
            table.extend([
                overlay.id,
                OVERLAY,
                u32::try_from(overlay.announced)?,
                overlay.zeroed,
                overlay.initializers.0,
                overlay.initializers.1,
                file,
                overlay.flags,
            ]);
        }
        if self.file.is_some() {
            allocations.extend([u32::try_from(rom.len())?; 2]);
        }
        put(&mut rom, (0x48, 0x4C), &bytes(&allocations))?;
        put(&mut rom, (0x50, 0x54), &bytes(&table))?;
        for (start, end) in [(0x0C0, 0x15C), (0x000, 0x15E)] {
            let sum = nds_crc16(&rom[start..end]);
            rom[end..end + 2].copy_from_slice(&sum.to_le_bytes());
        }
        Ok(rom)
    }

    fn names(&self) -> TestResult<Vec<u8>> {
        let first = u8::try_from(self.overlays.len())?;
        let mut names = vec![8, 0, 0, 0, first, 0, 1, 0];
        if let Some(name) = self.file {
            names.push(u8::try_from(name.len())?);
            names.extend(name.bytes());
        }
        names.push(0);
        Ok(names)
    }
}

fn set(rom: &mut [u8], field: usize, value: u32) {
    rom[field..field + 4].copy_from_slice(&value.to_le_bytes());
}

fn put(rom: &mut Vec<u8>, fields: (usize, usize), data: &[u8]) -> TestResult {
    let offset = u32::try_from(rom.len())?;
    set(rom, fields.0, offset);
    set(rom, fields.1, u32::try_from(data.len())?);
    rom.extend_from_slice(data);
    Ok(())
}
