use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

pub use crate::builder::{ARM9_RAM, RomBuilder, TestResult, fpk};

pub struct Scratch(PathBuf);

impl Scratch {
    pub fn new(test: &str) -> TestResult<Self> {
        let name = format!("dqmj1-extract-{test}-{}", std::process::id());
        let path = std::env::temp_dir().join(name);
        fs::create_dir(&path)?;
        Ok(Self(path))
    }

    pub fn join(&self, name: &str) -> PathBuf {
        self.0.join(name)
    }

    pub fn is_empty(&self) -> TestResult<bool> {
        Ok(fs::read_dir(&self.0)?.next().is_none())
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if let Err(err) = fs::remove_dir_all(&self.0) {
            eprintln!("{} left behind: {err}", self.0.display());
        }
    }
}

pub fn read_tree(root: &Path) -> TestResult<BTreeMap<PathBuf, Vec<u8>>> {
    let mut tree = BTreeMap::new();
    let mut directories = vec![root.to_path_buf()];
    while let Some(directory) = directories.pop() {
        for entry in fs::read_dir(directory)? {
            let path = entry?.path();
            if path.is_dir() {
                directories.push(path);
            } else {
                let data = fs::read(&path)?;
                tree.insert(path.strip_prefix(root)?.to_path_buf(), data);
            }
        }
    }
    Ok(tree)
}
