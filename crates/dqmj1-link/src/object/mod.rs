pub mod elf;
mod select;
mod tree;

use std::collections::{BTreeMap, BTreeSet};

use dqmj1_map::image::Module;

use crate::chart::{Chart, Place};
use crate::symbols::is_name;
use elf::{Binding, Elf, Home, Kind, Section};

pub use select::{Objects, open};

pub const ABSOLUTE_WORD: u8 = 2;
pub const THUMB_CALL: u8 = 10;
pub const ARM_CALL: u8 = 28;
pub const ARM_JUMP: u8 = 29;
pub const EXCHANGE_MARK: u8 = 40;
const RELOCATIONS: [u8; 5] = [ABSOLUTE_WORD, THUMB_CALL, ARM_CALL, ARM_JUMP, EXCHANGE_MARK];
const CODE: &str = ".text";
const CONSTANTS: &str = ".rodata";
const BESIDE: [&str; 9] = [
    "",
    ".comment",
    ".ARM.attributes",
    ".note.GNU-stack",
    ".symtab",
    ".strtab",
    ".shstrtab",
    ".rel",
    ".debug",
];
const COMPILER_SUPPORT: [&str; 4] = ["memcpy", "memmove", "memset", "memcmp"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Export {
    pub name: String,
    pub section: usize,
    pub value: u32,
    pub place: Option<Place>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Object {
    pub path: String,
    pub bytes: Vec<u8>,
    pub elf: Elf,
    pub module: Module,
    pub exports: Vec<Export>,
    pub needs: BTreeSet<String>,
}

impl Object {
    pub fn is_common(&self) -> bool {
        self.exports.iter().all(|export| export.place.is_none())
    }

    pub fn constants(&self, piece: &Section) -> Option<String> {
        let name = &piece.name;
        belongs(name, CONSTANTS).then(|| format!("{}.o {name}", self.path))
    }

    pub fn pieces(&self) -> impl Iterator<Item = (usize, &Section)> {
        let sections = self.elf.sections.iter().enumerate();
        sections.filter(|(_, section)| is_loaded(section))
    }
}

pub fn is_loaded(section: &Section) -> bool {
    section.flags & elf::ALLOCATED != 0 && section.size > 0
}

fn belongs(name: &str, family: &str) -> bool {
    let rest = name.strip_prefix(family);
    rest.is_some_and(|rest| rest.is_empty() || (!family.is_empty() && rest.starts_with(['.', '_'])))
}

fn section_defects(elf: &Elf) -> Vec<String> {
    let mut defects = Vec::new();
    let mut seen = BTreeSet::new();
    for section in &elf.sections {
        let name = &section.name;
        if !is_loaded(section) {
            let empty = section.flags & elf::ALLOCATED != 0;
            if !empty && !BESIDE.iter().any(|family| belongs(name, family)) {
                defects.push(format!("section {name:?} is not expected"));
            }
            continue;
        }
        let known = belongs(name, CODE) || belongs(name, CONSTANTS);
        let plain = section.kind == elf::PROGRAM_BITS
            && section.flags & (elf::WRITABLE | elf::GROUPED) == 0
            && name
                .bytes()
                .all(|letter| letter.is_ascii_alphanumeric() || b"._$".contains(&letter));
        if !known || !plain {
            defects.push(format!("section {name:?} is not expected"));
        }
        if !seen.insert(name) {
            defects.push(format!("section {name:?} appears twice"));
        }
        for relocation in &section.relocations {
            if !RELOCATIONS.contains(&relocation.kind) {
                let (kind, offset) = (relocation.kind, relocation.offset);
                defects.push(format!(
                    "{name}+{offset:#x}: relocation {kind} is not handled"
                ));
            }
        }
    }
    defects
}

struct Names {
    exports: Vec<Export>,
    needs: BTreeSet<String>,
}

fn names(elf: &Elf, defects: &mut Vec<String>) -> Names {
    let mut found = Names {
        exports: Vec::new(),
        needs: BTreeSet::new(),
    };
    for symbol in elf.symbols.iter().skip(1) {
        let name = &symbol.name;
        if symbol.binding == Binding::Local {
            if symbol.home == Home::Undefined {
                defects.push(format!("local symbol {name:?} is undefined"));
            }
            continue;
        }
        if symbol.binding == Binding::Weak || !is_name(name) {
            defects.push(format!("symbol {name:?} is weak or has no C name"));
            continue;
        }
        let section = match symbol.home {
            Home::Undefined => {
                found.needs.insert(name.clone());
                continue;
            }
            Home::Section(section) => section,
            Home::Absolute => {
                defects.push(format!("symbol {name} is absolute"));
                continue;
            }
        };
        let held = elf.sections.get(section).is_some_and(|held| {
            let end = (symbol.value & !1).checked_add(symbol.size);
            is_loaded(held) && belongs(&held.name, CODE) && end.is_some_and(|end| end <= held.size)
        });
        if !symbol.is_function || !held || symbol.size == 0 {
            defects.push(format!("{name} is not a function in a section of code"));
            continue;
        }
        found.exports.push(Export {
            name: name.clone(),
            section,
            value: symbol.value,
            place: None,
        });
    }
    found
        .exports
        .sort_by(|left, right| left.name.cmp(&right.name));
    found
}

fn supports_the_compiler(name: &str) -> bool {
    COMPILER_SUPPORT.contains(&name) || name.starts_with(crate::symbols::COMPILER_SUPPORT)
}

fn owner(
    names: &mut Names,
    symbols: &crate::symbols::Symbols,
    chart: &Chart,
) -> Result<Module, Vec<String>> {
    let mut defects = Vec::new();
    let mut modules = BTreeMap::new();
    let mut unknown = Vec::new();
    for export in &mut names.exports {
        let name = &export.name;
        match symbols.get(name) {
            Some(symbol) if chart.function(symbol.place).is_some() => {
                export.place = Some(symbol.place);
                modules
                    .entry(symbol.place.0)
                    .or_insert_with(|| name.clone());
            }
            Some(symbol) => {
                let (module, address) = symbol.place;
                defects.push(format!(
                    "{name}: {module} has no function at {address:#010x}"
                ));
            }
            None => unknown.push(name.clone()),
        }
    }
    if names.exports.is_empty() {
        defects.push("it defines no function".to_owned());
    }
    for name in &unknown {
        if !modules.is_empty() || !supports_the_compiler(name) {
            defects.push(format!("{name} is in no symbol file"));
        }
    }
    let homes: Vec<String> = modules
        .iter()
        .map(|(module, name)| format!("{name} in {module}"))
        .collect();
    if homes.len() > 1 {
        defects.push(format!(
            "it belongs to several modules: {}",
            homes.join(", ")
        ));
    }
    if defects.is_empty() {
        Ok(modules.into_keys().next().unwrap_or(Module::Arm9Itcm))
    } else {
        Err(defects)
    }
}

fn read(
    path: &str,
    mut bytes: Vec<u8>,
    symbols: &crate::symbols::Symbols,
    chart: &Chart,
) -> Result<Object, Vec<String>> {
    let elf = elf::read(&bytes).map_err(|cause| vec![cause.to_string()])?;
    if elf.kind != Kind::Relocatable {
        return Err(vec!["it is already linked".to_owned()]);
    }
    let mut defects = section_defects(&elf);
    let mut names = names(&elf, &mut defects);
    let module = match owner(&mut names, symbols, chart) {
        Ok(module) => module,
        Err(more) => {
            defects.extend(more);
            return Err(defects);
        }
    };
    if !defects.is_empty() {
        return Err(defects);
    }
    keep_repeated_texts(&elf, &mut bytes);
    Ok(Object {
        path: path.to_owned(),
        bytes,
        elf,
        module,
        exports: names.exports,
        needs: names.needs,
    })
}

fn keep_repeated_texts(elf: &Elf, bytes: &mut [u8]) {
    for section in elf
        .sections
        .iter()
        .filter(|section| section.flags & elf::MERGED != 0)
    {
        let start = section.header + elf::FLAGS_IN_SECTION;
        if let Some(place) = bytes.get_mut(start..start + 4) {
            place.copy_from_slice(&(section.flags & !elf::MERGED).to_le_bytes());
        }
    }
}
