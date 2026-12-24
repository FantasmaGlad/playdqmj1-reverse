use std::fmt;
use std::io;
use std::path::{Path, PathBuf};

use dqmj1_map::MapError;
use playdqmj1_core::nds::NdsError;

const SHOWN_REFUSALS: usize = 50;

#[derive(Debug)]
pub enum LinkError {
    Io { path: PathBuf, cause: io::Error },
    Map(MapError),
    Rom(NdsError),
    OtherRom { expected: String, found: String },
    Tool { program: String, reason: String },
    Refused(Vec<String>),
}

impl LinkError {
    pub fn at(path: &Path) -> impl FnOnce(io::Error) -> Self {
        let path = path.to_path_buf();
        |cause| Self::Io { path, cause }
    }

    pub fn refused(reason: impl Into<String>) -> Self {
        Self::Refused(vec![reason.into()])
    }
}

impl fmt::Display for LinkError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io { path, cause } => write!(f, "{}: {cause}", path.display()),
            Self::Map(cause) => write!(f, "map: {cause}"),
            Self::Rom(cause) => write!(f, "invalid ROM: {cause}"),
            Self::OtherRom { expected, found } => {
                write!(f, "this ROM is {found}, {expected} is expected")
            }
            Self::Tool { program, reason } => write!(f, "{program}: {reason}"),
            Self::Refused(reasons) => {
                let shown = reasons.get(..SHOWN_REFUSALS).unwrap_or(reasons);
                let count = reasons.len();
                let word = if count == 1 { "refusal" } else { "refusals" };
                write!(f, "{count} {word}\n{}", shown.join("\n"))
            }
        }
    }
}

impl std::error::Error for LinkError {}

impl From<MapError> for LinkError {
    fn from(value: MapError) -> Self {
        Self::Map(value)
    }
}

impl From<NdsError> for LinkError {
    fn from(value: NdsError) -> Self {
        Self::Rom(value)
    }
}

#[derive(Debug, Default)]
pub struct Refusals(Vec<String>);

impl Refusals {
    pub fn add(&mut self, reason: impl Into<String>) {
        self.0.push(reason.into());
    }

    pub fn into_result(self) -> Result<(), LinkError> {
        if self.0.is_empty() {
            Ok(())
        } else {
            Err(LinkError::Refused(self.0))
        }
    }
}
