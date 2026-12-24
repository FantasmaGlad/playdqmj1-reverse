#[must_use]
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Kind {
    Bool,
    U8,
    S8,
    U16,
    S16,
    Word,
}

impl Kind {
    pub const ALL: [Self; 6] = [
        Self::Bool,
        Self::U8,
        Self::S8,
        Self::U16,
        Self::S16,
        Self::Word,
    ];

    pub const fn name(self) -> &'static str {
        match self {
            Self::Bool => "bool",
            Self::U8 => "u8",
            Self::S8 => "s8",
            Self::U16 => "u16",
            Self::S16 => "s16",
            Self::Word => "word",
        }
    }

    pub fn named(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|kind| kind.name() == name)
    }

    pub const fn range(self) -> (i64, i64) {
        match self {
            Self::Bool => (0, 1),
            Self::U8 => (0, 0xFF),
            Self::S8 => (-0x80, 0x7F),
            Self::U16 => (0, 0xFFFF),
            Self::S16 => (-0x8000, 0x7FFF),
            Self::Word => (i32::MIN as i64, u32::MAX as i64),
        }
    }

    pub fn holding(low: i64, high: i64) -> Self {
        let holds = |kind: &Self| {
            let (least, most) = kind.range();
            least <= low && high <= most
        };
        Self::ALL.into_iter().find(holds).unwrap_or(Self::Word)
    }

    pub fn of_number(number: u32) -> Self {
        let signed = i64::from(number.cast_signed());
        Self::holding(signed, signed)
    }

    pub fn covering(self, other: Self) -> Self {
        let (ours, theirs) = (self.range(), other.range());
        Self::holding(ours.0.min(theirs.0), ours.1.max(theirs.1))
    }

    pub const fn is_unsigned(self) -> bool {
        matches!(self, Self::Bool | Self::U8 | Self::U16)
    }

    pub const fn loaded(width: u8, signed: bool) -> Self {
        match (width, signed) {
            (1, false) => Self::U8,
            (1, true) => Self::S8,
            (2, false) => Self::U16,
            (2, true) => Self::S16,
            _ => Self::Word,
        }
    }

    pub fn shifted_right(self, amount: u32) -> Self {
        let high = if self.is_unsigned() {
            self.range().1
        } else {
            i64::from(u32::MAX)
        };
        Self::holding(0, high >> amount)
    }

    pub fn shifted_arithmetic(self, amount: u32) -> Self {
        let (low, high) = match self {
            Self::Word => (i64::from(i32::MIN), i64::from(i32::MAX)),
            narrow => narrow.range(),
        };
        Self::holding(low >> amount, high >> amount)
    }

    pub fn masked(self, mask: u32) -> Self {
        let masked = Self::holding(0, i64::from(mask));
        if self.is_unsigned() && self.range().1 < masked.range().1 {
            self
        } else {
            masked
        }
    }
}
