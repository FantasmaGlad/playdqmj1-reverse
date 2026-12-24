use std::collections::{BTreeMap, BTreeSet};

use dqmj1_map::image::Module;

use crate::LinkError;
use crate::branch::arm_jump;
use crate::chart::Place;
use crate::error::Refusals;
use crate::memory::Memory;
use crate::place::Pool;

const COUNT: [u32; 6] = [
    0xE92D_0003,
    0xE28F_0014,
    0xE590_1000,
    0xE281_1001,
    0xE580_1000,
    0xE8BD_0003,
];
const COUNTER: u32 = 32;
pub const STUB_BYTES: u32 = COUNTER + 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Witness {
    Nothing,
    Written,
    Named(BTreeSet<String>),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Candidate {
    pub place: Place,
    pub name: String,
    pub pointer: u32,
    pub written: bool,
    pub refused: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Stub {
    pub address: u32,
    pub target: u32,
}

impl Stub {
    pub const fn counter(self) -> u32 {
        self.address + COUNTER
    }
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Stubs {
    pub placed: BTreeMap<Place, Stub>,
    pub uncounted: usize,
}

impl Stubs {
    pub fn choose(
        witness: &Witness,
        candidates: &[Candidate],
        fast: &mut Pool,
    ) -> Result<Self, LinkError> {
        let mut stubs = Self::default();
        let mut refusals = Refusals::default();
        let mut unknown = match witness {
            Witness::Named(names) => names.clone(),
            _ => BTreeSet::new(),
        };
        for candidate in candidates {
            let (name, named) = (&candidate.name, unknown.remove(&candidate.name));
            let wanted = match witness {
                Witness::Nothing => false,
                Witness::Written => candidate.written,
                Witness::Named(_) => named,
            };
            if !wanted {
                continue;
            }
            if let Some(reason) = &candidate.refused {
                if named {
                    refusals.add(format!("{name} can not be counted, it {reason}"));
                }
                stubs.uncounted += 1;
                continue;
            }
            let Some(address) = fast.first(STUB_BYTES, 4) else {
                if named {
                    refusals.add(format!("{name}: no room left to count its runs"));
                }
                stubs.uncounted += 1;
                continue;
            };
            let target = candidate.pointer;
            stubs
                .placed
                .insert(candidate.place, Stub { address, target });
        }
        for name in unknown {
            refusals.add(format!(
                "{name} is not placed by this build, it can not be counted"
            ));
        }
        refusals.into_result()?;
        Ok(stubs)
    }

    pub fn write(&self, memory: &mut Memory) -> Result<(), LinkError> {
        for stub in self.placed.values() {
            memory.extend(Module::Arm9Itcm, stub.address + STUB_BYTES);
            memory.write(Module::Arm9Itcm, stub.address, &counting_stub(*stub))?;
        }
        Ok(())
    }
}

pub fn counting_stub(stub: Stub) -> Vec<u8> {
    let mut code: Vec<u8> = COUNT.into_iter().flat_map(u32::to_le_bytes).collect();
    let from = stub.address + COUNTER - 8;
    code.extend(arm_jump(from, stub.target));
    code.resize(STUB_BYTES as usize, 0);
    code
}
