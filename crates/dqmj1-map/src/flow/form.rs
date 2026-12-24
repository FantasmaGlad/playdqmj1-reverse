use std::fmt;

use super::kind::Kind;
use crate::image::is_mapped;

const MAX_STEPS: usize = 3;
pub const LAST_ARGUMENT: u8 = 3;
pub const LAST_REGISTER: u8 = 12;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Word {
    Register(u8),
    Stack(u32),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Outcome {
    pub site: u32,
    pub high: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Root {
    Number,
    Fixed(u32),
    Loaded(u32),
    Frame,
    Argument { word: Word, sure: bool },
    Outcome { of: Outcome, sure: bool },
}

impl Word {
    pub const fn is_unusual(self) -> bool {
        matches!(self, Self::Register(register) if register > LAST_ARGUMENT)
    }

    pub fn named(name: &str) -> Option<Self> {
        if let Some(index) = name.strip_prefix("stack") {
            return index.parse().ok().map(Self::Stack);
        }
        let register = name.strip_prefix('r')?.parse().ok()?;
        (register <= LAST_REGISTER).then_some(Self::Register(register))
    }
}

impl fmt::Display for Word {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Register(register) => write!(f, "r{register}"),
            Self::Stack(index) => write!(f, "stack{index}"),
        }
    }
}

impl Root {
    const fn is_known_pointer(self) -> bool {
        matches!(self, Self::Fixed(_) | Self::Frame)
    }

    const fn is_received(self) -> bool {
        matches!(self, Self::Argument { .. } | Self::Outcome { .. })
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord)]
pub struct Steps([u32; MAX_STEPS]);

impl Steps {
    pub const ANY: Self = Self([1, 0, 0]);

    pub fn iter(self) -> impl Iterator<Item = u32> {
        self.0.into_iter().filter(|step| *step != 0)
    }

    pub const fn is_empty(self) -> bool {
        matches!(self.0, [0, ..])
    }

    pub fn with(self, step: u32) -> Self {
        let step = step.min(step.wrapping_neg());
        if step == 0 || self.0.contains(&step) {
            return self;
        }
        let mut found: Vec<u32> = self.iter().chain([step]).collect();
        found.sort_unstable();
        if found.len() > MAX_STEPS {
            found = vec![found.into_iter().fold(0, divisor)];
        }
        let mut steps = [0; MAX_STEPS];
        for (slot, step) in steps.iter_mut().zip(found) {
            *slot = step;
        }
        Self(steps)
    }

    pub fn and(self, other: Self) -> Self {
        other.iter().fold(self, Self::with)
    }

    fn scaled(self, factor: u32) -> Self {
        self.iter()
            .map(|step| step.wrapping_mul(factor))
            .fold(Self::default(), Self::with)
    }

    pub fn reach(self, distance: i32) -> bool {
        self.iter()
            .any(|step| distance.unsigned_abs().is_multiple_of(step))
    }

    fn holds(self, other: Self) -> bool {
        other.iter().all(|step| self.0.contains(&step))
    }
}

pub const fn divisor(left: u32, right: u32) -> u32 {
    let (mut left, mut right) = (left, right);
    while right != 0 {
        (left, right) = (right, left % right);
    }
    left
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Form {
    pub root: Root,
    pub offset: i32,
    pub steps: Steps,
    pub kind: Kind,
    pub descends: bool,
}

impl Form {
    pub const fn at(root: Root, offset: i32) -> Self {
        Self {
            root,
            offset,
            steps: Steps([0; MAX_STEPS]),
            kind: Kind::Word,
            descends: false,
        }
    }

    pub fn number(number: u32) -> Self {
        Self {
            kind: Kind::of_number(number),
            ..Self::at(Root::Number, number.cast_signed())
        }
    }

    pub const fn unknown(kind: Kind) -> Self {
        Self {
            root: Root::Number,
            offset: 0,
            steps: Steps::ANY,
            kind,
            descends: !kind.is_unsigned(),
        }
    }

    pub fn literal(value: u32) -> Self {
        if is_mapped(value) {
            Self::at(Root::Fixed(value), 0)
        } else {
            Self::number(value)
        }
    }

    pub fn placed(self) -> Self {
        let address = self.offset.cast_unsigned();
        if self.root == Root::Number && is_mapped(address) {
            return Self {
                root: Root::Fixed(address),
                offset: 0,
                ..self
            };
        }
        self
    }

    pub fn as_number(&self) -> Option<u32> {
        let known = self.root == Root::Number && self.steps.is_empty();
        known.then_some(self.offset.cast_unsigned())
    }

    pub fn received(&self) -> Option<Root> {
        let same = self.offset == 0 && self.steps.is_empty() && self.root.is_received();
        same.then_some(self.root)
    }

    pub fn frame_offset(&self) -> Option<i32> {
        (self.root == Root::Frame && self.steps.is_empty()).then_some(self.offset)
    }

    pub fn lowest(&self) -> i32 {
        if self.descends { i32::MIN } else { self.offset }
    }

    pub fn spans(&self, other: &Self) -> bool {
        let distance = other.offset.wrapping_sub(self.offset);
        let (ours, theirs) = (self.kind.range(), other.kind.range());
        self.root == other.root
            && self.steps.holds(other.steps)
            && (distance == 0 && self.steps == other.steps || self.steps.reach(distance))
            && ours.0 <= theirs.0
            && ours.1 >= theirs.1
    }

    pub fn covers(&self, other: &Self) -> bool {
        self.spans(other) && self.lowest() <= other.lowest()
    }

    pub fn doubted(self) -> Self {
        let root = match self.root {
            Root::Argument { word, .. } => Root::Argument { word, sure: false },
            Root::Outcome { of, .. } => Root::Outcome { of, sure: false },
            other => other,
        };
        Self { root, ..self }
    }

    pub fn moved_by(self, amount: i32) -> Self {
        if let Some(number) = self.as_number() {
            return Self::number(number.wrapping_add_signed(amount));
        }
        if amount == 0 {
            return self;
        }
        Self {
            offset: self.offset.wrapping_add(amount),
            kind: Kind::Word,
            ..self
        }
    }

    pub fn plus(self, other: Self) -> Self {
        if let Some(number) = other.as_number() {
            return self.moved_by(number.cast_signed());
        }
        if let Some(number) = self.as_number() {
            return other.moved_by(number.cast_signed());
        }
        let (base, index) = match (self.root, other.root) {
            (_, Root::Number) => (self, other),
            (Root::Number, _) => (other, self),
            (left, right) if left.is_known_pointer() && !right.is_known_pointer() => {
                (self, Self::unknown(Kind::Word))
            }
            (left, right) if right.is_known_pointer() && !left.is_known_pointer() => {
                (other, Self::unknown(Kind::Word))
            }
            _ => return Self::unknown(Kind::Word),
        };
        Self {
            root: base.root,
            offset: base.offset.wrapping_add(index.offset),
            steps: base.steps.and(index.steps),
            kind: Kind::Word,
            descends: base.descends || index.descends,
        }
    }

    pub fn negated(self) -> Self {
        if let Some(number) = self.as_number() {
            return Self::number(number.wrapping_neg());
        }
        if self.root == Root::Number {
            return Self {
                offset: self.offset.wrapping_neg(),
                kind: Kind::Word,
                descends: true,
                ..self
            };
        }
        Self::unknown(Kind::Word)
    }

    pub fn minus(self, other: Self) -> Self {
        if self.root != Root::Number && other.root != Root::Number {
            let keeps = self.root.is_known_pointer() && !other.root.is_known_pointer();
            return if keeps {
                self.plus(Self::unknown(Kind::Word))
            } else {
                Self::unknown(Kind::Word)
            };
        }
        self.plus(other.negated())
    }

    pub fn times(self, factor: u32) -> Self {
        if let Some(number) = self.as_number() {
            return Self::number(number.wrapping_mul(factor));
        }
        match factor {
            0 => Self::number(0),
            1 => self,
            _ if self.root == Root::Number => {
                let offset = self.offset.cast_unsigned().wrapping_mul(factor);
                let steps = self.steps.scaled(factor);
                if steps.is_empty() {
                    return Self::unknown(Kind::Word);
                }
                Self {
                    root: Root::Number,
                    offset: offset.cast_signed(),
                    steps,
                    kind: Kind::Word,
                    descends: self.descends || factor.cast_signed() < 0,
                }
            }
            _ => Self {
                steps: Steps::default().with(factor),
                ..Self::unknown(Kind::Word)
            },
        }
    }
}
