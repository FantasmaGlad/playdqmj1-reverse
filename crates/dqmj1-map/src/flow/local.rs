use std::collections::{BTreeMap, BTreeSet};

use super::form::{Outcome, Root, Word};
use super::touch::Touch;
use super::value::Value;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord)]
pub struct Demand(u8);

impl Demand {
    pub const READ: Self = Self(1);
    pub const INDIRECT: Self = Self(2);
    pub const STACK: Self = Self(4);
    pub const SYSTEM: Self = Self(8);
    pub const OVERLAY: Self = Self(16);
    const REASONS: [(Self, &'static str); 4] = [
        (Self::INDIRECT, "unknown function"),
        (Self::STACK, "stack slot"),
        (Self::SYSTEM, "system call"),
        (Self::OVERLAY, "several overlays"),
    ];

    pub const fn and(self, other: Self) -> Self {
        Self(self.0 | other.0)
    }

    pub const fn is_none(self) -> bool {
        self.0 == 0
    }

    pub const fn is_read(self) -> bool {
        self.0 & Self::READ.0 != 0
    }

    pub fn reason(self) -> Option<&'static str> {
        let mut reasons = Self::REASONS.into_iter();
        reasons.find_map(|(demand, name)| (self.0 & demand.0 != 0).then_some(name))
    }

    const fn of(self, sure: bool) -> Self {
        if sure || !self.is_read() {
            self
        } else {
            Self::STACK
        }
    }
}

#[derive(Debug, Clone)]
pub struct Passage {
    pub site: u32,
    pub falls: Option<u32>,
    pub ends: bool,
    pub registers: BTreeMap<u8, Value>,
    pub stack: BTreeMap<u32, Value>,
    pub stack_at: Option<i32>,
    pub behind: BTreeMap<Word, BTreeSet<Root>>,
    pub lost: BTreeSet<Root>,
}

#[derive(Debug, Clone, Default)]
pub struct Local {
    pub words: BTreeMap<Word, Demand>,
    pub outcomes: BTreeMap<Outcome, Demand>,
    pub passages: Vec<Passage>,
    pub returned: Vec<(Value, Value)>,
    pub touches: BTreeSet<Touch>,
}

impl Local {
    pub fn need(&mut self, root: Root, demand: Demand) -> bool {
        if demand.is_none() {
            return false;
        }
        if let Root::Argument { word, sure } = root
            && word.is_unusual()
            && !(sure && demand.is_read())
        {
            return false;
        }
        let (known, sure) = match root {
            Root::Argument { word, sure } => (self.words.entry(word).or_default(), sure),
            Root::Outcome { of, sure } => (self.outcomes.entry(of).or_default(), sure),
            _ => return false,
        };
        let demand = demand.of(sure);
        let leftover = matches!(root, Root::Outcome { of, .. } if of.high);
        if leftover && matches!(demand, Demand::STACK | Demand::SYSTEM) {
            return false;
        }
        let before = *known;
        *known = known.and(demand);
        *known != before
    }

    pub fn need_all(&mut self, roots: impl IntoIterator<Item = Root>, demand: Demand) -> bool {
        let mut changed = false;
        for root in roots {
            changed |= self.need(root, demand);
        }
        changed
    }
}
