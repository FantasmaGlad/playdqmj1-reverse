use std::collections::BTreeMap;

use dqmj1_map::image::{Image, Module};

use crate::LinkError;

const WORD: usize = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Region {
    pub address: u32,
    pub bytes: Vec<u8>,
    pub zeroed: u32,
}

impl Region {
    pub fn size(&self) -> u32 {
        u32::try_from(self.bytes.len()).unwrap_or(u32::MAX)
    }

    pub fn end(&self) -> u32 {
        self.address.saturating_add(self.size())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Change {
    pub module: Module,
    pub address: u32,
    pub bytes: Vec<u8>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Memory {
    regions: BTreeMap<Module, Region>,
    entries: Vec<u32>,
}

impl Memory {
    pub fn insert(&mut self, module: Module, region: Region) -> Result<(), LinkError> {
        let end = u64::from(region.address) + region.bytes.len() as u64 + u64::from(region.zeroed);
        if !region.address.is_multiple_of(4)
            || end > u64::from(u32::MAX)
            || self.regions.contains_key(&module)
        {
            return Err(LinkError::refused(format!("{module} is unreadable")));
        }
        self.regions.insert(module, region);
        Ok(())
    }

    pub fn name_entries(&mut self, entries: Vec<u32>) {
        self.entries = entries;
    }

    pub fn entries(&self) -> &[u32] {
        &self.entries
    }

    pub fn region(&self, module: Module) -> Option<&Region> {
        self.regions.get(&module)
    }

    pub fn modules(&self) -> impl Iterator<Item = Module> {
        self.regions.keys().copied()
    }

    pub fn image(&self, module: Module) -> Option<Image<'_>> {
        self.regions.get(&module).map(|region| Image {
            module,
            address: region.address,
            bytes: &region.bytes,
            zeroed: region.zeroed,
        })
    }

    pub fn extend(&mut self, module: Module, end: u32) {
        if let Some(region) = self.regions.get_mut(&module) {
            let size = end.saturating_sub(region.address) as usize;
            let size = size.next_multiple_of(WORD);
            region.bytes.resize(size.max(region.bytes.len()), 0);
        }
    }

    pub fn write(&mut self, module: Module, address: u32, bytes: &[u8]) -> Result<(), LinkError> {
        let place = self.regions.get_mut(&module).and_then(|region| {
            let start = address.checked_sub(region.address)? as usize;
            region.bytes.get_mut(start..start.checked_add(bytes.len())?)
        });
        let outside = || LinkError::refused(format!("{module} does not hold {address:#010x}"));
        place.ok_or_else(outside)?.copy_from_slice(bytes);
        Ok(())
    }

    pub fn changes_from(&self, original: &Self) -> Vec<Change> {
        let mut changes: Vec<Change> = Vec::new();
        for (&module, region) in &self.regions {
            let known = original
                .regions
                .get(&module)
                .map_or(&[][..], |known| &known.bytes);
            for (index, word) in region.bytes.chunks(WORD).enumerate() {
                let start = index * WORD;
                if known.get(start..start + word.len()) == Some(word) {
                    continue;
                }
                let address = region.address + u32::try_from(start).unwrap_or(u32::MAX);
                match changes.last_mut() {
                    Some(last)
                        if last.module == module
                            && last.address as usize + last.bytes.len() == address as usize =>
                    {
                        last.bytes.extend_from_slice(word);
                    }
                    _ => changes.push(Change {
                        module,
                        address,
                        bytes: word.to_vec(),
                    }),
                }
            }
        }
        changes
    }
}
