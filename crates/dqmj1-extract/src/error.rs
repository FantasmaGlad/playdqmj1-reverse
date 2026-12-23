use std::fmt;
use std::io;
use std::path::{Path, PathBuf};

use playdqmj1_core::formats::FormatError;
use playdqmj1_core::nds::{NdsError, Region};
use playdqmj1_core::sim::{RosterError, SimError};

use crate::rom::MAX_ROM_BYTES;

#[derive(Debug)]
pub enum ExtractError {
    Io {
        path: PathBuf,
        cause: io::Error,
    },
    Nds(NdsError),
    RomTooLarge(PathBuf),
    BonusTableUnknown(Region),
    TableMissing(&'static str),
    TableEmpty(&'static str),
    TableUnreadable {
        name: &'static str,
        cause: FormatError,
    },
    TableUnplayable {
        name: &'static str,
        cause: SimError,
    },
    TableRefused {
        name: &'static str,
        cause: RosterError,
    },
    InvalidPath(String),
    Conflict(String),
    OutputUnnamed(PathBuf),
    OutputNotEmpty(PathBuf),
    OutputTooLarge(usize),
    LeftBehind {
        path: PathBuf,
        cause: Box<ExtractError>,
    },
}

impl ExtractError {
    pub(crate) fn at(path: &Path) -> impl FnOnce(io::Error) -> Self {
        let path = path.to_path_buf();
        |cause| Self::Io { path, cause }
    }
}

impl fmt::Display for ExtractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io { path, cause } => write!(f, "{}: {cause}", path.display()),
            Self::Nds(cause) => write!(f, "invalid ROM: {cause}"),
            Self::RomTooLarge(path) => {
                write!(f, "{}: larger than {MAX_ROM_BYTES} bytes", path.display())
            }
            Self::BonusTableUnknown(region) => write!(
                f,
                "the address of the skill bonus table is unknown for the {} ROM",
                region.code()
            ),
            Self::TableMissing(name) => write!(f, "the ROM holds no {name}"),
            Self::TableEmpty(name) => write!(f, "{name} of the ROM is empty"),
            Self::TableUnreadable { name, cause } => {
                write!(f, "{name} of the ROM is unreadable: {cause}")
            }
            Self::TableRefused { name, cause } => {
                write!(f, "{name} of the ROM is refused: {cause}")
            }
            Self::TableUnplayable { name, cause } => {
                write!(f, "{name} of the ROM is unusable: {cause}")
            }
            Self::InvalidPath(path) => write!(f, "unsafe name in the ROM: {path:?}"),
            Self::Conflict(path) => write!(f, "two different files of the ROM are named {path:?}"),
            Self::OutputUnnamed(path) => {
                write!(f, "{}: not the name of a directory", path.display())
            }
            Self::OutputNotEmpty(path) => write!(f, "{}: not empty", path.display()),
            Self::OutputTooLarge(limit) => write!(
                f,
                "the files of the ROM overlap: together they exceed {limit} bytes"
            ),
            Self::LeftBehind { path, cause } => {
                write!(f, "{cause}; {} could not be removed", path.display())
            }
        }
    }
}

impl std::error::Error for ExtractError {}

impl From<NdsError> for ExtractError {
    fn from(value: NdsError) -> Self {
        Self::Nds(value)
    }
}
