mod build;
mod data;
mod pair;
mod place;
mod signature;
mod text;

use std::collections::BTreeMap;

pub use build::build;
pub use pair::{JAPAN, PairCounts, RegionFacts, call_order, pair};
pub use place::Atlas;
pub use signature::sign;
pub(crate) use text::{address, list, read_address, read_digits, read_list, read_size};

use crate::decode::Mode;
use crate::image::Module;

pub const VERSION: u64 = 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Place {
    pub module: Option<Module>,
    pub address: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Span {
    pub address: u32,
    pub size: u32,
}

impl Span {
    pub fn end(&self) -> u32 {
        self.address.saturating_add(self.size)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Counterpart {
    pub address: u32,
    pub size: u32,
    pub signature: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FunctionFacts {
    pub span: Span,
    pub mode: Mode,
    pub signature: String,
    pub calls: Vec<Place>,
    pub indirect_calls: Vec<u32>,
    pub reads: Vec<Place>,
    pub writes: Vec<Place>,
    pub regions: BTreeMap<String, Counterpart>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Facts {
    pub module: Module,
    pub sha256: String,
    pub image: Span,
    pub zeroed: u32,
    pub functions: Vec<FunctionFacts>,
    pub data: Vec<Span>,
    pub unattributed: Vec<Span>,
}
