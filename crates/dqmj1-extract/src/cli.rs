use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

use crate::unpack::UnpackOptions;

pub const VERSION: &str = concat!(
    "dqmj1-extract ",
    env!("CARGO_PKG_VERSION"),
    "+",
    env!("DQMJ1_EXTRACT_REVISION")
);

pub const USAGE: &str = "\
usage: dqmj1-extract verify <rom.nds>
       dqmj1-extract tables <rom.nds> <out_dir>
       dqmj1-extract unpack <rom.nds> <out_dir> [--unpack-fpk]
       dqmj1-extract --help | --version

verify  Read every section of the ROM, print its counts and its SHA-256
tables  Write the sixteen tables read by playdqmj1-server, and manifest.json
unpack  Write every file of the ROM, --unpack-fpk adds the content of FPK archives

<out_dir> must be absent or empty. It appears once every file is written.
A run that is killed leaves .<out_dir>.partial-<pid> beside it, to be deleted by hand.
Exit status: 0 on success, 1 on failure, 2 on wrong arguments.";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Command {
    Help,
    Version,
    Verify {
        rom: PathBuf,
    },
    Tables {
        rom: PathBuf,
        out_dir: PathBuf,
    },
    Unpack {
        rom: PathBuf,
        out_dir: PathBuf,
        options: UnpackOptions,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UsageError(String);

impl fmt::Display for UsageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}\n{USAGE}", self.0)
    }
}

impl std::error::Error for UsageError {}

pub fn parse(args: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut words = Vec::new();
    let (mut help, mut version, mut unpack_fpk) = (false, false, false);
    for arg in args {
        match arg.to_str() {
            Some("--help" | "-h") => help = true,
            Some("--version" | "-V") => version = true,
            Some("--unpack-fpk") => unpack_fpk = true,
            _ if arg.as_encoded_bytes().starts_with(b"-") => {
                return Err(UsageError(format!("unknown option {}", arg.display())));
            }
            _ => words.push(arg),
        }
    }
    if help {
        return Ok(Command::Help);
    }
    if version {
        return Ok(Command::Version);
    }
    let mut words = words.into_iter();
    let name = words
        .next()
        .ok_or_else(|| UsageError("a command is required".to_owned()))?;
    let command = match name.to_str() {
        Some("verify") => {
            let [rom] = operands(words, ["<rom.nds>"])?;
            Command::Verify { rom }
        }
        Some("tables") => {
            let [rom, out_dir] = operands(words, ["<rom.nds>", "<out_dir>"])?;
            Command::Tables { rom, out_dir }
        }
        Some("unpack") => {
            let [rom, out_dir] = operands(words, ["<rom.nds>", "<out_dir>"])?;
            let options = UnpackOptions { unpack_fpk };
            return Ok(Command::Unpack {
                rom,
                out_dir,
                options,
            });
        }
        _ => return Err(UsageError(format!("unknown command {}", name.display()))),
    };
    if unpack_fpk {
        let message = format!("--unpack-fpk does not apply to {}", name.display());
        return Err(UsageError(message));
    }
    Ok(command)
}

fn operands<const N: usize>(
    mut words: impl Iterator<Item = OsString>,
    names: [&str; N],
) -> Result<[PathBuf; N], UsageError> {
    let mut found = [const { PathBuf::new() }; N];
    for (operand, name) in found.iter_mut().zip(names) {
        *operand = words
            .next()
            .map(PathBuf::from)
            .ok_or_else(|| UsageError(format!("{name} is missing")))?;
    }
    match words.next() {
        None => Ok(found),
        Some(extra) => Err(UsageError(format!(
            "unexpected argument {}",
            extra.display()
        ))),
    }
}
