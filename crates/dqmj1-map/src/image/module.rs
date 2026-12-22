use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Processor {
    Arm9,
    Arm7,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Module {
    Arm9,
    Arm9Itcm,
    Arm9Dtcm,
    Overlay0,
    Overlay1,
    Overlay2,
    Arm7,
    Arm7Wram,
    Arm7Main,
}

impl Module {
    pub const ALL: [Self; 9] = [
        Self::Arm9,
        Self::Arm9Itcm,
        Self::Arm9Dtcm,
        Self::Overlay0,
        Self::Overlay1,
        Self::Overlay2,
        Self::Arm7,
        Self::Arm7Wram,
        Self::Arm7Main,
    ];

    pub const fn name(self) -> &'static str {
        match self {
            Self::Arm9 => "arm9",
            Self::Arm9Itcm => "arm9-itcm",
            Self::Arm9Dtcm => "arm9-dtcm",
            Self::Overlay0 => "overlay0",
            Self::Overlay1 => "overlay1",
            Self::Overlay2 => "overlay2",
            Self::Arm7 => "arm7",
            Self::Arm7Wram => "arm7-wram",
            Self::Arm7Main => "arm7-main",
        }
    }

    pub fn in_contract() -> impl Iterator<Item = Self> {
        Self::ALL
            .into_iter()
            .filter(|module| module.is_in_contract())
    }

    pub const fn is_in_contract(self) -> bool {
        !matches!(self, Self::Arm7Main)
    }

    pub fn named(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|module| module.name() == name)
    }

    pub const fn processor(self) -> Processor {
        match self {
            Self::Arm7 | Self::Arm7Wram | Self::Arm7Main => Processor::Arm7,
            _ => Processor::Arm9,
        }
    }

    pub const fn is_overlay(self) -> bool {
        matches!(self, Self::Overlay0 | Self::Overlay1 | Self::Overlay2)
    }

    pub fn sees(self, other: Self) -> bool {
        self == other
            || (self.processor() == other.processor() && !(self.is_overlay() && other.is_overlay()))
    }

    pub const fn overlay(id: u32) -> Option<Self> {
        match id {
            0 => Some(Self::Overlay0),
            1 => Some(Self::Overlay1),
            2 => Some(Self::Overlay2),
            _ => None,
        }
    }

    pub const fn copied_to(processor: Processor, address: u32) -> Option<Self> {
        match (processor, address) {
            (Processor::Arm9, 0x01FF_8000) => Some(Self::Arm9Itcm),
            (Processor::Arm9, 0x027E_0000) => Some(Self::Arm9Dtcm),
            (Processor::Arm7, 0x037F_8000) => Some(Self::Arm7Wram),
            (Processor::Arm7, 0x027E_0000) => Some(Self::Arm7Main),
            _ => None,
        }
    }
}

impl fmt::Display for Module {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name())
    }
}
