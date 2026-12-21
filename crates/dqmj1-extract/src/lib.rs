pub mod digest;
pub mod unpack;
pub mod verify;

use std::fmt;

use playdqmj1_core::nds::NdsError;

#[derive(Debug)]
pub enum ExtractError {
    Io(std::io::Error),
    Nds(NdsError),
    InvalidPath(String),
    Usage(String),
}

impl fmt::Display for ExtractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(err) => write!(f, "io error: {err}"),
            Self::Nds(err) => write!(f, "nds error: {err}"),
            Self::InvalidPath(path) => write!(f, "unsafe archive path rejected: {path}"),
            Self::Usage(msg) => write!(f, "{msg}"),
        }
    }
}

impl std::error::Error for ExtractError {}

impl From<std::io::Error> for ExtractError {
    fn from(value: std::io::Error) -> Self {
        Self::Io(value)
    }
}

impl From<NdsError> for ExtractError {
    fn from(value: NdsError) -> Self {
        Self::Nds(value)
    }
}
