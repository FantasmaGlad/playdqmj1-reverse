use std::fmt;
use std::io;
use std::path::{Path, PathBuf};

use dqmj1_extract::ExtractError;
use playdqmj1_core::nds::{NdsError, Region};

use crate::image::{Module, Processor};

const SHOWN_REFUSALS: usize = 50;

#[derive(Debug)]
pub enum MapError {
    Extract(ExtractError),
    Nds(NdsError),
    NoStartParameters(Processor),
    UnknownCopy(Processor, u32),
    UnknownOverlay(u32),
    UnreadableOverlay(u32),
    UnreadableImage(Module),
    Overlap(Module, Module),
    EntryOutside(Module, u32),
    OtherRegion { expected: Region, found: Region },
    Io { path: PathBuf, cause: io::Error },
    Refused(Vec<String>),
}

impl MapError {
    pub(crate) fn at(path: &Path) -> impl FnOnce(io::Error) -> Self {
        let path = path.to_path_buf();
        |cause| Self::Io { path, cause }
    }
}

impl fmt::Display for MapError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Extract(cause) => write!(f, "{cause}"),
            Self::Nds(cause) => write!(f, "invalid ROM: {cause}"),
            Self::NoStartParameters(processor) => {
                write!(
                    f,
                    "the start parameters of {processor:?} are absent or ambiguous"
                )
            }
            Self::UnknownCopy(processor, address) => {
                write!(
                    f,
                    "{processor:?} copies code to the unknown address {address:#010x}"
                )
            }
            Self::UnknownOverlay(id) => write!(f, "overlay {id} is not part of this game"),
            Self::UnreadableOverlay(id) => {
                write!(
                    f,
                    "overlay {id} is compressed or differs from its announced size"
                )
            }
            Self::UnreadableImage(module) => {
                write!(
                    f,
                    "{module} is empty, misaligned or beyond the address space"
                )
            }
            Self::Overlap(left, right) => write!(f, "{left} and {right} overlap in memory"),
            Self::EntryOutside(module, address) => {
                write!(f, "the entry point {address:#010x} is outside {module}")
            }
            Self::OtherRegion { expected, found } => {
                let (expected, found) = (expected.code(), found.code());
                write!(
                    f,
                    "a ROM of region {expected} is expected, this one is {found}"
                )
            }
            Self::Io { path, cause } => write!(f, "{}: {cause}", path.display()),
            Self::Refused(reasons) => {
                let shown = reasons.get(..SHOWN_REFUSALS).unwrap_or(reasons);
                write!(f, "{} refusals\n{}", reasons.len(), shown.join("\n"))
            }
        }
    }
}

impl std::error::Error for MapError {}

impl From<ExtractError> for MapError {
    fn from(value: ExtractError) -> Self {
        Self::Extract(value)
    }
}

impl From<NdsError> for MapError {
    fn from(value: NdsError) -> Self {
        Self::Nds(value)
    }
}
