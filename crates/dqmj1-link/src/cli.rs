use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

pub const VERSION: &str = concat!("dqmj1-link ", env!("CARGO_PKG_VERSION"));

pub const USAGE: &str = "\
usage: dqmj1-link original <rom.nds> <out.nds>
       dqmj1-link --help | --version

original  Build the ROM again from its parts, and refuse any difference

--json  Print the result as JSON

A file that already has the name of an output is replaced.

Exit status: 0 on success, 1 on a difference or a refusal, 2 on wrong arguments.";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    Help,
    Version,
    Original { rom: PathBuf, out: PathBuf },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Command {
    pub action: Action,
    pub as_json: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UsageError(String);

impl fmt::Display for UsageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}\n{USAGE}", self.0)
    }
}

impl std::error::Error for UsageError {}

fn wrong(reason: impl Into<String>) -> UsageError {
    UsageError(reason.into())
}

#[derive(Debug, Default)]
struct Options {
    words: Vec<OsString>,
    as_json: bool,
}

pub fn parse(arguments: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut options = Options::default();
    for argument in arguments {
        match argument.to_str() {
            Some("--help" | "-h") => return Ok(plain(Action::Help)),
            Some("--version" | "-V") => return Ok(plain(Action::Version)),
            Some("--json") => options.as_json = true,
            _ if argument.as_encoded_bytes().starts_with(b"-") => {
                return Err(wrong(format!("unexpected option {}", argument.display())));
            }
            _ => options.words.push(argument),
        }
    }
    let as_json = options.as_json;
    let action = options.action()?;
    Ok(Command { action, as_json })
}

const fn plain(action: Action) -> Command {
    Command {
        action,
        as_json: false,
    }
}

impl Options {
    fn action(self) -> Result<Action, UsageError> {
        let words = self.words.split_first();
        let (name, words) = words.ok_or_else(|| wrong("a command is missing"))?;
        match (name.to_str().unwrap_or_default(), words) {
            ("original", [rom, out]) => Ok(Action::Original {
                rom: rom.into(),
                out: out.into(),
            }),
            ("original", _) => Err(wrong("wrong number of arguments for original")),
            (name, _) => Err(wrong(format!("unknown command {name}"))),
        }
    }
}
