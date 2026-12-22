use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

use crate::decode::{Instruction, Mode};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Step {
    pub instruction: Instruction,
    pub next: bool,
    pub jumps: Vec<u32>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Defect {
    Invalid(u32),
    FallsThrough(u32),
    InsideInstruction(u32),
    UnboundedTable(u32),
    LiteralInCode(u32),
    LiteralOutside(u32),
}

impl fmt::Display for Defect {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let (address, reason) = match self {
            Self::Invalid(address) => (address, "holds no instruction"),
            Self::FallsThrough(address) => (address, "follows its last instruction"),
            Self::InsideInstruction(address) => (address, "is inside another instruction"),
            Self::UnboundedTable(address) => (address, "is a jump table without bound"),
            Self::LiteralInCode(address) => (address, "is both a literal and an instruction"),
            Self::LiteralOutside(address) => (address, "is a literal outside"),
        };
        write!(f, "{address:#010x} {reason}")
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Body {
    pub entry: u32,
    pub mode: Mode,
    pub limit: u32,
    pub steps: BTreeMap<u32, Step>,
    pub literals: BTreeMap<u32, u8>,
    pub leaves: BTreeSet<(u32, u32)>,
    pub defects: BTreeSet<Defect>,
    spans: Vec<(u32, u32)>,
}

impl Body {
    pub fn new(entry: u32, mode: Mode, limit: u32) -> Self {
        Self {
            entry,
            mode,
            limit,
            steps: BTreeMap::new(),
            literals: BTreeMap::new(),
            leaves: BTreeSet::new(),
            defects: BTreeSet::new(),
            spans: Vec::new(),
        }
    }

    pub fn close(&mut self) {
        let code = self
            .steps
            .iter()
            .map(|(&address, step)| (address, address + step.instruction.size));
        let pool = self
            .literals
            .iter()
            .filter(|(address, _)| (self.entry..self.limit).contains(address))
            .map(|(&address, &width)| (address, address + u32::from(width)));
        let mut spans: Vec<(u32, u32)> = code.chain(pool).collect();
        spans.sort_unstable();
        let mut merged: Vec<(u32, u32)> = Vec::new();
        for (start, end) in spans {
            match merged.last_mut() {
                Some(last) if start <= last.1 => last.1 = last.1.max(end),
                _ => merged.push((start, end)),
            }
        }
        self.spans = merged;
    }

    pub fn spans(&self) -> &[(u32, u32)] {
        &self.spans
    }

    pub fn code_end(&self) -> u32 {
        let last = self.steps.last_key_value();
        last.map_or(self.entry, |(address, step)| {
            address + step.instruction.size
        })
    }

    pub fn end(&self) -> u32 {
        self.spans().last().map_or(self.entry, |span| span.1)
    }

    pub fn holes(&self) -> impl Iterator<Item = (u32, u32)> {
        let pairs = self.spans.array_windows();
        pairs.map(|[before, after]| (before.1, after.0))
    }

    pub fn is_hole(&self, address: u32) -> bool {
        self.holes()
            .any(|(start, end)| (start..end).contains(&address))
    }

    pub fn runs(&self, address: u32) -> bool {
        self.steps.contains_key(&address)
    }

    pub fn falls_into(&self, start: u32) -> bool {
        self.defects.contains(&Defect::FallsThrough(start))
    }

    pub fn saves_link(&self) -> bool {
        self.steps
            .values()
            .take(4)
            .any(|step| step.instruction.stacks_link())
    }
}
