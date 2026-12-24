use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

pub const VERSION: &str = concat!("dqmj1-link ", env!("CARGO_PKG_VERSION"));

pub const USAGE: &str = "\
usage: dqmj1-link hybrid   <rom.nds> <tree> <out.nds> --map <dir>
       dqmj1-link original <rom.nds> <out.nds>
       dqmj1-link --help | --version

hybrid    Put the compiled functions of <tree>/build in the space of those that they replace
original  Build the ROM again from its parts, and refuse any difference

--map      The map directory of this repository
--json     Print the result as JSON

A file that already has the name of an output is replaced.

hybrid also writes <out>.json: what was placed, and what changed in memory.

Exit status: 0 on success, 1 on a difference or a refusal, 2 on wrong arguments.";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    Help,
    Version,
    Original { rom: PathBuf, out: PathBuf },
    Hybrid { paths: Paths },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Paths {
    pub rom: PathBuf,
    pub tree: PathBuf,
    pub out: PathBuf,
    pub map: PathBuf,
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
    map: Option<PathBuf>,
    as_json: bool,
}

pub fn parse(arguments: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut options = Options::default();
    let mut arguments = arguments.into_iter();
    while let Some(argument) = arguments.next() {
        match argument.to_str() {
            Some("--help" | "-h") => return Ok(plain(Action::Help)),
            Some("--version" | "-V") => return Ok(plain(Action::Version)),
            Some("--json") => options.as_json = true,
            Some("--map") => {
                let value = arguments
                    .next()
                    .ok_or_else(|| wrong("--map needs a value"))?;
                options.set(value)?;
            }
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
    fn set(&mut self, map: OsString) -> Result<(), UsageError> {
        if self.map.replace(PathBuf::from(map)).is_some() {
            return Err(wrong("--map is given twice"));
        }
        Ok(())
    }

    fn check(&self, name: &str) -> Result<(), UsageError> {
        if !matches!(name, "hybrid" | "original") {
            return Err(wrong(format!("unknown command {name}")));
        }
        match (name, self.map.is_some()) {
            ("hybrid", false) => Err(wrong("hybrid needs --map")),
            ("original", true) => Err(wrong("--map does not apply to original")),
            _ => Ok(()),
        }
    }

    fn action(self) -> Result<Action, UsageError> {
        let words = self.words.split_first();
        let (name, words) = words.ok_or_else(|| wrong("a command is missing"))?;
        let name = name.to_str().unwrap_or_default();
        self.check(name)?;
        let map = self.map.unwrap_or_default();
        match (name, words) {
            ("original", [rom, out]) => Ok(Action::Original {
                rom: rom.into(),
                out: out.into(),
            }),
            ("hybrid", [rom, tree, out]) => Ok(Action::Hybrid {
                paths: Paths {
                    rom: rom.into(),
                    tree: tree.into(),
                    out: out.into(),
                    map,
                },
            }),
            _ => Err(wrong(format!("wrong number of arguments for {name}"))),
        }
    }
}
