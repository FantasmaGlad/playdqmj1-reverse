mod module;
mod split;

pub use module::{Module, Processor};
pub use split::split;

use std::ops::Range;

use crate::decode::{Instruction, Mode, decode};

pub const THUMB_PADDING: [[u8; 2]; 3] = [[0x00, 0x00], [0x00, 0x1C], [0xC0, 0x46]];
const MAPPED: Range<u32> = 0x01FF_8000..0x1000_0000;

pub fn is_mapped(address: u32) -> bool {
    MAPPED.contains(&address)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Image<'a> {
    pub module: Module,
    pub address: u32,
    pub bytes: &'a [u8],
    pub zeroed: u32,
}

impl Image<'_> {
    pub fn size(&self) -> u32 {
        u32::try_from(self.bytes.len()).unwrap_or(u32::MAX)
    }

    pub fn end(&self) -> u32 {
        self.address.saturating_add(self.size())
    }

    pub fn memory_end(&self) -> u32 {
        self.end().saturating_add(self.zeroed)
    }

    pub fn holds(&self, address: u32) -> bool {
        (self.address..self.end()).contains(&address)
    }

    pub fn covers(&self, address: u32) -> bool {
        (self.address..self.memory_end()).contains(&address)
    }

    pub fn from(&self, address: u32) -> &[u8] {
        let offset = address.checked_sub(self.address).unwrap_or(u32::MAX);
        self.bytes.get(offset as usize..).unwrap_or_default()
    }

    pub fn range(&self, start: u32, end: u32) -> &[u8] {
        let length = end.saturating_sub(start) as usize;
        self.from(start).get(..length).unwrap_or_default()
    }

    pub fn word(&self, address: u32) -> Option<u32> {
        self.from(address)
            .first_chunk::<4>()
            .map(|bytes| u32::from_le_bytes(*bytes))
    }

    pub fn instruction(&self, mode: Mode, address: u32) -> Instruction {
        decode(mode, self.from(address), address)
    }

    pub fn words(&self, start: u32, end: u32) -> impl Iterator<Item = (u32, u32)> {
        let first = start.next_multiple_of(4);
        let words = self.range(first, end).as_chunks::<4>().0;
        (first..)
            .step_by(4)
            .zip(words)
            .map(|(address, word)| (address, u32::from_le_bytes(*word)))
    }
}
