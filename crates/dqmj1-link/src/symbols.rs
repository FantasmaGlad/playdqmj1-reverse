use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use dqmj1_map::files::read_text;
use dqmj1_map::image::Module;

use crate::LinkError;
use crate::chart::{Chart, Function, Place};
use crate::error::Refusals;

pub const MODULES: [Module; 5] = [
    Module::Arm9,
    Module::Arm9Itcm,
    Module::Overlay0,
    Module::Overlay1,
    Module::Overlay2,
];
const MAX_NAME_BYTES: usize = 128;
const ADDRESS_DIGITS: usize = 8;
pub const COMPILER_SUPPORT: &str = "__aeabi_";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Symbol {
    pub place: Place,
    pub pointer: u32,
    pub is_function: bool,
}

#[derive(Debug, Default)]
pub struct Symbols {
    by_name: BTreeMap<String, Symbol>,
    by_place: BTreeMap<Place, String>,
}

pub fn region_directory(tree: &Path) -> PathBuf {
    tree.join("rom").join("eur")
}

impl Symbols {
    pub fn open(tree: &Path, chart: &Chart) -> Result<Self, LinkError> {
        let mut symbols = Self::default();
        let mut refusals = Refusals::default();
        for module in MODULES {
            let path = region_directory(tree).join(format!("{module}.sym"));
            if fs::exists(&path).map_err(LinkError::at(&path))? {
                symbols.read(module, &path, chart, &mut refusals)?;
            } else {
                refusals.add(format!("{}: missing", path.display()));
            }
        }
        refusals.into_result()?;
        Ok(symbols)
    }

    fn read(
        &mut self,
        module: Module,
        path: &Path,
        chart: &Chart,
        refusals: &mut Refusals,
    ) -> Result<(), LinkError> {
        let text = read_text(path)?;
        let mut last = None;
        for (line, number) in text.split_inclusive('\n').zip(1..) {
            let known = match line.strip_suffix('\n') {
                Some(line) => self.line(module, line, last.as_ref(), chart),
                None => Err("the last line is cut".to_owned()),
            };
            match known {
                Ok(symbol) => last = Some(symbol),
                Err(reason) => refusals.add(format!("{}:{number}: {reason}", path.display())),
            }
        }
        Ok(())
    }

    fn line(
        &mut self,
        module: Module,
        line: &str,
        last: Option<&(u32, String)>,
        chart: &Chart,
    ) -> Result<(u32, String), String> {
        let (name, address) = line
            .split_once(' ')
            .ok_or("a name and an address are expected")?;
        if !is_name(name) {
            return Err(format!("{name:?} is not a name"));
        }
        let address = read_address(address).ok_or("the address is not 0x and eight digits")?;
        if let Some((before, other)) = last {
            if (*before, other.as_str()) > (address, name) {
                return Err(format!("{name} is not sorted"));
            }
            let is_support = |name: &str| name.starts_with(COMPILER_SUPPORT);
            if *before == address && name != other && !(is_support(name) && is_support(other)) {
                return Err(format!("{other} and {name} share {address:#010x}"));
            }
        }
        if !chart.covers(module, address) {
            return Err(format!("{address:#010x} is outside {module}"));
        }
        let place = (module, address);
        let function = chart.function(place);
        let symbol = Symbol {
            place,
            pointer: function.map_or(address, Function::pointer),
            is_function: function.is_some(),
        };
        if self.by_name.insert(name.to_owned(), symbol).is_some() {
            return Err(format!("{name} has two addresses"));
        }
        self.by_place
            .entry(place)
            .or_insert_with(|| name.to_owned());
        Ok((address, name.to_owned()))
    }

    pub fn get(&self, name: &str) -> Option<Symbol> {
        self.by_name.get(name).copied()
    }

    pub fn name_of(&self, (module, address): Place) -> String {
        let unnamed = || format!("{}_{address:08x}", module.name().replace('-', "_"));
        let name = self.by_place.get(&(module, address));
        name.cloned().unwrap_or_else(unnamed)
    }

    pub fn inside(&self, module: Module, start: u32, end: u32) -> impl Iterator<Item = u32> {
        let places = self.by_place.range((module, start)..(module, end));
        places.map(|(place, _)| place.1)
    }
}

pub fn is_name(name: &str) -> bool {
    let mut letters = name.bytes();
    letters
        .next()
        .is_some_and(|first| first.is_ascii_alphabetic() || first == b'_')
        && letters.all(|letter| letter.is_ascii_alphanumeric() || letter == b'_')
        && name.len() <= MAX_NAME_BYTES
}

fn read_address(text: &str) -> Option<u32> {
    let digits = text.strip_prefix("0x")?;
    let digit = |digit: u8| digit.is_ascii_digit() || (b'a'..=b'f').contains(&digit);
    let written = digits.len() == ADDRESS_DIGITS && digits.bytes().all(digit);
    written.then(|| u32::from_str_radix(digits, 16).ok())?
}
