use std::collections::BTreeMap;
use std::ops::Range;

const MAPPED: Range<u32> = 0x01FF_8000..0x1000_0000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Origin {
    Argument,
    Stack,
    Memory,
    Result,
    Other,
    Frame,
}

impl Origin {
    pub const UNFOLLOWED: [Self; 5] = [
        Self::Argument,
        Self::Stack,
        Self::Memory,
        Self::Result,
        Self::Other,
    ];

    pub const fn name(self) -> &'static str {
        match self {
            Self::Argument => "argument",
            Self::Stack => "stack",
            Self::Memory => "memory",
            Self::Result => "result",
            Self::Other => "other",
            Self::Frame => "frame",
        }
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Origins(u8);

impl Origins {
    const fn of(origin: Origin) -> Self {
        Self(1 << origin as u8)
    }

    const fn and(self, other: Self) -> Self {
        Self(self.0 | other.0)
    }

    const fn is_empty(self) -> bool {
        self.0 == 0
    }

    pub const fn holds(self, origin: Origin) -> bool {
        self.0 & Self::of(origin).0 != 0
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Value {
    number: Option<u32>,
    tables: BTreeMap<u32, Option<u32>>,
    origins: Origins,
}

impl Value {
    pub fn from(origin: Origin) -> Self {
        Self {
            origins: Origins::of(origin),
            ..Self::default()
        }
    }

    pub fn number(number: u32) -> Self {
        Self {
            number: Some(number),
            ..Self::default()
        }
    }

    pub fn address(address: u32) -> Self {
        if !MAPPED.contains(&address) {
            return Self::number(address);
        }
        Self {
            tables: BTreeMap::from([(address, Some(address))]),
            ..Self::default()
        }
    }

    pub const fn origins(&self) -> Origins {
        self.origins
    }

    pub fn has_table(&self) -> bool {
        !self.tables.is_empty()
    }

    pub const fn is_in_frame(&self) -> bool {
        self.origins.holds(Origin::Frame)
    }

    fn is_pointer(&self) -> bool {
        self.has_table() || self.is_in_frame()
    }

    pub fn tables(&self) -> impl Iterator<Item = (u32, Option<u32>)> {
        self.tables.iter().map(|(&table, &exact)| (table, exact))
    }

    pub fn exact(&self) -> Option<u32> {
        if !self.origins.is_empty() {
            return None;
        }
        let mut tables = self.tables.values();
        match (self.number, tables.next(), tables.next()) {
            (Some(number), None, _) => Some(number),
            (None, Some(&only), None) => only,
            _ => None,
        }
    }

    pub fn moved_by(mut self, amount: i32) -> Self {
        let addresses = self.tables.values_mut().flatten();
        for value in addresses.chain(&mut self.number) {
            *value = value.wrapping_add_signed(amount);
        }
        self
    }

    pub fn moved(mut self) -> Self {
        for exact in self.tables.values_mut() {
            *exact = None;
        }
        if self.number.take().is_some() {
            self.origins = self.origins.and(Origins::of(Origin::Other));
        }
        self
    }

    pub fn sum(self, other: Self) -> Self {
        if let Some(amount) = other.number {
            return self.moved_by(amount.cast_signed());
        }
        if let Some(amount) = self.number {
            return other.moved_by(amount.cast_signed());
        }
        self.within(other)
    }

    pub fn difference(self, less: &Self) -> Self {
        match less.number {
            Some(amount) => self.moved_by(amount.wrapping_neg().cast_signed()),
            None if less.has_table() => Self::from(Origin::Other),
            None => self.moved(),
        }
    }

    pub fn within(mut self, other: Self) -> Self {
        match (self.is_pointer(), other.is_pointer()) {
            (true, false) => self.moved(),
            (false, true) => other.moved(),
            _ => {
                self.join(&other);
                self.moved()
            }
        }
    }

    pub fn join(&mut self, other: &Self) -> bool {
        let before = self.clone();
        if self.number != other.number {
            self.origins = self.origins.and(Origins::of(Origin::Other));
            self.number = None;
        }
        self.origins = self.origins.and(other.origins);
        for (&table, &exact) in &other.tables {
            let known = self.tables.entry(table).or_insert(exact);
            if *known != exact {
                *known = None;
            }
        }
        *self != before
    }
}
