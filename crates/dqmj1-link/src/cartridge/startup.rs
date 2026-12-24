use dqmj1_map::image::{Module, Processor};

use super::FOOTER_BYTES;
use crate::LinkError;
use crate::memory::{Memory, Region};

const COPY_BYTES: u32 = 12;
const PARAMETER_BYTES: u32 = 20;
const LIST: u32 = 0;
const LIST_END: u32 = 4;

#[derive(Debug, Clone)]
pub struct Startup {
    base: u32,
    parameters: u32,
    blocks: Vec<Module>,
    footer: Vec<u8>,
}

struct Parameters {
    offset: u32,
    list: u32,
    entries: u32,
    copied: u32,
    zeroed: u32,
}

impl Parameters {
    fn read(base: u32, code: &[u8], offset: u32) -> Option<Self> {
        let field = |index: u32| word(code, offset.checked_add(index * 4)?)?.checked_sub(base);
        let (list, end, copied) = (field(0)?, field(1)?, field(2)?);
        let zeroed = field(4)?.checked_sub(field(3)?)?;
        let entries = end.checked_sub(list)?;
        let aligned = [list, copied, offset].iter().all(|offset| offset % 4 == 0);
        let consistent = end as usize == code.len()
            && field(3)? == copied
            && entries > 0
            && entries % COPY_BYTES == 0
            && offset.checked_add(PARAMETER_BYTES)? <= copied;
        (aligned && consistent).then_some(Self {
            offset,
            list,
            entries: entries / COPY_BYTES,
            copied,
            zeroed,
        })
    }

    fn blocks(&self, code: &[u8]) -> Option<Vec<(Module, Region)>> {
        let mut blocks = Vec::new();
        let mut start = self.copied;
        for entry in 0..self.entries {
            let field = |index: u32| word(code, self.list + entry * COPY_BYTES + index * 4);
            let (address, size, zeroed) = (field(0)?, field(1)?, field(2)?);
            let region = Region {
                address,
                bytes: part(code, start, size)?,
                zeroed,
            };
            blocks.push((Module::copied_to(Processor::Arm9, address)?, region));
            start = start.checked_add(size)?;
        }
        (start == self.list).then_some(blocks)
    }
}

impl Startup {
    pub fn read(base: u32, size: u32, program: &[u8]) -> Result<(Self, Memory), LinkError> {
        let read = || {
            let (code, footer) = program.split_at_checked(size as usize)?;
            let parameters = Parameters::read(base, code, word(footer, 4)?)?;
            let resident = Region {
                address: base,
                bytes: part(code, 0, parameters.copied)?,
                zeroed: parameters.zeroed,
            };
            let blocks = parameters.blocks(code)?;
            Some((parameters.offset, footer.to_vec(), resident, blocks))
        };
        let (parameters, footer, resident, blocks) = read().ok_or_else(|| {
            LinkError::refused("the start parameters of the ARM9 are inconsistent")
        })?;
        let mut memory = Memory::default();
        memory.insert(Module::Arm9, resident)?;
        let mut modules = Vec::new();
        for (module, region) in blocks {
            memory.insert(module, region)?;
            modules.push(module);
        }
        let startup = Self {
            base,
            parameters,
            blocks: modules,
            footer,
        };
        Ok((startup, memory))
    }

    pub fn retarget(&self, memory: &mut Memory) -> Result<(), LinkError> {
        let (list, end) = self.list(memory)?;
        for (field, offset) in [(LIST, list), (LIST_END, end)] {
            let address = self.base + self.parameters + field;
            let value = self.base + offset;
            memory.write(Module::Arm9, address, &value.to_le_bytes())?;
        }
        Ok(())
    }

    fn list(&self, memory: &Memory) -> Result<(u32, u32), LinkError> {
        let modules = std::iter::once(&Module::Arm9).chain(&self.blocks);
        let sizes = modules.map(|module| memory.region(*module).map(Region::size));
        let list = sizes.sum::<Option<u32>>();
        let list = list.ok_or_else(|| LinkError::refused("a block of the ARM9 is missing"))?;
        let entries = u32::try_from(self.blocks.len()).unwrap_or(u32::MAX);
        Ok((
            list,
            list.saturating_add(entries.saturating_mul(COPY_BYTES)),
        ))
    }

    pub fn assemble(&self, memory: &Memory) -> Result<(Vec<u8>, u32), LinkError> {
        let (_, size) = self.list(memory)?;
        let mut program = Vec::with_capacity((size + FOOTER_BYTES) as usize);
        let mut list = Vec::new();
        for module in std::iter::once(&Module::Arm9).chain(&self.blocks) {
            let region = memory.region(*module);
            let region = region.ok_or_else(|| LinkError::refused("a block is missing"))?;
            program.extend_from_slice(&region.bytes);
            if *module != Module::Arm9 {
                for value in [region.address, region.size(), region.zeroed] {
                    list.extend(value.to_le_bytes());
                }
            }
        }
        program.extend(list);
        program.extend_from_slice(&self.footer);
        Ok((program, size))
    }
}

fn part(bytes: &[u8], start: u32, size: u32) -> Option<Vec<u8>> {
    let end = start.checked_add(size)?;
    Some(bytes.get(start as usize..end as usize)?.to_vec())
}

fn word(bytes: &[u8], offset: u32) -> Option<u32> {
    let bytes = bytes.get(offset as usize..)?.first_chunk()?;
    Some(u32::from_le_bytes(*bytes))
}
