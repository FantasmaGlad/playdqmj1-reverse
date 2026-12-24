use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use super::types::{Declared, Shape, Signature};
use super::{elf, entries};
use crate::MapError;
use crate::check::Charted;
use crate::check::Key;
use crate::facts::read_digits;
use crate::files::{read_file, read_text};
use crate::flow::MODULES;
use crate::image::Module;

pub const SYMBOLS: &str = "rom/eur";
const MAX_OBJECTS: usize = 4_096;

#[derive(Debug)]
pub struct Typed<T> {
    pub name: String,
    pub object: usize,
    pub shape: T,
}

#[derive(Debug, Default)]
pub struct Tree {
    pub objects: Vec<Declared>,
    pub variables: BTreeMap<Key, Typed<Shape>>,
    pub functions: BTreeMap<Key, Typed<Signature>>,
    pub names: BTreeMap<String, Key>,
    pub written: BTreeSet<Key>,
}

pub fn refused(path: &Path, reason: impl AsRef<str>) -> MapError {
    MapError::Refused(vec![format!("{}: {}", path.display(), reason.as_ref())])
}

impl Tree {
    pub fn read(root: &Path, objects: &Path, charted: &Charted) -> Result<Self, MapError> {
        let mut tree = Self::default();
        let mut paths = Vec::new();
        find_objects(objects, &mut paths)?;
        paths.sort();
        for path in &paths {
            let file = read_file(path)?;
            let object = elf::read(&file).map_err(|reason| refused(path, reason))?;
            let declared = entries::entries(&object).and_then(Declared::read);
            let declared = declared
                .ok_or_else(|| refused(path, "holds debug information that is not read"))?;
            tree.objects.push(declared);
        }
        if tree.objects.is_empty() {
            return Err(refused(objects, "holds no object"));
        }
        let mut names = 0;
        for module in MODULES {
            let path = root.join(SYMBOLS).join(format!("{module}.sym"));
            if !fs::exists(&path).map_err(MapError::at(&path))? {
                continue;
            }
            for (name, address) in read_symbols(&path)? {
                names += 1;
                tree.place(&path, charted, (module, address), &name)?;
            }
        }
        if names == 0 {
            return Err(refused(&root.join(SYMBOLS), "holds no symbol"));
        }
        Ok(tree)
    }

    fn place(
        &mut self,
        path: &Path,
        charted: &Charted,
        key: Key,
        name: &str,
    ) -> Result<(), MapError> {
        if self.names.contains_key(name) {
            return Err(refused(path, format!("{name} already names a function")));
        }
        let functions = charted.get(&key.0).map(|facts| &facts.functions);
        let opens = functions.is_some_and(|functions| {
            let found = functions.binary_search_by_key(&key.1, |known| known.span.address);
            found.is_ok()
        });
        let twice = || refused(path, format!("{name} has two types in the objects"));
        if opens {
            self.names.insert(name.to_owned(), key);
            if self
                .objects
                .iter()
                .any(|object| object.written.contains(name))
            {
                self.written.insert(key);
            }
            let found = declared(&self.objects, |object| object.functions.get(name));
            if let Some(typed) = found.map_err(|()| twice())? {
                self.functions.insert(key, typed.named(name));
            }
        } else {
            let found = declared(&self.objects, |object| object.variables.get(name));
            if let Some(typed) = found.map_err(|()| twice())? {
                self.variables.insert(key, typed.named(name));
            }
        }
        Ok(())
    }

    pub fn variable_over(&self, module: Module, address: u32) -> Option<(u32, &Typed<Shape>)> {
        let mut before = self.variables.range(..=(module, address)).rev();
        let (key, typed) = before.next().filter(|(key, _)| key.0 == module)?;
        let size = typed.shape.size().unwrap_or(1);
        (address - key.1 < size).then_some((key.1, typed))
    }
}

impl<T> Typed<T> {
    fn named(self, name: &str) -> Self {
        Self {
            name: name.to_owned(),
            ..self
        }
    }
}

trait Alike {
    fn is_like(&self, other: &Self) -> bool;
}

impl Alike for Shape {
    fn is_like(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Pointer(one), Self::Pointer(other)) => one.is_some() == other.is_some(),
            (
                Self::Array { count, item },
                Self::Array {
                    count: theirs,
                    item: other,
                },
            ) => (count == theirs || count.is_none() || theirs.is_none()) && item.is_like(other),
            (
                Self::Group { size, members, .. },
                Self::Group {
                    size: theirs,
                    members: others,
                    ..
                },
            ) => {
                let mut pairs = members.iter().zip(others);
                size == theirs
                    && members.len() == others.len()
                    && pairs.all(|(one, other)| {
                        (&one.name, one.offset, one.bits) == (&other.name, other.offset, other.bits)
                            && one.shape.is_like(&other.shape)
                    })
            }
            _ => self == other,
        }
    }
}

impl Alike for Signature {
    fn is_like(&self, other: &Self) -> bool {
        let results = self.result.is_like(&other.result);
        let mut pairs = self.parameters.iter().zip(&other.parameters);
        results
            && self.parameters.len() == other.parameters.len()
            && pairs.all(|(one, other)| one.is_like(other))
    }
}

fn declared<'a, T: Alike + Clone + 'a>(
    objects: &'a [Declared],
    find: impl Fn(&'a Declared) -> Option<&'a T>,
) -> Result<Option<Typed<T>>, ()> {
    let mut known: Option<Typed<T>> = None;
    for (object, declared) in objects.iter().enumerate() {
        let Some(shape) = find(declared) else {
            continue;
        };
        match &known {
            Some(known) if !known.shape.is_like(shape) => return Err(()),
            Some(_) => {}
            None => {
                known = Some(Typed {
                    name: String::new(),
                    object,
                    shape: shape.clone(),
                });
            }
        }
    }
    Ok(known)
}

fn find_objects(directory: &Path, found: &mut Vec<PathBuf>) -> Result<(), MapError> {
    for entry in fs::read_dir(directory).map_err(MapError::at(directory))? {
        let entry = entry.map_err(MapError::at(directory))?;
        let path = entry.path();
        if entry.file_type().map_err(MapError::at(&path))?.is_dir() {
            find_objects(&path, found)?;
        } else if path.extension().is_some_and(|extension| extension == "o") {
            found.push(path);
        }
        if found.len() > MAX_OBJECTS {
            return Err(refused(directory, "holds too many objects"));
        }
    }
    Ok(())
}

fn read_symbols(path: &Path) -> Result<Vec<(String, u32)>, MapError> {
    let mut found: Vec<(String, u32)> = Vec::new();
    for (index, line) in read_text(path)?.lines().enumerate() {
        let refuse = |reason: &str| refused(path, format!("line {}: {reason}", index + 1));
        let (name, address) = line.split_once(' ').ok_or_else(|| refuse("no address"))?;
        let address = read_digits(address);
        let address = address.ok_or_else(|| refuse("the address is not 0x and eight digits"))?;
        let word = |byte: u8| byte.is_ascii_alphanumeric() || byte == b'_';
        if name.is_empty() || !name.bytes().all(word) {
            return Err(refuse("the name is not a word"));
        }
        if found.last().is_some_and(|(_, before)| *before > address) {
            return Err(refuse("the addresses are not sorted"));
        }
        if found.iter().any(|(known, _)| known == name) {
            return Err(refuse("the name is given twice"));
        }
        found.push((name.to_owned(), address));
    }
    Ok(found)
}
