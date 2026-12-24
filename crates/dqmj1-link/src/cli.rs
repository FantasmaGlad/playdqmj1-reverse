use std::collections::BTreeSet;
use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

use dqmj1_map::image::Module;

use crate::symbols::is_name;

pub const VERSION: &str = concat!("dqmj1-link ", env!("CARGO_PKG_VERSION"));

const LINKS: [&str; 2] = ["module", "shift"];

pub const USAGE: &str = "\
usage: dqmj1-link hybrid   <rom.nds> <tree> <out.nds> --map <dir> [--witness[=<names>]]
       dqmj1-link module   <rom.nds> <tree> <out.nds> --map <dir> --module <name>... [--partial]
                           [--witness[=<names>]]
       dqmj1-link shift    <rom.nds> <tree> <out.nds> --map <dir> --module <name>... --by <bytes>
                           [--partial] [--witness[=<names>]]
       dqmj1-link data     <rom.nds> <tree> --map <dir>
       dqmj1-link original <rom.nds> <out.nds>
       dqmj1-link --help | --version

hybrid    Put the compiled functions of <tree>/build in the space of those that they replace
module    Link whole modules again: compiled functions first, then the original ones that have no
          source yet, every branch and every pointer aimed at their new place
shift     Do the same with <bytes> left free at the start of the longest run of functions
data      Write <tree>/rom/eur/data.txt: the data of each module and where it points to code
original  Build the ROM again from its parts, and refuse any difference

--map      The map directory of this repository
--witness  Count the runs of the functions that have a source, as many as the fast memory holds
           <names> chooses them: names with commas between them, or @<file> with one per line
--partial  Accept a module with functions that have no source yet, and name how many
--json     Print the result as JSON

A file that already has the name of an output is replaced.

hybrid, module and shift also write <out>.json: what was placed, and what changed in memory.

Exit status: 0 on success, 1 on a difference or a refusal, 2 on wrong arguments.";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    Help,
    Version,
    Original {
        rom: PathBuf,
        out: PathBuf,
    },
    Hybrid {
        paths: Paths,
        witness: Choice,
    },
    Module {
        paths: Paths,
        modules: BTreeSet<Module>,
        by: Option<u32>,
        partial: bool,
        witness: Choice,
    },
    Data {
        rom: PathBuf,
        tree: PathBuf,
        map: PathBuf,
    },
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub enum Choice {
    #[default]
    Nothing,
    Written,
    Names(BTreeSet<String>),
    File(PathBuf),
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
    modules: BTreeSet<Module>,
    by: Option<u32>,
    partial: bool,
    witness: Choice,
    as_json: bool,
}

pub fn parse(arguments: impl IntoIterator<Item = OsString>) -> Result<Command, UsageError> {
    let mut options = Options::default();
    let mut arguments = arguments.into_iter();
    while let Some(argument) = arguments.next() {
        match argument.to_str() {
            Some("--help" | "-h") => return Ok(plain(Action::Help)),
            Some("--version" | "-V") => return Ok(plain(Action::Version)),
            Some("--partial") => options.partial = true,
            Some("--json") => options.as_json = true,
            Some("--witness") => options.count(Choice::Written)?,
            Some(option) if option.starts_with("--witness=") => {
                options.count(choice(option.trim_start_matches("--witness="))?)?;
            }
            Some(name @ ("--map" | "--module" | "--by")) => {
                let value = arguments
                    .next()
                    .ok_or_else(|| wrong(format!("{name} needs a value")))?;
                options.set(name, &value)?;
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

fn choice(text: &str) -> Result<Choice, UsageError> {
    if let Some(path) = text.strip_prefix('@').filter(|path| !path.is_empty()) {
        return Ok(Choice::File(PathBuf::from(path)));
    }
    let names: BTreeSet<String> = text.split(',').map(str::to_owned).collect();
    if names.iter().all(|name| is_name(name)) {
        return Ok(Choice::Names(names));
    }
    Err(wrong(format!("--witness does not accept {text}")))
}

impl Options {
    fn count(&mut self, choice: Choice) -> Result<(), UsageError> {
        if self.witness == Choice::Nothing {
            self.witness = choice;
            return Ok(());
        }
        Err(wrong("--witness is given twice"))
    }

    fn set(&mut self, name: &str, value: &OsString) -> Result<(), UsageError> {
        let refused = || wrong(format!("{name} does not accept {}", value.display()));
        let text = value.to_str();
        let fresh = match name {
            "--map" => self.map.replace(PathBuf::from(value)).is_none(),
            "--by" => {
                let bytes = text.and_then(|text| text.parse::<u32>().ok());
                let bytes = bytes.filter(|bytes| *bytes > 0 && bytes.is_multiple_of(4));
                self.by.replace(bytes.ok_or_else(refused)?).is_none()
            }
            _ => {
                let module = text.and_then(Module::named);
                let module = module.filter(|module| crate::symbols::MODULES.contains(module));
                self.modules.insert(module.ok_or_else(refused)?)
            }
        };
        if fresh {
            Ok(())
        } else {
            Err(wrong(format!("{name} is given twice")))
        }
    }

    fn check(&self, name: &str) -> Result<(), UsageError> {
        let links = LINKS.contains(&name);
        if !links && !matches!(name, "hybrid" | "data" | "original") {
            return Err(wrong(format!("unknown command {name}")));
        }
        for (given, applies, option) in [
            (self.partial, links, "--partial"),
            (
                self.witness != Choice::Nothing,
                links || name == "hybrid",
                "--witness",
            ),
            (!self.modules.is_empty(), links, "--module"),
            (self.by.is_some(), name == "shift", "--by"),
            (self.map.is_some(), name != "original", "--map"),
        ] {
            let required = !matches!(option, "--witness" | "--partial");
            if given && !applies {
                return Err(wrong(format!("{option} does not apply to {name}")));
            }
            if !given && applies && required {
                return Err(wrong(format!("{name} needs {option}")));
            }
        }
        Ok(())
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
            ("data", [rom, tree]) => Ok(Action::Data {
                rom: rom.into(),
                tree: tree.into(),
                map,
            }),
            ("hybrid" | "module" | "shift", [rom, tree, out]) => {
                let paths = Paths {
                    rom: rom.into(),
                    tree: tree.into(),
                    out: out.into(),
                    map,
                };
                Ok(if LINKS.contains(&name) {
                    Action::Module {
                        paths,
                        modules: self.modules,
                        by: self.by,
                        partial: self.partial,
                        witness: self.witness,
                    }
                } else {
                    Action::Hybrid {
                        paths,
                        witness: self.witness,
                    }
                })
            }
            _ => Err(wrong(format!("wrong number of arguments for {name}"))),
        }
    }
}
