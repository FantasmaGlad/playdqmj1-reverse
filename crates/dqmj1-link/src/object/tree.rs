use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

use crate::LinkError;
use crate::error::Refusals;

const BUILD: &str = "build";
const BESIDE_SOURCES: [&str; 4] = [BUILD, "code", "scripts", "site"];
const SOURCE: &str = ".c";
const OBJECT: &str = ".o";
const MAX_DEPTH: usize = 8;
const MAX_FILES: usize = 20_000;

pub fn objects(tree: &Path) -> Result<Vec<String>, LinkError> {
    let mut sources = BTreeSet::new();
    for (name, is_directory) in entries(tree, is_beside_sources)? {
        if is_directory {
            collect(tree, &name, SOURCE, 0, &mut sources)?;
        } else if let Some(stem) = name.strip_suffix(SOURCE) {
            sources.insert(stem.to_owned());
        }
    }
    let mut built = BTreeSet::new();
    collect(&tree.join(BUILD), "", OBJECT, 0, &mut built)?;
    let mut refusals = Refusals::default();
    for source in sources.difference(&built) {
        refusals.add(format!("{source}.c is not compiled"));
    }
    for object in built.difference(&sources) {
        refusals.add(format!("{BUILD}/{object}.o has no source"));
    }
    if built.is_empty() {
        refusals.add(format!("{} holds no object", tree.join(BUILD).display()));
    }
    refusals.into_result()?;
    Ok(built.into_iter().collect())
}

pub fn read(tree: &Path, object: &str) -> std::path::PathBuf {
    tree.join(BUILD).join(format!("{object}.o"))
}

fn is_beside_sources(name: &str) -> bool {
    name.starts_with('.') || BESIDE_SOURCES.contains(&name)
}

fn entries(
    directory: &Path,
    is_skipped: impl Fn(&str) -> bool,
) -> Result<Vec<(String, bool)>, LinkError> {
    let mut found = Vec::new();
    for entry in fs::read_dir(directory).map_err(LinkError::at(directory))? {
        let entry = entry.map_err(LinkError::at(directory))?;
        let kind = entry.file_type().map_err(LinkError::at(directory))?;
        let name = entry
            .file_name()
            .into_string()
            .map_err(|name| LinkError::refused(format!("{}: not UTF-8", name.display())))?;
        if is_skipped(&name) {
            continue;
        }
        if kind.is_symlink() {
            let reason = format!("{} is a symbolic link", entry.path().display());
            return Err(LinkError::refused(reason));
        }
        found.push((name, kind.is_dir()));
    }
    found.sort();
    Ok(found)
}

fn collect(
    root: &Path,
    inside: &str,
    suffix: &str,
    depth: usize,
    found: &mut BTreeSet<String>,
) -> Result<(), LinkError> {
    if depth > MAX_DEPTH {
        return Err(LinkError::refused(format!("{inside} is too deep")));
    }
    for (name, is_directory) in entries(&root.join(inside), |_| false)? {
        let path = if inside.is_empty() {
            name
        } else {
            format!("{inside}/{name}")
        };
        if is_directory {
            collect(root, &path, suffix, depth + 1, found)?;
        } else if let Some(stem) = path.strip_suffix(suffix) {
            found.insert(stem.to_owned());
        }
        if found.len() > MAX_FILES {
            return Err(LinkError::refused(format!("more than {MAX_FILES} files")));
        }
    }
    Ok(())
}
