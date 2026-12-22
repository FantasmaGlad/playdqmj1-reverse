use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

pub const VERSION: &str = concat!(
    "dqmj1-inspect ",
    env!("CARGO_PKG_VERSION"),
    " with playdqmj1-core ",
    env!("PLAYDQMJ1_CORE_REV")
);

pub const USAGE: &str = "\
usage: dqmj1-inspect header <rom.nds>
       dqmj1-inspect overlays <rom.nds>
       dqmj1-inspect files <rom.nds> [--ext <suffix>]
       dqmj1-inspect fpk <rom.nds> <path>
       dqmj1-inspect sdat <rom.nds>
       dqmj1-inspect drive <rom.nds>
       dqmj1-inspect --help | --version

header    Print the header of the ROM
overlays  List the overlays of the main processor
files     List the files, --ext keeps the paths that end with the suffix
fpk       List the content of an FPK archive of the ROM
sdat      Count the sections of the sound archive
drive     Answer the requests of the comparison bench, one per line

Exit status: 0 on success, 1 on failure, 2 on wrong arguments.";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum View {
    Header,
    Overlays,
    Files { suffix: Option<String> },
    Archive { path: String },
    Sounds,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Command {
    Help,
    Version,
    Show { rom: PathBuf, view: View },
    Drive { rom: PathBuf },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UsageError(String);

impl fmt::Display for UsageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}\n{USAGE}", self.0)
    }
}

impl std::error::Error for UsageError {}

fn refuse<T>(message: impl Into<String>) -> Result<T, UsageError> {
    Err(UsageError(message.into()))
}

fn text(word: &OsString) -> Result<String, UsageError> {
    match word.to_str() {
        Some(text) => Ok(text.to_owned()),
        None => refuse(format!("{} is not a name of the ROM", word.display())),
    }
}

pub fn parse(args: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut words = Vec::new();
    let mut suffix = None;
    let mut args = args.into_iter();
    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--help" | "-h") => return Ok(Command::Help),
            Some("--version" | "-V") => return Ok(Command::Version),
            Some("--ext") => match args.next() {
                Some(wanted) => suffix = Some(text(&wanted)?),
                None => return refuse("--ext needs a suffix"),
            },
            _ if arg.as_encoded_bytes().starts_with(b"-") => {
                return refuse(format!("unknown option {}", arg.display()));
            }
            _ => words.push(arg),
        }
    }
    let Some((name, operands)) = words.split_first() else {
        return refuse("a command is required");
    };
    if suffix.is_some() && name != "files" {
        return refuse(format!("--ext does not apply to {}", name.display()));
    }
    let Some((rom, rest)) = operands.split_first() else {
        return refuse("<rom.nds> is missing");
    };
    let rom = PathBuf::from(rom);
    let (view, rest) = match (name.to_str(), rest) {
        (Some("header"), rest) => (View::Header, rest),
        (Some("overlays"), rest) => (View::Overlays, rest),
        (Some("files"), rest) => (View::Files { suffix }, rest),
        (Some("sdat"), rest) => (View::Sounds, rest),
        (Some("fpk"), []) => return refuse("<path> is missing"),
        (Some("fpk"), [path, rest @ ..]) => (View::Archive { path: text(path)? }, rest),
        (Some("drive"), []) => return Ok(Command::Drive { rom }),
        (Some("drive"), [extra, ..]) => {
            return refuse(format!("unexpected argument {}", extra.display()));
        }
        _ => return refuse(format!("unknown command {}", name.display())),
    };
    match rest {
        [] => Ok(Command::Show { rom, view }),
        [extra, ..] => refuse(format!("unexpected argument {}", extra.display())),
    }
}
