use std::ffi::{OsStr, OsString};
use std::fmt;
use std::path::PathBuf;

pub const VERSION: &str = concat!("dqmj1-map ", env!("CARGO_PKG_VERSION"));

pub const USAGE: &str = "\
usage: dqmj1-map facts <rom.nds> <map_dir> [--jpn <rom.nds>]
       dqmj1-map check <map_dir> [--rom <rom.nds> [--jpn <rom.nds>]]
       dqmj1-map accesses <map_dir> <tree_dir> [--objects <dir>] [--json]
       dqmj1-map status <map_dir>
       dqmj1-map images <rom.nds> <out_dir>
       dqmj1-map decode <rom.nds> <module>
       dqmj1-map compare <rom.nds> <functions.txt>...
       dqmj1-map pseudocode <map_dir> <out_dir> <module.txt>...
       dqmj1-map --help | --version

facts       Find the functions of the European ROM and write <map_dir>/<module>/facts.json, then
            flow.json for the ARM9: what each function receives, leaves and never reaches, and
            accesses.json: the memory that it reaches
check       Refuse a map that breaks its schema or its rules, --rom also compares it with the ROM
accesses    Refuse a structure that an access of the map contradicts. The types come from the
            objects compiled with -g in <tree_dir>/debug, or in --objects, the addresses from
            <tree_dir>/rom/eur/<module>.sym. A line of <tree_dir>/rom/eur/justified.txt excuses
            one refusal: access <function> 0x<address> <field> <motive> : <proof>, as printed
status      Write <map_dir>/status.json again from the map alone, for a new core revision
images      Write every module as it is in memory, and layout.txt, for Ghidra
decode      Print the instructions of a module, one per line
compare     List every difference with the functions found by Ghidra
pseudocode  Write <out_dir>/<module>/<address>.c for the functions of the game, from what Ghidra
            decompiled, or refuse everything and write nothing

--jpn also pairs the functions of the Japanese ROM that have the same signature.
Without it, facts refuses to replace a map that holds such pairs.

Exit status: 0 on success, 1 on failure, 2 on wrong arguments.";

const OBJECTS: &str = "debug";

const COMMANDS: [&str; 8] = [
    "facts",
    "accesses",
    "check",
    "status",
    "images",
    "decode",
    "compare",
    "pseudocode",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Command {
    Help,
    Version,
    Facts {
        rom: PathBuf,
        map: PathBuf,
        japan: Option<PathBuf>,
    },
    Check {
        map: PathBuf,
        rom: Option<PathBuf>,
        japan: Option<PathBuf>,
    },
    Accesses {
        map: PathBuf,
        tree: PathBuf,
        objects: PathBuf,
        json: bool,
    },
    Status {
        map: PathBuf,
    },
    Images {
        rom: PathBuf,
        out: PathBuf,
    },
    Decode {
        rom: PathBuf,
        module: String,
    },
    Compare {
        rom: PathBuf,
        others: Vec<PathBuf>,
    },
    Pseudocode {
        map: PathBuf,
        out: PathBuf,
        raw: Vec<PathBuf>,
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

#[derive(Debug, Default)]
struct Options {
    rom: Option<PathBuf>,
    japan: Option<PathBuf>,
    objects: Option<PathBuf>,
    json: bool,
}

pub fn parse(args: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut words = Vec::new();
    let mut options = Options::default();
    let mut args = args.into_iter();
    while let Some(arg) = args.next() {
        let slot = match arg.to_str() {
            Some("--help" | "-h") => return Ok(Command::Help),
            Some("--version" | "-V") => return Ok(Command::Version),
            Some("--json") if !options.json => {
                options.json = true;
                continue;
            }
            Some("--rom") if options.rom.is_none() => &mut options.rom,
            Some("--objects") if options.objects.is_none() => &mut options.objects,
            Some("--jpn") if options.japan.is_none() => &mut options.japan,
            _ if arg.as_encoded_bytes().starts_with(b"-") => {
                return Err(UsageError(format!("unexpected option {}", arg.display())));
            }
            _ => {
                words.push(arg);
                continue;
            }
        };
        let wanted = if arg == "--objects" {
            "<dir>"
        } else {
            "<rom.nds>"
        };
        let path = args.next().ok_or_else(|| missing(wanted))?;
        *slot = Some(PathBuf::from(path));
    }
    let (name, words) = words.split_first().ok_or_else(|| missing("a command"))?;
    let refused = |reason: &str| UsageError(format!("{reason} {}", name.display()));
    if options.rom.is_some() && name != "check" {
        return Err(refused("--rom does not apply to"));
    }
    if options.japan.is_some() && name != "facts" && options.rom.is_none() {
        return Err(refused("--jpn does not apply to this use of"));
    }
    if options.objects.is_some() && name != "accesses" {
        return Err(refused("--objects does not apply to"));
    }
    if options.json && name != "accesses" {
        return Err(refused("--json does not apply to"));
    }
    if !name.to_str().is_some_and(|name| COMMANDS.contains(&name)) {
        return Err(refused("unknown command"));
    }
    command(name, words, options).ok_or_else(|| refused("wrong number of arguments for"))
}

fn command(name: &OsStr, words: &[OsString], options: Options) -> Option<Command> {
    let Options {
        rom,
        japan,
        objects,
        json,
    } = options;
    Some(match (name.to_str()?, words) {
        ("facts", [rom, map]) => Command::Facts {
            rom: rom.into(),
            map: map.into(),
            japan,
        },
        ("check", [map]) => Command::Check {
            map: map.into(),
            rom,
            japan,
        },
        ("accesses", [map, tree]) => Command::Accesses {
            map: map.into(),
            tree: tree.into(),
            objects: objects.unwrap_or_else(|| PathBuf::from(tree).join(OBJECTS)),
            json,
        },
        ("status", [map]) => Command::Status { map: map.into() },
        ("images", [rom, out]) => Command::Images {
            rom: rom.into(),
            out: out.into(),
        },
        ("decode", [rom, module]) => Command::Decode {
            rom: rom.into(),
            module: module.to_str()?.to_owned(),
        },
        ("compare", [rom, others @ ..]) if !others.is_empty() => Command::Compare {
            rom: rom.into(),
            others: others.iter().map(PathBuf::from).collect(),
        },
        ("pseudocode", [map, out, raw @ ..]) if !raw.is_empty() => Command::Pseudocode {
            map: map.into(),
            out: out.into(),
            raw: raw.iter().map(PathBuf::from).collect(),
        },
        _ => return None,
    })
}

fn missing(name: &str) -> UsageError {
    UsageError(format!("{name} is missing"))
}
