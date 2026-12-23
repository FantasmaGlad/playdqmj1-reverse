use std::collections::{BTreeMap, HashSet};
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::process;

use crate::ExtractError;
use crate::paths::safe_join;

#[derive(Debug)]
pub struct FileSet<'a> {
    files: BTreeMap<String, &'a [u8]>,
    folded: HashSet<String>,
    limit: usize,
    size: usize,
}

impl<'a> FileSet<'a> {
    pub fn within(limit: usize) -> Self {
        Self {
            files: BTreeMap::new(),
            folded: HashSet::new(),
            limit,
            size: 0,
        }
    }

    pub fn add(&mut self, path: String, data: &'a [u8]) -> Result<(), ExtractError> {
        self.size = self.size.saturating_add(data.len());
        if self.size > self.limit {
            return Err(ExtractError::OutputTooLarge(self.limit));
        }
        if self.files.get(&path) == Some(&data) {
            return Ok(());
        }
        if !self.folded.insert(path.to_lowercase()) {
            return Err(ExtractError::Conflict(path));
        }
        self.files.insert(path, data);
        Ok(())
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &'a [u8])> {
        self.files.iter().map(|(path, data)| (path.as_str(), *data))
    }

    pub fn write_to(&self, target: &Path, manifest: (&str, &str)) -> Result<(), ExtractError> {
        let work = sibling_of(target)?;
        let mut files = vec![(safe_join(&work, manifest.0)?, manifest.1.as_bytes())];
        for (path, data) in self.iter() {
            files.push((safe_join(&work, path)?, data));
        }
        require_vacant(target)?;
        if let Some(parent) = work.parent() {
            fs::create_dir_all(parent).map_err(ExtractError::at(parent))?;
        }
        fs::create_dir(&work).map_err(ExtractError::at(&work))?;
        fill(&files)
            .and_then(|()| publish(&work, target))
            .map_err(|cause| discard(work, cause))
    }
}

fn sibling_of(target: &Path) -> Result<PathBuf, ExtractError> {
    let name = target
        .file_name()
        .ok_or_else(|| ExtractError::OutputUnnamed(target.to_path_buf()))?;
    let mut sibling = OsString::from(".");
    sibling.push(name);
    sibling.push(format!(".partial-{}", process::id()));
    Ok(target.with_file_name(sibling))
}

fn require_vacant(target: &Path) -> Result<bool, ExtractError> {
    match fs::read_dir(target) {
        Ok(mut entries) => match entries.next() {
            None => Ok(true),
            Some(_) => Err(ExtractError::OutputNotEmpty(target.to_path_buf())),
        },
        Err(cause) if cause.kind() == ErrorKind::NotFound => Ok(false),
        Err(cause) => Err(ExtractError::at(target)(cause)),
    }
}

fn fill(files: &[(PathBuf, &[u8])]) -> Result<(), ExtractError> {
    for (path, data) in files {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(ExtractError::at(parent))?;
        }
        File::create_new(path)
            .and_then(|mut file| file.write_all(data))
            .map_err(ExtractError::at(path))?;
    }
    Ok(())
}

fn publish(work: &Path, target: &Path) -> Result<(), ExtractError> {
    if require_vacant(target)? {
        fs::remove_dir(target).map_err(ExtractError::at(target))?;
    }
    fs::rename(work, target).map_err(ExtractError::at(target))
}

pub fn discard(work: PathBuf, cause: ExtractError) -> ExtractError {
    match fs::remove_dir_all(&work) {
        Ok(()) => cause,
        Err(_) => ExtractError::LeftBehind {
            path: work,
            cause: Box::new(cause),
        },
    }
}
