mod epilogue;
mod gaps;
mod needs;
mod plausible;
mod search;
mod seeds;

use std::collections::{BTreeMap, BTreeSet};

pub use gaps::{Gap, gaps};
pub use needs::pointed_functions;
pub use search::survey;
pub use seeds::{Survey, survey_rom};

use crate::decode::Mode;
use crate::image::{Image, Module};
use crate::trace::{Body, References};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Evidence {
    Entry,
    Initializer,
    Call,
    Jump,
    Pointer,
    Sequence,
}

impl Evidence {
    pub const ALL: [Self; 6] = [
        Self::Entry,
        Self::Initializer,
        Self::Call,
        Self::Jump,
        Self::Pointer,
        Self::Sequence,
    ];

    pub const fn is_declared(self) -> bool {
        matches!(self, Self::Entry | Self::Initializer)
    }

    pub const fn is_reached_by_calls_alone(self) -> bool {
        matches!(self, Self::Call | Self::Jump)
    }

    pub const fn is_firm(self) -> bool {
        matches!(self, Self::Entry | Self::Initializer | Self::Call)
    }

    pub const fn name(self) -> &'static str {
        match self {
            Self::Entry => "entry",
            Self::Initializer => "initializer",
            Self::Call => "call",
            Self::Jump => "jump",
            Self::Pointer => "pointer",
            Self::Sequence => "sequence",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Function {
    pub evidence: Evidence,
    pub origin: u32,
    pub body: Body,
    pub references: References,
}

#[derive(Debug, Clone)]
pub struct Territory<'a> {
    pub image: Image<'a>,
    pub functions: BTreeMap<u32, Function>,
    pub interior: BTreeSet<u32>,
    pub epilogues: BTreeMap<u32, BTreeSet<u32>>,
}

impl Territory<'_> {
    pub fn starts_at(&self, address: u32, mode: Mode) -> bool {
        self.functions
            .get(&address)
            .is_some_and(|function| function.body.mode == mode)
    }

    pub fn function_over(&self, address: u32) -> Option<&Function> {
        let (_, function) = self.functions.range(..=address).next_back()?;
        (address < function.body.end()).then_some(function)
    }

    pub fn next_start(&self, address: u32) -> u32 {
        let next = self.functions.range(address + 1..).next();
        next.map_or(self.image.end(), |(&start, _)| start)
    }

    pub fn code_end(&self) -> u32 {
        let last = self.functions.values().next_back();
        last.map_or(self.image.address, |function| function.body.end())
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Seed {
    pub module: Module,
    pub address: u32,
    pub mode: Mode,
    pub evidence: Evidence,
    pub origin: u32,
}

fn body_ends_within(body: &Body, end: u32) -> bool {
    !body.steps.is_empty() && body.end() <= end
}
