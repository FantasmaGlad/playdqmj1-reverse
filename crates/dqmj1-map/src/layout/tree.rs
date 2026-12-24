use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use super::join::{Joined, Joiner};
use super::types::{Declared, Names, Shape, Signature};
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
    pub shape: T,
}

#[derive(Debug, Default)]
pub struct Tree {
    pub objects: Vec<Declared>,
    pub variables: BTreeMap<Key, Typed<Shape>>,
    pub functions: BTreeMap<Key, Typed<Signature>>,
    pub names: BTreeMap<String, Key>,
    pub written: BTreeSet<Key>,
    pub undeclared: Vec<String>,
}

pub fn refused(path: &Path, reason: impl AsRef<str>) -> MapError {
    MapError::Refused(vec![format!("{}: {}", path.display(), reason.as_ref())])
}

impl Tree {
    pub fn read(root: &Path, objects: &Path, charted: &Charted) -> Result<Self, MapError> {
        let mut tree = Self::default();
        let mut read = Vec::new();
        let mut paths = Vec::new();
        find_objects(objects, &mut paths)?;
        paths.sort();
        for path in &paths {
            let file = read_file(path)?;
            let object = elf::read(&file).map_err(|reason| refused(path, reason))?;
            let declared = entries::entries(&object);
            let declared = declared.and_then(|entries| Declared::read(entries, read.len()));
            let declared = declared
                .ok_or_else(|| refused(path, "holds debug information that is not read"))?;
            read.push(declared);
        }
        if read.is_empty() {
            return Err(refused(objects, "holds no object"));
        }
        let mut joiner = Joiner::new(&read);
        let mut names = 0;
        for module in MODULES {
            let path = root.join(SYMBOLS).join(format!("{module}.sym"));
            if !fs::exists(&path).map_err(MapError::at(&path))? {
                continue;
            }
            for (name, address) in read_symbols(&path)? {
                names += 1;
                let placed = tree.place(&mut joiner, charted, (module, address), &name);
                placed.map_err(|reason| refused(&path, format!("{name} {reason}")))?;
            }
        }
        if names == 0 {
            return Err(refused(&root.join(SYMBOLS), "holds no symbol"));
        }
        tree.objects = read;
        Ok(tree)
    }

    fn place(
        &mut self,
        joiner: &mut Joiner<'_>,
        charted: &Charted,
        key: Key,
        name: &str,
    ) -> Joined<()> {
        if self.names.contains_key(name) {
            return Err("already names a function");
        }
        let functions = charted.get(&key.0).map(|facts| &facts.functions);
        let opens = functions.is_some_and(|functions| {
            let found = functions.binary_search_by_key(&key.1, |known| known.span.address);
            found.is_ok()
        });
        let (objects, name) = (joiner.objects, name.to_owned());
        if opens {
            self.names.insert(name.clone(), key);
            if objects.iter().any(|object| object.written.contains(&name)) {
                self.written.insert(key);
            }
            let found = declared(objects, &name, |names| &names.functions);
            match joiner.all(&found, Joiner::signature)? {
                Some(shape) => drop(self.functions.insert(key, Typed { name, shape })),
                None => self.undeclared.push(name),
            }
        } else {
            let found = declared(objects, &name, |names| &names.variables);
            match joiner.all(&found, Joiner::shape)? {
                Some(shape) => drop(self.variables.insert(key, Typed { name, shape })),
                None => self.undeclared.push(name),
            }
        }
        Ok(())
    }

    pub fn pointed(&self, pointer: &Shape) -> Option<Shape> {
        let Shape::Pointer(Some(place)) = pointer else {
            return None;
        };
        let found = self.objects.get(place.object)?.shape(*place)?;
        (!matches!(found, Shape::Nothing | Shape::Incomplete(_))).then_some(found)
    }

    pub fn variable_over(&self, module: Module, address: u32) -> Option<(u32, &Typed<Shape>)> {
        let mut before = self.variables.range(..=(module, address)).rev();
        let (key, typed) = before.next().filter(|(key, _)| key.0 == module)?;
        let size = typed.shape.size().unwrap_or(1);
        (address - key.1 < size).then_some((key.1, typed))
    }
}

fn declared<'a, T>(
    objects: &'a [Declared],
    name: &str,
    find: impl Fn(&'a Names) -> &'a BTreeMap<String, Vec<T>>,
) -> Vec<&'a T> {
    let named = |names: &'a Names| find(names).get(name).into_iter().flatten();
    let public = objects.iter().flat_map(|object| named(&object.public));
    let private = objects.iter().flat_map(|object| named(&object.private));
    let public: Vec<&T> = public.collect();
    if public.is_empty() {
        private.collect()
    } else {
        public
    }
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
