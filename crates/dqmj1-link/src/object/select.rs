use std::collections::{BTreeMap, BTreeSet};
use std::fs::File;
use std::path::Path;

use dqmj1_extract::rom::read_at_most;
use dqmj1_map::image::Module;

use super::{Object, tree};
use crate::LinkError;
use crate::chart::{Chart, Place};
use crate::error::Refusals;
use crate::symbols::Symbols;

const MAX_OBJECT_BYTES: u64 = 8 * 1024 * 1024;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Objects(Vec<Object>);

pub fn open(root: &Path, symbols: &Symbols, chart: &Chart) -> Result<Objects, LinkError> {
    let mut objects = Vec::new();
    let mut refusals = Refusals::default();
    for name in tree::objects(root)? {
        let path = tree::read(root, &name);
        let file = File::open(&path).map_err(LinkError::at(&path))?;
        let size = file.metadata().map_err(LinkError::at(&path))?.len();
        let bytes = read_at_most(file, size, MAX_OBJECT_BYTES).map_err(LinkError::at(&path))?;
        let Some(bytes) = bytes else {
            refusals.add(format!("{name}.o: larger than {MAX_OBJECT_BYTES} bytes"));
            continue;
        };
        match super::read(&name, bytes, symbols, chart) {
            Ok(object) => objects.push(object),
            Err(defects) => {
                for defect in defects {
                    refusals.add(format!("{name}.o: {defect}"));
                }
            }
        }
    }
    require_one_definition(&objects, &mut refusals);
    require_known_needs(&objects, symbols, &mut refusals);
    refusals.into_result()?;
    Ok(Objects(objects))
}

fn require_one_definition(objects: &[Object], refusals: &mut Refusals) {
    let mut names = BTreeMap::new();
    let mut places = BTreeMap::new();
    for object in objects {
        for export in &object.exports {
            let (name, path) = (&export.name, &object.path);
            if let Some(other) = names.insert(name, path) {
                refusals.add(format!("{name} is defined in {other}.o and in {path}.o"));
            }
            let Some((module, address)) = export.place else {
                continue;
            };
            if let Some(other) = places.insert((module, address), name) {
                refusals.add(format!(
                    "{other} and {name} both replace {module} {address:#010x}"
                ));
            }
        }
    }
}

fn require_known_needs(objects: &[Object], symbols: &Symbols, refusals: &mut Refusals) {
    let exports = objects.iter().flat_map(|object| &object.exports);
    let common: BTreeSet<&String> = exports
        .filter(|export| export.place.is_none())
        .map(|export| &export.name)
        .collect();
    for object in objects {
        for need in &object.needs {
            let owner = format!("{}.o", object.path);
            match symbols.get(need) {
                Some(symbol) => {
                    let (module, _) = symbol.place;
                    let shared = object.is_common() && module.is_overlay();
                    if shared || !object.module.sees(module) {
                        let reason = format!("{owner}: {need} is in {module}, absent from memory");
                        refusals.add(reason);
                    }
                }
                None if common.contains(need) => {}
                None => refusals.add(format!("{owner}: {need} is in no symbol file")),
            }
        }
    }
}

impl Objects {
    pub fn all(&self) -> &[Object] {
        &self.0
    }

    #[must_use]
    pub fn only(mut self, modules: &BTreeSet<Module>) -> Self {
        let kept = |object: &Object| object.is_common() || modules.contains(&object.module);
        self.0.retain(kept);
        self
    }

    pub fn written(&self) -> BTreeMap<Place, &str> {
        let exports = self.0.iter().flat_map(|object| &object.exports);
        let written = exports.filter_map(|export| Some((export.place?, export.name.as_str())));
        written.collect()
    }

    pub fn value_of(&self, name: &str) -> u32 {
        let mut exports = self.0.iter().flat_map(|object| &object.exports);
        let export = exports.find(|export| export.name == name);
        export.map_or(0, |export| export.value)
    }
}
